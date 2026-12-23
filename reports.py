"""
reports.py — Excel/CSV export helpers, the Shift Handover Summary generator,
and the SQLite database backup helper.
"""
from __future__ import annotations

import io
import os
from datetime import date

import pandas as pd

import db


# --------------------------------------------------------------------------
# Exports
# --------------------------------------------------------------------------

def dataframes_to_excel_bytes(sheets: dict[str, pd.DataFrame]) -> bytes:
    """Multi-sheet .xlsx workbook, one sheet per DataFrame in `sheets`."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            safe_name = sheet_name[:31] if sheet_name else "Sheet1"  # Excel sheet-name limit
            (df if not df.empty else pd.DataFrame({"info": ["No records for the selected filters"]})).to_excel(
                writer, sheet_name=safe_name, index=False
            )
    return buf.getvalue()


def dataframe_to_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")


# --------------------------------------------------------------------------
# Shift Handover Summary
# --------------------------------------------------------------------------

def build_shift_summary(entry_date: date, shift: str) -> dict:
    prod_df = db.get_production_df(start_date=entry_date, end_date=entry_date, shift=shift)
    qc_df = db.get_qc_df(start_date=entry_date, end_date=entry_date, shift=shift)
    maint_df = db.get_maintenance_df(start_date=entry_date, end_date=entry_date, shift=shift)
    low_stock = db.get_low_stock_materials()

    planned = int(prod_df["planned_qty"].sum()) if not prod_df.empty else 0
    actual = int(prod_df["actual_qty"].sum()) if not prod_df.empty else 0
    rejected = int(prod_df["rejected_qty"].sum()) if not prod_df.empty else 0
    rejection_pct = round((rejected / actual) * 100, 2) if actual else 0.0

    samples_tested = int(qc_df["samples_tested"].sum()) if not qc_df.empty else 0
    passed = int(qc_df["passed_samples"].sum()) if not qc_df.empty else 0
    pass_pct = round((passed / samples_tested) * 100, 2) if samples_tested else 0.0

    open_downtime = float(maint_df.loc[maint_df["status"] == "Open", "downtime_minutes"].fillna(0).sum()) if not maint_df.empty else 0.0
    resolved_downtime = float(maint_df.loc[maint_df["status"] == "Resolved", "downtime_minutes"].fillna(0).sum()) if not maint_df.empty else 0.0

    return {
        "date": str(entry_date),
        "shift": shift,
        "planned_qty": planned,
        "actual_qty": actual,
        "rejected_qty": rejected,
        "rejection_pct": rejection_pct,
        "samples_tested": samples_tested,
        "qc_pass_pct": pass_pct,
        "open_downtime_minutes": round(open_downtime, 1),
        "resolved_downtime_minutes": round(resolved_downtime, 1),
        "low_stock_count": len(low_stock),
        "low_stock_items": low_stock,
        "production_rows": len(prod_df),
        "qc_rows": len(qc_df),
        "maintenance_rows": len(maint_df),
    }


def format_shift_summary_text(summary: dict) -> str:
    lines = [
        f"*CosmoTrack — Shift Handover Summary*",
        f"Date: {summary['date']}   Shift: {summary['shift']}",
        "",
        f"Production: {summary['actual_qty']} / {summary['planned_qty']} (Planned) units produced",
        f"Rejection Rate: {summary['rejection_pct']}% ({summary['rejected_qty']} rejected units)",
        f"QC Pass Rate: {summary['qc_pass_pct']}% ({summary['samples_tested']} samples tested)",
        f"Downtime — Open: {summary['open_downtime_minutes']} min | Resolved: {summary['resolved_downtime_minutes']} min",
        f"Low-Stock Alerts: {summary['low_stock_count']} item(s)",
    ]
    if summary["low_stock_items"]:
        lines.append("")
        lines.append("Low stock:")
        for item in summary["low_stock_items"][:10]:
            lines.append(f"  • {item['name']} ({item['material_code']}): {item['current_stock']} {item['unit']} left (reorder at {item['reorder_level']})")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Database backup (SQLite only — Postgres users should use pg_dump; see README)
# --------------------------------------------------------------------------

def is_sqlite() -> bool:
    return db.DATABASE_URL.startswith("sqlite")


def get_sqlite_backup_bytes() -> bytes | None:
    if not is_sqlite():
        return None
    path = db.DATABASE_URL.replace("sqlite:///", "", 1)
    if not os.path.isabs(path):
        path = os.path.join(os.getcwd(), path)
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return f.read()
