"""Reusable OpenStreetMap Nominatim location search & save widget."""
from __future__ import annotations

from typing import Any

import streamlit as st

from services.api_client import ApiClient, ApiError


def nominatim_picker(
    label: str,
    key_prefix: str,
    allow_save: bool = False,
) -> dict[str, Any] | None:
    """Search real locations via backend Nominatim proxy and return chosen location dict."""
    c_q, c_btn = st.columns([4, 1])
    query = c_q.text_input(label, key=f"{key_prefix}_query", placeholder="Search city, landmark, or address...")
    do_search = c_btn.button("Search", key=f"{key_prefix}_btn", use_container_width=True)

    results_key = f"{key_prefix}_results"
    error_key = f"{key_prefix}_error"

    if do_search and query.strip():
        try:
            with st.spinner("Searching OpenStreetMap..."):
                res = ApiClient().get("/api/geo/search", params={"q": query.strip(), "limit": 6})
            if not res.get("available"):
                st.session_state[error_key] = res.get("error") or "Location search unavailable."
                st.session_state[results_key] = []
            else:
                st.session_state[error_key] = None
                st.session_state[results_key] = res.get("results", [])
        except ApiError as exc:
            st.session_state[error_key] = str(exc)
            st.session_state[results_key] = []

    if st.session_state.get(error_key):
        st.warning(st.session_state[error_key])

    results = st.session_state.get(results_key, [])
    if not results:
        return None

    idx = st.selectbox(
        f"Matching locations ({len(results)})",
        range(len(results)),
        format_func=lambda i: f"{results[i]['name']} — {results[i]['display_name'][:80]}",
        key=f"{key_prefix}_pick",
    )
    picked = results[idx]

    if allow_save:
        if st.button("⭐ Save to My Destinations", key=f"{key_prefix}_save"):
            try:
                ApiClient().post(
                    "/api/saved-locations",
                    {
                        "name": picked["name"],
                        "address": picked["display_name"],
                        "lat": picked["lat"],
                        "lon": picked["lon"],
                        "state": picked.get("state", ""),
                        "country": picked.get("country", ""),
                        "source": "nominatim",
                        "osm_id": picked.get("osm_id", ""),
                        "category": picked.get("type", "destination") or "destination",
                    },
                )
                st.success(f"Saved '{picked['name']}' to your destinations.")
            except ApiError as exc:
                st.error(str(exc))

    return picked

