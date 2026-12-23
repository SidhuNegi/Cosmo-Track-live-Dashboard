"""
auth.py — Login, password hashing, session state and Role-Based Access Control (RBAC).

Role -> allowed page keys. app.py uses ROLE_PAGES to decide which pages to pass
into st.navigation(), so unauthorized pages are never even constructed for a
given user — not just hidden with CSS.
"""
from __future__ import annotations

import bcrypt
import streamlit as st

import db
import ui_theme

# --------------------------------------------------------------------------
# Password hashing
# --------------------------------------------------------------------------

def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# --------------------------------------------------------------------------
# RBAC map
# --------------------------------------------------------------------------
# Each key below corresponds to a page builder function in app.py (PAGE_BUILDERS).

ROLE_PAGES = {
    "admin": [
        "executive_dashboard", "tv_mode", "shift_summary", "analytics",
        "master_data", "user_management", "correction_console", "backups",
    ],
    "production": ["production_entry"],
    "qc": ["qc_entry"],
    "maintenance": ["maintenance_entry"],
    "store": ["inventory_ledger", "master_data"],
    "tv": ["tv_mode"],
}

ROLE_LABELS = {
    "admin": "Factory Manager / Owner",
    "production": "Production Operator",
    "qc": "Quality Control Inspector",
    "maintenance": "Maintenance Technician",
    "store": "Store / Inventory Admin",
    "tv": "Shop-Floor TV Display",
}


def pages_for_role(role: str) -> list[str]:
    return ROLE_PAGES.get(role, [])


# --------------------------------------------------------------------------
# Session state helpers
# --------------------------------------------------------------------------

def current_user() -> dict | None:
    return st.session_state.get("user")


def is_logged_in() -> bool:
    return current_user() is not None


def login(username: str, password: str) -> tuple[bool, str]:
    user = db.get_user_by_username(username)
    if not user:
        return False, "Invalid username or password."
    if not user.is_active:
        return False, "This account has been deactivated. Contact the Factory Manager."
    if not verify_password(password, user.password_hash):
        return False, "Invalid username or password."

    st.session_state["user"] = {
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role,
        "shift": user.shift,
        "department": user.department,
    }
    return True, "ok"


def logout() -> None:
    for key in ("user",):
        st.session_state.pop(key, None)


def render_login_screen() -> None:
    st.markdown(
        f"""
        <div style='text-align:center;padding-top:3rem;padding-bottom:1rem;'>
            <div style='font-size:2.4rem;'>🧴</div>
            <h1 style='margin:0.3rem 0 0;font-weight:800;'>CosmoTrack</h1>
            <p style='color:{ui_theme.MUTED};margin-top:0.2rem;'>Live Manufacturing Intelligence System</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    _, col, _ = st.columns([1, 1.2, 1])
    with col:
        with st.form("login_form", clear_on_submit=False):
            username = st.text_input("Username", placeholder="e.g. prod_shift1")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Log In", use_container_width=True, type="primary")
            if submitted:
                ok, msg = login(username, password)
                if ok:
                    st.rerun()
                else:
                    st.error(msg)
        with st.expander("Who logs in here?"):
            st.caption(
                "- **Production**: prod_shift1 / prod_shift2 / prod_shift3 — Production Entry only\n"
                "- **QC**: qc_shift1 / qc_shift2 / qc_shift3 — QC Inspection Entry only\n"
                "- **Maintenance**: maint_shift1 / maint_shift2 / maint_shift3 — Breakdown & Downtime only\n"
                "- **Store**: store_admin — Raw Material Ledger & Material Master only\n"
                "- **Shop-Floor TV**: tv_display — read-only full-screen TV view\n"
                "- **Factory Manager**: admin — full access"
            )


def require_role(allowed_roles: list[str]) -> None:
    """Call at the top of a page builder as a defense-in-depth guard."""
    user = current_user()
    if not user or user["role"] not in allowed_roles:
        st.error("You are not authorized to view this page.")
        st.stop()
