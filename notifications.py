"""
notifications.py — Telegram bot and SMTP email delivery for the Shift Handover
Summary (and any other alert text the app wants to push, e.g. low-stock pings).

All credentials are read from .streamlit/secrets.toml (see secrets.toml.example).
Every function fails soft: it returns (False, "reason") instead of raising, so a
missing/incorrect config never crashes the Streamlit app — it just surfaces a
clear message to the admin.
"""
from __future__ import annotations

import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests
import streamlit as st


def _secret(section: str, key: str, default=None):
    try:
        return st.secrets[section][key]
    except Exception:
        try:
            return st.secrets[key]  # allow a flat (non-nested) secrets.toml too
        except Exception:
            return default


def telegram_is_configured() -> bool:
    return bool(_secret("telegram", "telegram_bot_token")) and bool(_secret("telegram", "telegram_chat_id"))


def smtp_is_configured() -> bool:
    return bool(_secret("smtp", "smtp_host")) and bool(_secret("smtp", "smtp_user"))


def send_telegram_message(text: str) -> tuple[bool, str]:
    token = _secret("telegram", "telegram_bot_token")
    chat_id = _secret("telegram", "telegram_chat_id")
    if not token or not chat_id:
        return False, "Telegram is not configured. Add telegram_bot_token and telegram_chat_id to secrets.toml."
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"},
            timeout=10,
        )
        if resp.status_code == 200:
            return True, "Sent to Telegram."
        return False, f"Telegram API error ({resp.status_code}): {resp.text[:200]}"
    except requests.RequestException as e:
        return False, f"Could not reach Telegram: {e}"


def send_email(subject: str, body: str) -> tuple[bool, str]:
    host = _secret("smtp", "smtp_host")
    port = int(_secret("smtp", "smtp_port", 587))
    user = _secret("smtp", "smtp_user")
    password = _secret("smtp", "smtp_password")
    sender = _secret("smtp", "smtp_from", user)
    to_raw = _secret("smtp", "smtp_to", "")
    recipients = [addr.strip() for addr in to_raw.split(",") if addr.strip()]

    if not host or not user or not recipients:
        return False, "Email is not configured. Add smtp_host, smtp_user, smtp_password and smtp_to to secrets.toml."

    try:
        msg = MIMEMultipart()
        msg["From"] = sender
        msg["To"] = ", ".join(recipients)
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))

        with smtplib.SMTP(host, port, timeout=15) as server:
            server.starttls()
            server.login(user, password)
            server.sendmail(sender, recipients, msg.as_string())
        return True, f"Emailed to {', '.join(recipients)}."
    except Exception as e:
        return False, f"Email send failed: {e}"


def send_shift_summary_now(summary_text: str, send_telegram: bool = True, send_email_alert: bool = True) -> list[tuple[str, bool, str]]:
    """Push the same formatted summary to whichever channels are configured and enabled.
    Returns a list of (channel, success, message) so the UI can show per-channel status.
    """
    results = []
    if send_telegram:
        ok, msg = send_telegram_message(summary_text)
        results.append(("Telegram", ok, msg))
    if send_email_alert:
        ok, msg = send_email("CosmoTrack — Shift Handover Summary", summary_text)
        results.append(("Email", ok, msg))
    return results
