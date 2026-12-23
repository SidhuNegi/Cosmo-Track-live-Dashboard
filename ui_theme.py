"""
ui_theme.py — CosmoTrack's shared dark-mode "SCADA / SaaS command center" theme.

Pure front-end. Nothing in this file touches the database, auth, reports, or
notifications logic — it only renders markup around values it's handed.

Two layers work together:
  1. .streamlit/config.toml  [theme]  — Streamlit's native theming API restyles
     every built-in widget (buttons, inputs, tabs, sidebar, dataframes,
     bordered containers) consistently. This is the documented, stable way to
     reskin Streamlit and is far more robust across versions than scraping
     internal CSS class names.
  2. inject_global_css() below — a small amount of extra CSS for things the
     theme API doesn't cover (font import, hiding deploy clutter, our own
     `.cm-*` component classes used by the render_* helpers in this file).

A note on technique: Streamlit renders each st.markdown()/st.plotly_chart()/
etc. call as its own isolated element — you CANNOT open a <div> in one
st.markdown() call and close it in a later one to visually wrap real widgets
in between; the browser auto-closes each call's fragment independently. So:
  - render_kpi_card(), render_machine_card(), render_status_badge(), etc. are
    each a SINGLE self-contained HTML string (safe).
  - Anything that needs to visually frame real widgets/charts/forms uses the
    `card()` context manager below, which wraps st.container(border=True) —
    the one native, reliable grouping mechanism Streamlit provides.
"""
from __future__ import annotations

import json
from contextlib import contextmanager

import streamlit as st
import streamlit.components.v1 as components

# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------

BG = "#0B0F19"
SURFACE = "#131A2A"
BORDER = "#1E293B"
ACCENT = "#10B981"      # emerald green — primary / "good"
ROSE_GOLD = "#E2B49A"   # cosmetic luxury accent — used only for sheens/glows, never for status
WARNING = "#F59E0B"     # amber — "warn"
DANGER = "#EF4444"      # red — "bad"
MUTED = "#94A3B8"
TEXT = "#F8FAFC"

STATUS_COLORS = {"good": ACCENT, "warn": WARNING, "bad": DANGER, "neutral": MUTED}

ROLE_DOT = {"admin": "🟢", "production": "🔵", "qc": "🟣", "maintenance": "🟠", "store": "🟡", "tv": "⚪"}

# --------------------------------------------------------------------------
# Lightweight inline SVGs for the cosmetic-manufacturing-themed empty states.
# Pure vector shapes + a few CSS-animated circles (.cm-bubble) — no external
# assets, no GIFs, nothing fetched over the network.
# --------------------------------------------------------------------------

_SERUM_BOTTLE_SVG = f"""
<svg viewBox="0 0 100 120" xmlns="http://www.w3.org/2000/svg">
  <rect x="42" y="4" width="16" height="20" rx="3" fill="{ROSE_GOLD}" opacity="0.9"/>
  <rect x="46" y="22" width="8" height="12" fill="{BORDER}"/>
  <rect x="26" y="34" width="48" height="62" rx="16" fill="{SURFACE}" stroke="{ROSE_GOLD}" stroke-width="2.5"/>
  <rect x="30" y="58" width="40" height="34" rx="11" fill="{ACCENT}" opacity="0.30"/>
  <ellipse cx="50" cy="104" rx="28" ry="5" fill="{BORDER}" opacity="0.5"/>
  <circle class="cm-bubble" cx="39" cy="78" r="3" fill="{ROSE_GOLD}" style="animation-delay:0s;"/>
  <circle class="cm-bubble" cx="54" cy="68" r="2.2" fill="{ACCENT}" style="animation-delay:0.7s;"/>
  <circle class="cm-bubble" cx="62" cy="84" r="2.6" fill="{ROSE_GOLD}" style="animation-delay:1.4s;"/>
</svg>
"""

_BEAKER_SVG = f"""
<svg viewBox="0 0 100 120" xmlns="http://www.w3.org/2000/svg">
  <path d="M38 8 H62 V34 L82 90 Q86 102 76 104 H24 Q14 102 18 90 L38 34 Z"
        fill="{SURFACE}" stroke="{ROSE_GOLD}" stroke-width="2.5" stroke-linejoin="round"/>
  <line x1="34" y1="8" x2="66" y2="8" stroke="{ROSE_GOLD}" stroke-width="2.5" stroke-linecap="round"/>
  <path d="M22 70 Q31 62 40 70 T58 70 T76 70 L74 92 Q70 100 60 100 H40 Q30 100 26 92 Z"
        fill="{ACCENT}" opacity="0.32"/>
  <path d="M22 70 Q31 62 40 70 T58 70 T76 70" fill="none" stroke="{ROSE_GOLD}" stroke-width="1.6" opacity="0.7"/>
  <circle class="cm-bubble" cx="42" cy="86" r="2.4" fill="{ACCENT}" style="animation-delay:0.3s;"/>
  <circle class="cm-bubble" cx="56" cy="80" r="2" fill="{ROSE_GOLD}" style="animation-delay:1s;"/>
</svg>
"""

_VAULT_ICON_SVG = f"""
<svg viewBox="0 0 56 56" xmlns="http://www.w3.org/2000/svg">
  <ellipse cx="28" cy="16" rx="16" ry="6" fill="none" stroke="{ROSE_GOLD}" stroke-width="2.2"/>
  <path d="M12 16 V40 Q12 46 28 46 Q44 46 44 40 V16" fill="none" stroke="{ROSE_GOLD}" stroke-width="2.2"/>
  <path d="M12 28 Q28 34 44 28" fill="none" stroke="{ROSE_GOLD}" stroke-width="2" opacity="0.6"/>
  <g class="cm-spin-ring">
    <circle cx="28" cy="28" r="23" fill="none" stroke="{ACCENT}" stroke-width="2.5"
            stroke-dasharray="36 108" stroke-linecap="round" opacity="0.85"/>
  </g>
</svg>
"""


def role_label_with_dot(role: str, label: str) -> str:
    """A small colored-dot prefix for role names — st.dataframe renders plain
    text in cells (no HTML), so an emoji dot is the reliable way to get a
    'role badge' feel inside a dataframe column."""
    return f"{ROLE_DOT.get(role, '⚪')} {label}"


# --------------------------------------------------------------------------
# Decision-logic helpers: value -> status ("good" / "warn" / "bad")
# Centralized here so every page colors the same metric the same way.
# --------------------------------------------------------------------------

def rejection_status(pct: float) -> str:
    if pct <= 2:
        return "good"
    if pct <= 5:
        return "warn"
    return "bad"


def qc_pass_status(pct: float) -> str:
    if pct >= 95:
        return "good"
    if pct >= 90:
        return "warn"
    return "bad"


def downtime_status(minutes: float) -> str:
    if minutes <= 0:
        return "good"
    if minutes <= 60:
        return "warn"
    return "bad"


def low_stock_status(count: int) -> str:
    if count == 0:
        return "good"
    if count <= 3:
        return "warn"
    return "bad"


def machine_status_kind(status: str) -> str:
    return {"Running": "good", "Under Maintenance": "bad", "Idle": "warn"}.get(status, "neutral")


# --------------------------------------------------------------------------
# Global CSS
# --------------------------------------------------------------------------

def inject_global_css() -> None:
    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;600&display=swap');

        html, body, [class*="css"], .stApp {{
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif !important;
        }}

        /* Hide Streamlit's own chrome clutter (deploy button, hamburger menu, footer) */
        #MainMenu, footer, [data-testid="stToolbar"] {{ visibility: hidden; height: 0; }}
        div.block-container {{ padding-top: 2rem; padding-bottom: 2.5rem; max-width: 1400px; }}
        .cm-pagehead-title, .cm-pagehead-sub {{ line-height: 1.3; }}

        /* Sidebar nav: highlight the active page using the standard aria-current
           attribute Streamlit's own nav links set — stable across versions. */
        [data-testid="stSidebarNavLink"] {{ border-radius: 8px; margin: 1px 4px; }}
        [data-testid="stSidebarNavLink"][aria-current="page"] {{
            background-color: rgba(16, 185, 129, 0.14);
            border-left: 3px solid {ACCENT};
        }}

        /* Metrics */
        div[data-testid="stMetricValue"] {{ font-size: 1.9rem; font-weight: 800; }}
        div[data-testid="stMetricLabel"] {{ color: {MUTED}; }}

        /* ==================== Keyframes ==================== */

        @keyframes fadeUp {{
            from {{ opacity: 0; transform: translateY(10px); }}
            to   {{ opacity: 1; transform: translateY(0); }}
        }}
        @keyframes shimmerSweep {{
            0%   {{ background-position: 0% 50%; }}
            100% {{ background-position: 200% 50%; }}
        }}
        @keyframes radarPulse {{
            0%   {{ box-shadow: 0 0 0 0 rgba(16,185,129,0.55); }}
            70%  {{ box-shadow: 0 0 0 14px rgba(16,185,129,0); }}
            100% {{ box-shadow: 0 0 0 0 rgba(16,185,129,0); }}
        }}
        @keyframes bubbleRise {{
            0%   {{ transform: translateY(0) scale(0.6); opacity: 0; }}
            18%  {{ opacity: 0.9; }}
            100% {{ transform: translateY(-34px) scale(1); opacity: 0; }}
        }}
        @keyframes slowSpin {{
            from {{ transform: rotate(0deg); }}
            to   {{ transform: rotate(360deg); }}
        }}
        @keyframes breathingGlow {{
            0%, 100% {{ box-shadow: 0 0 0px rgba(245,158,11,0.0); }}
            50%      {{ box-shadow: 0 0 16px rgba(245,158,11,0.45); }}
        }}

        /* Respect reduced-motion: freeze every animation/transition to a single frame. */
        @media (prefers-reduced-motion: reduce) {{
            *, *::before, *::after {{
                animation-duration: 0.01ms !important;
                animation-iteration-count: 1 !important;
                transition-duration: 0.01ms !important;
                scroll-behavior: auto !important;
            }}
        }}

        /* Generic entry animation — used for cards, KPIs, machine cards, diff rows. */
        .cm-fadeup {{ animation: fadeUp 0.5s ease both; }}

        /* ---- Custom components ---- */

        .cm-card {{
            background-color: {SURFACE};
            border: 1px solid {BORDER};
            border-radius: 12px;
            padding: 1.1rem 1.3rem;
        }}

        .cm-kpi {{
            position: relative;
            overflow: hidden;
            background-color: {SURFACE};
            border: 1px solid {BORDER};
            border-radius: 12px;
            padding: 1.15rem 1.2rem 1rem;
            height: 100%;
        }}
        .cm-kpi-topbar {{
            position: absolute; top: 0; left: 0; right: 0; height: 3px;
            background: linear-gradient(90deg, var(--kpi-color, {ACCENT}), {ROSE_GOLD}, var(--kpi-color, {ACCENT}));
            background-size: 200% 100%;
            animation: shimmerSweep 3.2s linear infinite;
        }}
        .cm-kpi-label {{ color: {MUTED}; font-size: 0.76rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 0.35rem; }}
        .cm-kpi-value {{ color: {TEXT}; font-size: 1.85rem; font-weight: 800; line-height: 1.15; }}
        .cm-kpi-sub {{ color: {MUTED}; font-size: 0.8rem; margin-top: 0.3rem; }}

        .cm-dot {{ display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:6px; vertical-align:middle; }}
        .cm-dot-radar {{ animation: radarPulse 1.8s ease-out infinite; }}

        .cm-badge {{ display:inline-block; padding: 3px 11px; border-radius: 999px; font-size: 0.76rem; font-weight: 700; margin: 2px 0; white-space: nowrap; }}
        .cm-badge-good {{ background-image: linear-gradient(100deg, transparent 40%, rgba(226,180,154,0.4) 50%, transparent 60%); background-size: 220% 100%; }}
        .cm-pill {{ display:inline-block; padding: 4px 13px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
                    background:{BG}; border:1px solid {BORDER}; color:{TEXT}; margin-right:6px; }}

        .cm-pagehead {{ display:flex; align-items:flex-end; justify-content:space-between; margin-bottom: 1.1rem; flex-wrap: wrap; gap: 8px; }}
        .cm-pagehead-title {{ font-size: 1.55rem; font-weight: 800; color: {TEXT}; }}
        .cm-pagehead-sub {{ color: {MUTED}; font-size: 0.88rem; margin-top: 2px; }}

        .cm-empty {{
            text-align:center; padding: 2.3rem 1rem; background-color: {SURFACE};
            border: 1px dashed {BORDER}; border-radius: 12px; color: {MUTED};
        }}
        .cm-empty-icon {{ width: 88px; margin: 0 auto 0.5rem; }}
        .cm-empty-icon svg {{ width: 100%; height: auto; display: block; }}
        .cm-empty-title {{ color: {TEXT}; font-weight: 700; font-size: 0.98rem; margin-top: 0.2rem; }}
        .cm-empty-sub {{ color: {MUTED}; font-size: 0.85rem; margin-top: 0.2rem; }}
        .cm-bubble {{ animation: bubbleRise 3.2s ease-in-out infinite; transform-box: fill-box; transform-origin: center; }}
        .cm-spin-ring {{ animation: slowSpin 6s linear infinite; transform-box: fill-box; transform-origin: center; }}

        .cm-machine {{ background-color: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; padding: 0.9rem 1.1rem; height:100%; }}

        .cm-pulse {{
            display:inline-block; width:10px; height:10px; border-radius:50%;
            background:{ACCENT}; box-shadow: 0 0 0 0 rgba(16,185,129, 0.7);
            animation: cm-pulse-anim 1.6s infinite; vertical-align:middle;
        }}
        @keyframes cm-pulse-anim {{
            0% {{ box-shadow: 0 0 0 0 rgba(16,185,129, 0.55); }}
            70% {{ box-shadow: 0 0 0 9px rgba(16,185,129, 0); }}
            100% {{ box-shadow: 0 0 0 0 rgba(16,185,129, 0); }}
        }}

        .cm-terminal {{
            background:#06090F; border:1px solid {BORDER}; border-radius:10px; padding:1rem 1.2rem;
            font-family: 'JetBrains Mono', 'Fira Code', monospace; color:#A7F3D0; font-size:0.84rem;
            white-space:pre-wrap; line-height:1.55;
            box-shadow: 0 0 0 1px rgba(16,185,129,0.18), 0 0 22px rgba(16,185,129,0.12);
        }}

        .cm-progress-track {{ background:{BORDER}; border-radius:999px; height:14px; overflow:hidden; position:relative; }}
        .cm-progress-fill {{
            height:100%; border-radius:999px;
            background: linear-gradient(90deg, {ACCENT}, {ROSE_GOLD}, {ACCENT});
            background-size: 200% 100%;
            animation: shimmerSweep 2.6s linear infinite;
            transition: width 0.5s ease;
        }}
        .cm-progress-label {{ margin-top:0.4rem; font-size:0.82rem; color:{MUTED}; }}

        .cm-diff-row {{ display:flex; gap:0.7rem; align-items:baseline; padding:5px 0; font-size:0.85rem; border-bottom: 1px solid {BORDER}; }}
        .cm-diff-row:last-child {{ border-bottom: none; }}
        .cm-diff-field {{ color:{MUTED}; min-width:150px; font-weight:700; }}
        .cm-diff-old {{ color:{DANGER}; text-decoration: line-through; opacity:0.85; }}
        .cm-diff-arrow {{
            font-weight: 800;
            background: linear-gradient(90deg, {DANGER}, {ACCENT});
            background-size: 200% 100%;
            -webkit-background-clip: text; background-clip: text; color: transparent;
            animation: shimmerSweep 2.4s ease-in-out infinite;
        }}
        .cm-diff-new {{ color:{ACCENT}; font-weight:700; }}

        .cm-banner-warn {{
            background: rgba(245, 158, 11, 0.10); border: 1px solid rgba(245, 158, 11, 0.4);
            border-radius: 10px; padding: 0.75rem 1.1rem; color: {WARNING}; font-weight: 600; margin-bottom: 1rem;
            animation: breathingGlow 4s ease-in-out infinite;
        }}

        /* ---- Buttons: a soft rose-gold hover sheen, app-wide (stButton/stFormSubmitButton/
           stDownloadButton are Streamlit's own stable, public data-testids). ---- */
        [data-testid="stButton"] button, [data-testid="stFormSubmitButton"] button, [data-testid="stDownloadButton"] button {{
            position: relative; overflow: hidden;
            transition: transform 0.15s ease, box-shadow 0.15s ease;
        }}
        [data-testid="stButton"] button::after, [data-testid="stFormSubmitButton"] button::after, [data-testid="stDownloadButton"] button::after {{
            content: ""; position: absolute; inset: 0; pointer-events: none;
            background: linear-gradient(120deg, transparent 30%, rgba(226,180,154,0.35) 50%, transparent 70%);
            background-size: 220% 100%; background-position: 160% 0;
            transition: background-position 0.6s ease;
        }}
        [data-testid="stButton"] button:hover::after, [data-testid="stFormSubmitButton"] button:hover::after, [data-testid="stDownloadButton"] button:hover::after {{
            background-position: -60% 0;
        }}
        [data-testid="stButton"] button:hover, [data-testid="stFormSubmitButton"] button:hover, [data-testid="stDownloadButton"] button:hover {{
            transform: translateY(-1px);
        }}

        /* ---- Tabs: smooth color transition + a crisp underline that slides in per active tab
           (data-testid="stTab" and data-st-inactive are Streamlit's own stable attributes). ---- */
        [data-testid="stTab"] {{
            position: relative; transition: color 0.2s ease;
        }}
        [data-testid="stTab"]::after {{
            content: ""; position: absolute; left: 8px; right: 8px; bottom: -1px; height: 2px;
            background: linear-gradient(90deg, {ACCENT}, {ROSE_GOLD});
            transform: scaleX(0); transform-origin: center; opacity: 0;
            transition: transform 0.25s cubic-bezier(.3,.9,.4,1), opacity 0.25s ease;
        }}
        [data-testid="stTab"]:not([data-st-inactive])::after {{
            transform: scaleX(1); opacity: 1;
        }}

        /* ---- Alerts (st.success/error/warning/info): a gentle pop-in. ---- */
        [data-testid="stAlert"] {{ animation: fadeUp 0.35s ease both; }}

        /* ---- Master Data & Analytics: hover-lift on specific keyed containers.
           Streamlit gives any st.container(key=...)/st.form(key=...) a stable
           ".st-key-<sanitized-key>" class — see docs on using `key` for custom CSS. ---- */
        .st-key-md_products_card, .st-key-md_machines_card,
        .st-key-md_material_card_Raw-Material, .st-key-md_material_card_Packaging-Material,
        .st-key-md_machine_status_card,
        .st-key-add_product_form, .st-key-add_machine_form,
        .st-key-add_material_form_Raw-Material, .st-key-add_material_form_Packaging-Material {{
            transition: transform 0.2s ease, box-shadow 0.2s ease;
        }}
        .st-key-md_products_card:hover, .st-key-md_machines_card:hover,
        .st-key-md_material_card_Raw-Material:hover, .st-key-md_material_card_Packaging-Material:hover,
        .st-key-md_machine_status_card:hover,
        .st-key-add_product_form:hover, .st-key-add_machine_form:hover,
        .st-key-add_material_form_Raw-Material:hover, .st-key-add_material_form_Packaging-Material:hover {{
            transform: translateY(-2px);
            box-shadow: 0 0 0 1px rgba(226,180,154,0.4), 0 10px 24px rgba(0,0,0,0.28);
        }}
        .st-key-analytics_trend_card {{ animation: fadeUp 0.55s ease both; }}
        </style>
        """,
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------
# Layout helper — the one reliable way to visually frame real widgets
# --------------------------------------------------------------------------

@contextmanager
def card(title: str | None = None, key: str | None = None):
    """A bordered, theme-colored box (via native st.container(border=True))
    that can safely contain real widgets, charts, forms, tables, etc.
    Pass `key` to make this specific container targetable from CSS via its
    Streamlit-generated `.st-key-<key>` class (see inject_global_css())."""
    with st.container(border=True, key=key):
        if title:
            st.markdown(f"<div style='font-weight:700; font-size:0.95rem; margin-bottom:0.7rem;'>{title}</div>",
                        unsafe_allow_html=True)
        yield


# --------------------------------------------------------------------------
# Pure-display components (each a single, self-contained HTML string/call)
# --------------------------------------------------------------------------

def render_pill(text: str) -> str:
    return f'<span class="cm-pill">{text}</span>'


def render_page_header(title: str, subtitle: str = "", icon: str = "", pills: list[str] | None = None) -> None:
    pills_html = "".join(render_pill(p) for p in (pills or []))
    st.markdown(
        f"""
        <div class="cm-pagehead">
            <div>
                <div class="cm-pagehead-title">{(icon + ' ') if icon else ''}{title}</div>
                {f'<div class="cm-pagehead-sub">{subtitle}</div>' if subtitle else ''}
            </div>
            <div>{pills_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(label: str, value: str, sub: str = "", status: str = "neutral", delay_ms: int = 0) -> None:
    color = STATUS_COLORS.get(status, MUTED)
    st.markdown(
        f"""
        <div class="cm-kpi cm-fadeup" style="--kpi-color:{color}; animation-delay:{delay_ms}ms;">
            <div class="cm-kpi-topbar"></div>
            <div class="cm-kpi-label"><span class="cm-dot" style="background:{color};"></span>{label}</div>
            <div class="cm-kpi-value">{value}</div>
            {f'<div class="cm-kpi-sub">{sub}</div>' if sub else ''}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_row(cards: list[dict]) -> None:
    """cards: list of {label, value, sub(optional), status(optional)} dicts.
    Cards fade up in a staggered sequence (left to right) for a polished entry."""
    cols = st.columns(len(cards))
    for i, (col, c) in enumerate(zip(cols, cards)):
        with col:
            render_kpi_card(c["label"], c["value"], c.get("sub", ""), c.get("status", "neutral"), delay_ms=i * 70)


def render_status_badge(label: str, status: str = "neutral") -> str:
    color = STATUS_COLORS.get(status, MUTED)
    sheen_class = " cm-badge-good" if status == "good" else ""
    return (f'<span class="cm-badge{sheen_class}" '
            f'style="background:{color}22; color:{color}; border:1px solid {color}66;">{label}</span>')


def render_empty_state(message: str, icon: str = "📭") -> None:
    st.markdown(
        f"""
        <div class="cm-empty cm-fadeup">
            <div style="font-size:2.1rem;">{icon}</div>
            <div style="margin-top:0.5rem;">{message}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_cosmetic_empty_state(icon_type: str = "serum", title: str = "", subtitle: str = "") -> None:
    """A luxury-cosmetic-themed empty state: a minimalist inline SVG (serum
    dropper bottle or lab beaker) with gently rising bubbles, used specifically
    on the Executive Dashboard and Department Analytics pages."""
    svg = _SERUM_BOTTLE_SVG if icon_type == "serum" else _BEAKER_SVG
    st.markdown(
        f"""
        <div class="cm-empty cm-fadeup">
            <div class="cm-empty-icon">{svg}</div>
            {f'<div class="cm-empty-title">{title}</div>' if title else ''}
            {f'<div class="cm-empty-sub">{subtitle}</div>' if subtitle else ''}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_machine_card(code: str, name: str, line_name: str, status: str) -> None:
    kind = machine_status_kind(status)
    color = STATUS_COLORS.get(kind, MUTED)
    radar_class = " cm-dot-radar" if status == "Running" else ""
    st.markdown(
        f"""
        <div class="cm-machine cm-fadeup">
          <div style="display:flex; justify-content:space-between; align-items:flex-start;">
            <div>
              <div style="font-weight:800; font-size:1.05rem;">{code}</div>
              <div style="color:{MUTED}; font-size:0.82rem;">{name}{' · ' + line_name if line_name else ''}</div>
            </div>
            <span class="cm-dot{radar_class}" style="width:12px;height:12px;background:{color}; box-shadow:0 0 8px {color};"></span>
          </div>
          <div style="margin-top:0.6rem;">{render_status_badge(status, kind)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_security_banner(message: str) -> None:
    st.markdown(f'<div class="cm-banner-warn">⚠️ {message}</div>', unsafe_allow_html=True)


def render_terminal(text: str) -> None:
    st.markdown(f'<div class="cm-terminal">{text}</div>', unsafe_allow_html=True)


def render_shimmer_progress(percent: float, label: str = "") -> None:
    """A custom progress bar with a continuous emerald-to-rose-gold shimmer
    sweeping across the fill — used in place of st.progress() wherever a
    'living' indicator is wanted (e.g. TV Mode's Target vs Actual)."""
    pct = max(0.0, min(100.0, percent))
    st.markdown(
        f"""
        <div>
          <div class="cm-progress-track"><div class="cm-progress-fill" style="width:{pct}%;"></div></div>
          {f'<div class="cm-progress-label">{label}</div>' if label else ''}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_live_dot(color: str = ACCENT, label: str = "") -> str:
    """An inline pulsing 'radar' dot + optional label, for plain (non-iframe)
    markdown contexts — e.g. a live status line on the Executive Dashboard."""
    dot = f'<span class="cm-dot cm-dot-radar" style="width:10px;height:10px;background:{color};"></span>'
    return dot + (f'<span style="margin-left:8px; font-weight:700; color:{TEXT};">{label}</span>' if label else "")


def _diff_rows_html(before: dict, after: dict, exclude: tuple) -> str:
    rows = []
    for k in after.keys():
        if k in exclude or k not in before:
            continue
        old_v, new_v = before.get(k), after.get(k)
        if str(old_v) == str(new_v):
            continue
        rows.append(
            f'<div class="cm-diff-row"><div class="cm-diff-field">{k}</div>'
            f'<div class="cm-diff-old">{old_v}</div><div class="cm-diff-arrow">→</div>'
            f'<div class="cm-diff-new">{new_v}</div></div>'
        )
    return "".join(rows) if rows else f'<div style="color:{MUTED};">No field-level changes.</div>'


def render_diff_block(before: dict, after: dict | None, exclude: tuple = ("id", "created_at", "entered_by", "department")) -> None:
    """Shows only the fields that actually changed, as Old → New rows.
    after=None means the record was deleted (shown as a plain notice)."""
    if after is None:
        st.markdown(
            f'<div class="cm-card" style="color:{DANGER};">🗑️ Record deleted. Last known values are in the "before" snapshot above.</div>',
            unsafe_allow_html=True,
        )
        return
    st.markdown(f'<div class="cm-card">{_diff_rows_html(before, after, exclude)}</div>', unsafe_allow_html=True)


def render_audit_card(table: str, record_id: int, action: str, performed_by: str, performed_at,
                       before: dict, after: dict | None, reason: str, delay_ms: int = 0) -> None:
    """One audit-log entry — header, before/after diff, and the mandatory
    correction reason — as a single fadeUp-animated card (built as one HTML
    string so the animation and stagger apply reliably in one shot)."""
    action_badge = render_status_badge(action, "bad" if action == "DELETE" else "warn")
    if after is None:
        diff_html = (f'<div style="color:{DANGER};">🗑️ Record deleted. '
                     f'Last known values are in the before snapshot.</div>')
    else:
        diff_html = _diff_rows_html(before, after, exclude=("id", "created_at", "entered_by", "department"))

    st.markdown(
        f"""
        <div class="cm-card cm-fadeup" style="animation-delay:{delay_ms}ms;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.6rem;">
                <div><b>{table}</b> · record #{record_id} &nbsp; {action_badge}</div>
                <div style="color:{MUTED}; font-size:0.82rem;">{performed_by} · {performed_at}</div>
            </div>
            <div>{diff_html}</div>
            <div style="margin-top:0.6rem; padding:0.55rem 0.9rem; background:{WARNING}1A;
                        border-left:3px solid {WARNING}; border-radius:6px; font-size:0.85rem;">
                <b>Reason:</b> {reason}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------
# Small client-side (pure front-end) widgets
# --------------------------------------------------------------------------

def render_live_header(countdown_seconds: int, label: str = "LIVE") -> None:
    """Pulsing dot + a real ticking clock + an auto-refresh countdown — all
    driven by client-side JS so they're smooth between Streamlit reruns.
    Restarts automatically each time the enclosing fragment reruns.
    """
    html = f"""
    <div style="display:flex; align-items:center; gap:20px; font-family:Inter,sans-serif;">
        <div style="display:flex; align-items:center;">
            <span class="cm-live-radar-dot"></span>
            <span style="color:{ACCENT};font-weight:800;letter-spacing:.06em;margin-left:8px;">{label}</span>
        </div>
        <div id="cm_clock" style="color:{TEXT};font-weight:700;font-size:1.05rem;font-variant-numeric:tabular-nums;"></div>
        <div id="cm_countdown" style="color:{MUTED};font-size:0.86rem;"></div>
    </div>
    <style>
    .cm-live-radar-dot {{
        display:inline-block; width:10px; height:10px; border-radius:50%;
        background:{ACCENT}; box-shadow:0 0 0 0 rgba(16,185,129,.7);
        animation: cmradar 1.8s ease-out infinite;
    }}
    @keyframes cmradar {{
        0%   {{ box-shadow: 0 0 0 0 rgba(16,185,129,.55); }}
        70%  {{ box-shadow: 0 0 0 14px rgba(16,185,129,0); }}
        100% {{ box-shadow: 0 0 0 0 rgba(16,185,129,0); }}
    }}
    @media (prefers-reduced-motion: reduce) {{
        .cm-live-radar-dot {{ animation-duration: 0.01ms !important; animation-iteration-count: 1 !important; }}
    }}
    </style>
    <script>
    function cmTick() {{
        var el = document.getElementById('cm_clock');
        if (el) el.innerText = new Date().toLocaleTimeString();
    }}
    cmTick();
    setInterval(cmTick, 1000);
    var cmRemaining = {int(countdown_seconds)};
    function cmCountdown() {{
        var el = document.getElementById('cm_countdown');
        if (!el) return;
        el.innerText = 'Refreshing in ' + cmRemaining + 's';
        cmRemaining = Math.max(0, cmRemaining - 1);
    }}
    cmCountdown();
    setInterval(cmCountdown, 1000);
    </script>
    """
    components.html(html, height=40)


def render_copy_button(text: str, label: str = "📋 Copy for WhatsApp", key: str = "cm_copy") -> None:
    """Best-effort clipboard copy: tries the modern Clipboard API, falls back
    to the legacy execCommand('copy') trick (which also works on a plain-HTTP
    LAN deployment, where the Clipboard API is blocked by browsers as an
    insecure origin). The Shift Summary page keeps st.code()'s own built-in
    copy icon right alongside this as a guaranteed-reliable fallback.
    """
    safe_text = json.dumps(text)
    html = f"""
    <div style="font-family:Inter,sans-serif;">
        <button id="{key}_btn" class="cm-copy-btn">{label}</button>
        <span id="{key}_status" class="cm-copy-status"></span>
    </div>
    <style>
    .cm-copy-btn {{
        position: relative; overflow: hidden;
        background:{ACCENT}; color:#06281C; border:none; border-radius:8px;
        padding:0.5rem 1rem; font-weight:700; cursor:pointer; font-size:0.9rem;
        transition: transform 0.15s ease;
    }}
    .cm-copy-btn::after {{
        content:""; position:absolute; inset:0; pointer-events:none;
        background: linear-gradient(120deg, transparent 30%, rgba(226,180,154,0.45) 50%, transparent 70%);
        background-size: 220% 100%; background-position: 160% 0;
        transition: background-position 0.6s ease;
    }}
    .cm-copy-btn:hover::after {{ background-position: -60% 0; }}
    .cm-copy-btn:hover {{ transform: translateY(-1px); }}
    .cm-copy-status {{
        color:{MUTED}; margin-left:10px; font-size:0.85rem; display:inline-flex; align-items:center; gap:4px;
    }}
    .cm-copy-tick {{ display:inline-block; animation: cmtickpop 0.35s ease both; color:{ACCENT}; }}
    @keyframes cmtickpop {{
        0%   {{ transform: scale(0.3); opacity: 0; }}
        60%  {{ transform: scale(1.15); opacity: 1; }}
        100% {{ transform: scale(1); opacity: 1; }}
    }}
    @media (prefers-reduced-motion: reduce) {{
        .cm-copy-btn, .cm-copy-btn::after, .cm-copy-tick {{
            animation-duration: 0.01ms !important; transition-duration: 0.01ms !important;
        }}
    }}
    </style>
    <script>
    document.getElementById("{key}_btn").addEventListener("click", function() {{
        var text = {safe_text};
        function fallbackCopy(t) {{
            var ta = document.createElement('textarea');
            ta.value = t; ta.style.position = 'fixed'; ta.style.opacity = '0';
            document.body.appendChild(ta); ta.focus(); ta.select();
            try {{ document.execCommand('copy'); }} catch (e) {{}}
            document.body.removeChild(ta);
        }}
        if (navigator.clipboard && window.isSecureContext) {{
            navigator.clipboard.writeText(text).catch(function() {{ fallbackCopy(text); }});
        }} else {{
            fallbackCopy(text);
        }}
        var status = document.getElementById("{key}_status");
        status.innerHTML = '<span class="cm-copy-tick">✓</span> Copied';
        setTimeout(function() {{ status.innerHTML = ""; }}, 2500);
    }});
    </script>
    """
    components.html(html, height=45)


def render_vault_icon(size_px: int = 48) -> str:
    """A calm, slowly-rotating sync ring around a minimalist database/vault
    icon — used on the Backups page next to the database size."""
    return f'<div style="width:{size_px}px; margin:0 auto;">{_VAULT_ICON_SVG}</div>'


def style_plotly(fig, height: int | None = None):
    """Dark, card-matching styling applied to every Plotly figure in the app."""
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        font=dict(family="Inter, sans-serif", color=TEXT, size=12),
        margin=dict(l=10, r=10, t=40, b=10),
        legend=dict(bgcolor="rgba(0,0,0,0)"),
        colorway=[ACCENT, "#60A5FA", WARNING, DANGER, "#A78BFA", "#34D399"],
    )
    fig.update_xaxes(gridcolor=BORDER, zerolinecolor=BORDER)
    fig.update_yaxes(gridcolor=BORDER, zerolinecolor=BORDER)
    if height:
        fig.update_layout(height=height)
    return fig
