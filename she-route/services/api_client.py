"""HTTP REST API client for the Streamlit frontend + automatic local backend bootstrap."""
from __future__ import annotations

import threading
import time
from typing import Any

import requests
import streamlit as st
import uvicorn

from core import config


class ApiError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500) -> None:
        super().__init__(message)
        self.status_code = status_code


@st.cache_resource
def ensure_backend_running() -> str:
    """Ensure the Starlette REST API server is reachable, launching it locally if needed."""
    health_url = f"{config.API_URL}/api/health"
    try:
        r = requests.get(health_url, timeout=0.8)
        if r.ok:
            return config.API_URL
    except requests.RequestException:
        pass

    if config.API_HOST in ("127.0.0.1", "localhost", "0.0.0.0"):
        from backend.api import app as asgi_app

        uv_config = uvicorn.Config(
            asgi_app,
            host=config.API_HOST,
            port=config.API_PORT,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(uv_config)
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        t = threading.Thread(target=server.run, daemon=True, name="she-route-api")
        t.start()

        deadline = time.time() + 5.0
        while time.time() < deadline:
            try:
                r = requests.get(health_url, timeout=0.5)
                if r.ok:
                    return config.API_URL
            except requests.RequestException:
                time.sleep(0.1)

    return config.API_URL


class ApiClient:
    """Thin authenticated REST client wrapping requests against SHE-Route backend."""

    def __init__(self, token: str | None = None) -> None:
        self.base_url = ensure_backend_running()
        self.token = token or st.session_state.get("auth_token", "")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _request(self, method: str, path: str, *, json_body: dict | None = None, params: dict | None = None, timeout: int = 20) -> Any:
        url = f"{self.base_url}{path}"
        try:
            resp = requests.request(
                method,
                url,
                headers=self._headers(),
                json=json_body,
                params=params,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise ApiError(f"Cannot reach SHE-Route API server ({exc.__class__.__name__}).", 503) from exc

        try:
            payload = resp.json()
        except Exception as exc:
            raise ApiError(f"Invalid JSON response from API (HTTP {resp.status_code}).", resp.status_code) from exc

        if not resp.ok or not payload.get("ok", False):
            err_msg = payload.get("error") or f"Request failed with HTTP {resp.status_code}."
            if resp.status_code == 401 and path not in ("/api/auth/login", "/api/auth/register"):
                st.session_state.auth_token = ""
                st.session_state.authenticated = False
                st.session_state.user = None
            raise ApiError(err_msg, resp.status_code)

        return payload.get("data")

    def get(self, path: str, params: dict | None = None, timeout: int = 20) -> Any:
        return self._request("GET", path, params=params, timeout=timeout)

    def post(self, path: str, body: dict | None = None, timeout: int = 20) -> Any:
        return self._request("POST", path, json_body=body or {}, timeout=timeout)

    def put(self, path: str, body: dict | None = None, timeout: int = 20) -> Any:
        return self._request("PUT", path, json_body=body or {}, timeout=timeout)

    def patch(self, path: str, body: dict | None = None, timeout: int = 20) -> Any:
        return self._request("PATCH", path, json_body=body or {}, timeout=timeout)

    def delete(self, path: str, timeout: int = 20) -> Any:
        return self._request("DELETE", path, timeout=timeout)

