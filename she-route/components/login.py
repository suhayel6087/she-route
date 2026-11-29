"""Authentication portal (Sign In & Registration) connected to the SHE-Route REST API."""
from __future__ import annotations

import streamlit as st

from core.constants import CURRENCIES, TRAVEL_STYLES
from services.api_client import ApiClient, ApiError


def render_login() -> None:
    """Render the SHE-Route login and registration portal."""
    st.markdown(
        """
        <div style="text-align: center; margin-top: 1rem; margin-bottom: 1.8rem;">
            <div style="display: inline-block; padding: 0.45rem 1.1rem; background: rgba(14, 124, 134, 0.1); border-radius: 999px; color: #0E7C86; font-weight: 600; font-size: 0.85rem; margin-bottom: 0.7rem;">
                🛡️ SAFETY-AWARE TOURISM &amp; NAVIGATION PLATFORM
            </div>
            <h1 style="font-size: 2.35rem; font-weight: 800; background: linear-gradient(120deg, #0E7C86, #7C5CBF); -webkit-background-clip: text; -webkit-text-fill-color: transparent; margin: 0 0 0.45rem 0;">
                SHE-Route Traveler Portal
            </h1>
            <p style="color: #6B6880; font-size: 1rem; max-width: 640px; margin: 0 auto;">
                Sign in or create a private account to plan trips, manage budgets &amp; expenses, build day-wise itineraries, and inspect real-world OpenStreetMap safety data.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _, center_col, _ = st.columns([1, 2.2, 1])
    with center_col:
        with st.container(border=True):
            tab_login, tab_register = st.tabs(["🔐 Sign In", "📝 Create Account"])

            with tab_login:
                with st.form("login_form"):
                    email = st.text_input("Email Address", placeholder="you@example.com")
                    password = st.text_input("Password", type="password", placeholder="Enter your password")
                    submitted = st.form_submit_button("Sign In", type="primary", use_container_width=True)

                if submitted:
                    if not email.strip() or not password:
                        st.error("Please enter both your email and password.")
                    else:
                        try:
                            with st.spinner("Signing in..."):
                                client = ApiClient(token="")
                                data = client.post(
                                    "/api/auth/login",
                                    {"email": email.strip(), "password": password},
                                )
                            st.session_state.auth_token = data["token"]
                            st.session_state.user = data["user"]
                            st.session_state.authenticated = True
                            st.session_state.nav_page = "🏠 Dashboard"
                            st.rerun()
                        except ApiError as exc:
                            st.error(str(exc))

            with tab_register:
                with st.form("register_form"):
                    r1, r2 = st.columns(2)
                    full_name = r1.text_input("Full Name *", placeholder="e.g. Ananya Sharma")
                    email = r2.text_input("Email Address *", placeholder="ananya@example.com")
                    p1, p2 = st.columns(2)
                    password = p1.text_input("Password * (min. 6 chars)", type="password")
                    confirm_pw = p2.text_input("Confirm Password *", type="password")
                    c1, c2 = st.columns(2)
                    phone = c1.text_input("Phone Number", placeholder="+91 ...")
                    sos = c2.text_input("Emergency Contact (SOS)", placeholder="Name & phone number")
                    s1, s2, s3 = st.columns(3)
                    currency = s1.selectbox("Preferred Currency", CURRENCIES, index=0)
                    style = s2.selectbox("Travel Style", TRAVEL_STYLES, index=0)
                    home_city = s3.text_input("Home City", placeholder="e.g. Delhi")
                    mod_key = st.text_input(
                        "Moderator Access Key (optional)",
                        type="password",
                        help="Leave blank for a standard traveler account.",
                    )
                    reg_submitted = st.form_submit_button(
                        "Create Account", type="primary", use_container_width=True
                    )

                if reg_submitted:
                    if password != confirm_pw:
                        st.error("Passwords do not match.")
                    elif len(password) < 6:
                        st.error("Password must be at least 6 characters long.")
                    elif len(full_name.strip()) < 2:
                        st.error("Please enter your full name.")
                    else:
                        try:
                            with st.spinner("Creating your account..."):
                                client = ApiClient(token="")
                                data = client.post(
                                    "/api/auth/register",
                                    {
                                        "full_name": full_name.strip(),
                                        "email": email.strip(),
                                        "password": password,
                                        "phone": phone.strip(),
                                        "emergency_contact": sos.strip(),
                                        "preferred_currency": currency,
                                        "travel_style": style,
                                        "home_city": home_city.strip(),
                                        "moderator_key": mod_key.strip(),
                                    },
                                )
                            st.session_state.auth_token = data["token"]
                            st.session_state.user = data["user"]
                            st.session_state.authenticated = True
                            st.session_state.nav_page = "🏠 Dashboard"
                            st.rerun()
                        except ApiError as exc:
                            st.error(str(exc))
