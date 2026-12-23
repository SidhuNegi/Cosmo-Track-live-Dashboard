"""
db.py — CosmoTrack data layer.

Everything the rest of the app knows about SQLite/PostgreSQL lives here:
engine/session setup, ORM models, indexes, migrations, and all read/write
helpers (including duplicate-batch locking and audit-log writes).

Switching database engines is a config change only:
    DATABASE_URL="sqlite:///cosmotrack.db"                         (default)
    DATABASE_URL="postgresql+psycopg2://user:pass@host:5432/dbname" (Supabase/Postgres)
No other file needs to change.
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import datetime, date, time as dtime, timezone
from typing import Optional

from sqlalchemy import (
    create_engine, Column, Integer, String, Float, Boolean, Date, DateTime,
    Text, ForeignKey, UniqueConstraint, Index, inspect, text,
)
from sqlalchemy.orm import declarative_base, sessionmaker, relationship, Session

# --------------------------------------------------------------------------
# Engine / Session
# --------------------------------------------------------------------------

def _get_database_url() -> str:
    """Resolve the DB URL: st.secrets (if running inside Streamlit) > env var > local sqlite file."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        try:
            import streamlit as st  # imported lazily so db.py / tests work without Streamlit running
            url = st.secrets.get("DATABASE_URL")
        except Exception:
            url = None
    return url or "sqlite:///cosmotrack.db"


DATABASE_URL = _get_database_url()

_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)

Base = declarative_base()


def _utcnow() -> datetime:
    """Naive UTC timestamp (SQLite-friendly) — replaces the deprecated datetime.utcnow()."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

SCHEMA_VERSION = 2  # bump whenever a migration is added to migrate_db()

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

SHIFTS = ["A", "B", "C"]
SHIFT_WINDOWS = {"A": (dtime(6, 0), dtime(14, 0)), "B": (dtime(14, 0), dtime(22, 0)), "C": (dtime(22, 0), dtime(6, 0))}

DEPARTMENTS = ["Production", "QC", "Maintenance", "Inventory"]

ROLE_DEPARTMENT = {
    "admin": "Management",
    "production": "Production",
    "qc": "QC",
    "maintenance": "Maintenance",
    "store": "Inventory",
    "tv": "TV Display",
}

DEFECT_CATEGORIES = ["Leakage", "Labeling", "Viscosity/pH", "Packaging Damage", "Shade Mismatch", "Other"]
MAINTENANCE_ISSUE_CATEGORIES = ["Mechanical", "Electrical", "Sensor/PLC", "Changeover", "Utility (Power/Air/Water)", "Other"]
MATERIAL_TYPES = ["Raw Material", "Packaging Material"]
MACHINE_STATUSES = ["Running", "Under Maintenance", "Idle"]


# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(120), default="")
    role = Column(String(20), nullable=False)        # admin | production | qc | maintenance | store | tv
    shift = Column(String(1), nullable=True)          # A / B / C / None
    department = Column(String(30), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=_utcnow)


class Product(Base):
    __tablename__ = "products"
    id = Column(Integer, primary_key=True)
    sku_code = Column(String(40), unique=True, nullable=False, index=True)
    name = Column(String(150), nullable=False)
    category = Column(String(80), default="")
    unit = Column(String(20), default="pcs")
    target_qty_per_shift = Column(Integer, default=0)
    is_active = Column(Boolean, default=True)


class Machine(Base):
    __tablename__ = "machines"
    id = Column(Integer, primary_key=True)
    machine_code = Column(String(40), unique=True, nullable=False, index=True)
    name = Column(String(150), nullable=False)
    line_name = Column(String(80), default="")
    status = Column(String(30), default="Running")
    is_active = Column(Boolean, default=True)


class RawMaterial(Base):
    __tablename__ = "raw_materials"
    id = Column(Integer, primary_key=True)
    material_code = Column(String(40), unique=True, nullable=False, index=True)
    name = Column(String(150), nullable=False)
    material_type = Column(String(30), default="Raw Material")
    unit = Column(String(20), default="kg")
    current_stock = Column(Float, default=0.0)
    reorder_level = Column(Float, default=0.0)
    is_active = Column(Boolean, default=True)


class ProductionEntry(Base):
    __tablename__ = "production_entries"
    id = Column(Integer, primary_key=True)
    entry_date = Column(Date, nullable=False, index=True)
    shift_name = Column(String(1), nullable=False, index=True)
    department = Column(String(30), default="Production", index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    batch_no = Column(String(60), nullable=False, index=True)
    machine_id = Column(Integer, ForeignKey("machines.id"), nullable=False)
    planned_qty = Column(Integer, default=0)
    actual_qty = Column(Integer, default=0)
    rejected_qty = Column(Integer, default=0)
    entered_by = Column(String(50), nullable=False)
    shift_override = Column(Boolean, default=False)
    created_at = Column(DateTime, default=_utcnow)

    product = relationship("Product")
    machine = relationship("Machine")

    __table_args__ = (
        UniqueConstraint("product_id", "batch_no", name="uq_product_batch"),
        Index("ix_prod_date_shift", "entry_date", "shift_name"),
    )


class QCEntry(Base):
    __tablename__ = "qc_entries"
    id = Column(Integer, primary_key=True)
    entry_date = Column(Date, nullable=False, index=True)
    shift_name = Column(String(1), nullable=False, index=True)
    department = Column(String(30), default="QC", index=True)
    batch_no = Column(String(60), nullable=False, index=True)
    samples_tested = Column(Integer, default=0)
    passed_samples = Column(Integer, default=0)
    failed_samples = Column(Integer, default=0)
    defect_category = Column(String(60), default="")
    entered_by = Column(String(50), nullable=False)
    shift_override = Column(Boolean, default=False)
    created_at = Column(DateTime, default=_utcnow)

    __table_args__ = (Index("ix_qc_date_shift", "entry_date", "shift_name"),)


class MaintenanceEntry(Base):
    __tablename__ = "maintenance_entries"
    id = Column(Integer, primary_key=True)
    entry_date = Column(Date, nullable=False, index=True)
    shift_name = Column(String(1), nullable=False, index=True)
    department = Column(String(30), default="Maintenance", index=True)
    machine_id = Column(Integer, ForeignKey("machines.id"), nullable=False)
    breakdown_start = Column(DateTime, nullable=False)
    restart_end = Column(DateTime, nullable=True)
    downtime_minutes = Column(Float, nullable=True)
    issue_category = Column(String(60), default="")
    status = Column(String(20), default="Open")  # Open | Resolved
    entered_by = Column(String(50), nullable=False)
    shift_override = Column(Boolean, default=False)
    created_at = Column(DateTime, default=_utcnow)

    machine = relationship("Machine")

    __table_args__ = (Index("ix_maint_date_shift", "entry_date", "shift_name"),)


class InventoryLedger(Base):
    __tablename__ = "inventory_ledger"
    id = Column(Integer, primary_key=True)
    entry_date = Column(Date, nullable=False, index=True)
    shift_name = Column(String(1), nullable=False, index=True)
    department = Column(String(30), default="Inventory", index=True)
    material_id = Column(Integer, ForeignKey("raw_materials.id"), nullable=False)
    transaction_type = Column(String(5), nullable=False)  # IN | OUT
    quantity = Column(Float, default=0.0)
    reference_batch_no = Column(String(60), nullable=True)
    remarks = Column(String(255), default="")
    entered_by = Column(String(50), nullable=False)
    created_at = Column(DateTime, default=_utcnow)

    material = relationship("RawMaterial")

    __table_args__ = (Index("ix_inv_date_shift", "entry_date", "shift_name"),)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id = Column(Integer, primary_key=True)
    table_name = Column(String(50), nullable=False)
    record_id = Column(Integer, nullable=False)
    action = Column(String(10), nullable=False)  # EDIT | DELETE
    before_data = Column(Text, nullable=True)
    after_data = Column(Text, nullable=True)
    correction_reason = Column(Text, nullable=False)
    performed_by = Column(String(50), nullable=False)
    performed_at = Column(DateTime, default=_utcnow)


class SchemaMeta(Base):
    __tablename__ = "schema_meta"
    id = Column(Integer, primary_key=True)
    version = Column(Integer, default=1)


ENTRY_MODELS = {
    "Production": ProductionEntry,
    "QC": QCEntry,
    "Maintenance": MaintenanceEntry,
    "Inventory": InventoryLedger,
}

# --------------------------------------------------------------------------
# Session helper
# --------------------------------------------------------------------------

@contextmanager
def get_session():
    session: Session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# --------------------------------------------------------------------------
# Init / Migration
# --------------------------------------------------------------------------

def init_db(seed_default_users: bool = True, default_password: str = "ChangeMe@123") -> None:
    """Create all tables if they don't exist, run migrations, seed defaults on first run."""
    Base.metadata.create_all(engine)
    migrate_db()
    with get_session() as s:
        if s.query(SchemaMeta).count() == 0:
            s.add(SchemaMeta(version=SCHEMA_VERSION))
        if seed_default_users and s.query(User).count() == 0:
            _seed_defaults(s, default_password)


def _seed_defaults(s: Session, default_password: str) -> None:
    from auth import hash_password  # local import avoids a hard circular dependency

    users = [
        ("admin", "admin", None, "Owner / Manager", "Factory Manager"),
        ("prod_shift1", "production", "A", "Production Operator - Shift A", "Line Operator"),
        ("prod_shift2", "production", "B", "Production Operator - Shift B", "Line Operator"),
        ("prod_shift3", "production", "C", "Production Operator - Shift C", "Line Operator"),
        ("qc_shift1", "qc", "A", "QC Inspector - Shift A", "QC Inspector"),
        ("qc_shift2", "qc", "B", "QC Inspector - Shift B", "QC Inspector"),
        ("qc_shift3", "qc", "C", "QC Inspector - Shift C", "QC Inspector"),
        ("maint_shift1", "maintenance", "A", "Maintenance Tech - Shift A", "Technician"),
        ("maint_shift2", "maintenance", "B", "Maintenance Tech - Shift B", "Technician"),
        ("maint_shift3", "maintenance", "C", "Maintenance Tech - Shift C", "Technician"),
        ("store_admin", "store", None, "Store / Inventory Admin", "Store Keeper"),
        ("tv_display", "tv", None, "Shop-Floor TV Display", "TV Display"),
    ]
    for username, role, shift, full_name, title in users:
        s.add(User(
            username=username,
            password_hash=hash_password(default_password),
            full_name=full_name,
            role=role,
            shift=shift,
            department=ROLE_DEPARTMENT[role],
            is_active=True,
        ))

    # A handful of starter master-data rows so forms aren't empty on first run.
    s.add_all([
        Product(sku_code="LIP-001", name="Matte Lipstick - Red 01", category="Lip", unit="pcs", target_qty_per_shift=2000),
        Product(sku_code="FND-002", name="Liquid Foundation 30ml", category="Face", unit="pcs", target_qty_per_shift=1500),
        Product(sku_code="SHP-003", name="Herbal Shampoo 200ml", category="Hair", unit="pcs", target_qty_per_shift=3000),
    ])
    s.add_all([
        Machine(machine_code="M-01", name="Lipstick Molding Line 1", line_name="Line 1", status="Running"),
        Machine(machine_code="M-02", name="Liquid Filling Line 2", line_name="Line 2", status="Running"),
        Machine(machine_code="M-03", name="Shampoo Filling Line 3", line_name="Line 3", status="Running"),
    ])
    s.add_all([
        RawMaterial(material_code="RM-WAX", name="Cosmetic Wax", material_type="Raw Material", unit="kg", current_stock=500, reorder_level=100),
        RawMaterial(material_code="RM-PIG", name="Red Pigment", material_type="Raw Material", unit="kg", current_stock=50, reorder_level=20),
        RawMaterial(material_code="PK-BTL30", name="30ml PET Bottle", material_type="Packaging Material", unit="pcs", current_stock=5000, reorder_level=1000),
        RawMaterial(material_code="PK-CTN", name="Export Carton Box", material_type="Packaging Material", unit="pcs", current_stock=300, reorder_level=100),
    ])


def migrate_db() -> None:
    """Lightweight, additive migrations for existing (pre-upgrade) databases.

    Uses SQLAlchemy's inspector to check what already exists and only adds what's
    missing, so it is safe to call on every startup and on both SQLite and Postgres.
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    # 1) Any brand-new tables defined in models but missing on disk (new installs
    #    of a feature added after the DB was first created).
    Base.metadata.create_all(engine)

    # 2) Column-level migrations: add columns that newer versions of CosmoTrack
    #    introduced, for users upgrading from an older database file.
    migrations = {
        "production_entries": {"shift_override": "BOOLEAN DEFAULT 0"},
        "qc_entries": {"shift_override": "BOOLEAN DEFAULT 0"},
        "maintenance_entries": {"shift_override": "BOOLEAN DEFAULT 0"},
        "raw_materials": {"is_active": "BOOLEAN DEFAULT 1"},
    }
    with engine.begin() as conn:
        for table, cols in migrations.items():
            if table not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table)}
            for col, ddl_type in cols.items():
                if col not in existing_cols:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl_type}"))


# --------------------------------------------------------------------------
# Shift detection
# --------------------------------------------------------------------------

def get_current_shift(now: Optional[datetime] = None) -> str:
    now = now or datetime.now()
    t = now.time()
    a_start, a_end = SHIFT_WINDOWS["A"]
    b_start, b_end = SHIFT_WINDOWS["B"]
    if a_start <= t < a_end:
        return "A"
    if b_start <= t < b_end:
        return "B"
    return "C"  # 22:00 -> 06:00, wraps past midnight


# --------------------------------------------------------------------------
# Validation helpers (raise ValueError with a user-facing message on failure)
# --------------------------------------------------------------------------

def _require_non_negative(**kwargs) -> None:
    for k, v in kwargs.items():
        if v is None or v < 0:
            raise ValueError(f"{k.replace('_', ' ').title()} cannot be negative.")


def check_duplicate_batch(session: Session, product_id: int, batch_no: str, exclude_id: int = None) -> bool:
    q = session.query(ProductionEntry).filter_by(product_id=product_id, batch_no=batch_no.strip())
    if exclude_id is not None:
        q = q.filter(ProductionEntry.id != exclude_id)
    return q.first() is not None


# --------------------------------------------------------------------------
# Writers (operator-facing: INSERT only, never edit/delete)
# --------------------------------------------------------------------------

def add_production_entry(entry_date: date, shift_name: str, product_id: int, batch_no: str,
                          machine_id: int, planned_qty: int, actual_qty: int, rejected_qty: int,
                          entered_by: str, shift_override: bool = False) -> ProductionEntry:
    batch_no = (batch_no or "").strip()
    if not batch_no:
        raise ValueError("Batch Number is mandatory.")
    if not machine_id:
        raise ValueError("Machine selection is mandatory.")
    _require_non_negative(planned_qty=planned_qty, actual_qty=actual_qty, rejected_qty=rejected_qty)
    if rejected_qty > actual_qty:
        raise ValueError("Rejected Qty cannot exceed Actual Produced Qty.")

    with get_session() as s:
        if check_duplicate_batch(s, product_id, batch_no):
            raise ValueError("Batch Number already exists! Please enter a unique Batch ID.")
        rec = ProductionEntry(
            entry_date=entry_date, shift_name=shift_name, product_id=product_id, batch_no=batch_no,
            machine_id=machine_id, planned_qty=planned_qty, actual_qty=actual_qty, rejected_qty=rejected_qty,
            entered_by=entered_by, shift_override=shift_override,
        )
        s.add(rec)
        s.flush()
        return rec


def add_qc_entry(entry_date: date, shift_name: str, batch_no: str, samples_tested: int,
                  passed_samples: int, failed_samples: int, defect_category: str,
                  entered_by: str, shift_override: bool = False) -> QCEntry:
    batch_no = (batch_no or "").strip()
    if not batch_no:
        raise ValueError("Batch Number is mandatory.")
    _require_non_negative(samples_tested=samples_tested, passed_samples=passed_samples, failed_samples=failed_samples)
    if failed_samples > samples_tested:
        raise ValueError("Failed Samples cannot exceed Samples Tested.")
    if passed_samples + failed_samples > samples_tested:
        raise ValueError("Passed + Failed Samples cannot exceed Samples Tested.")

    with get_session() as s:
        rec = QCEntry(
            entry_date=entry_date, shift_name=shift_name, batch_no=batch_no, samples_tested=samples_tested,
            passed_samples=passed_samples, failed_samples=failed_samples, defect_category=defect_category,
            entered_by=entered_by, shift_override=shift_override,
        )
        s.add(rec)
        s.flush()
        return rec


def add_maintenance_entry(entry_date: date, shift_name: str, machine_id: int, breakdown_start: datetime,
                           restart_end: Optional[datetime], issue_category: str, status: str,
                           entered_by: str, shift_override: bool = False) -> MaintenanceEntry:
    if not machine_id:
        raise ValueError("Machine selection is mandatory.")
    downtime_minutes = None
    if restart_end:
        if restart_end < breakdown_start:
            raise ValueError("Restart/End Time cannot be earlier than Breakdown Start Time.")
        downtime_minutes = round((restart_end - breakdown_start).total_seconds() / 60.0, 1)

    with get_session() as s:
        rec = MaintenanceEntry(
            entry_date=entry_date, shift_name=shift_name, machine_id=machine_id, breakdown_start=breakdown_start,
            restart_end=restart_end, downtime_minutes=downtime_minutes, issue_category=issue_category,
            status=status, entered_by=entered_by, shift_override=shift_override,
        )
        s.add(rec)
        s.flush()
        # Reflect breakdown on the machine's live status.
        m = s.get(Machine, machine_id)
        if m:
            m.status = "Under Maintenance" if status == "Open" else "Running"
        return rec


def add_inventory_entry(entry_date: date, shift_name: str, material_id: int, transaction_type: str,
                         quantity: float, entered_by: str, reference_batch_no: str = None,
                         remarks: str = "") -> InventoryLedger:
    if transaction_type not in ("IN", "OUT"):
        raise ValueError("Transaction type must be IN or OUT.")
    _require_non_negative(quantity=quantity)
    with get_session() as s:
        material = s.get(RawMaterial, material_id)
        if not material:
            raise ValueError("Select a valid Raw/Packaging Material.")
        if transaction_type == "OUT" and quantity > material.current_stock:
            raise ValueError(f"Cannot issue {quantity} {material.unit} — only {material.current_stock} {material.unit} in stock.")
        rec = InventoryLedger(
            entry_date=entry_date, shift_name=shift_name, material_id=material_id, transaction_type=transaction_type,
            quantity=quantity, reference_batch_no=reference_batch_no, remarks=remarks, entered_by=entered_by,
        )
        s.add(rec)
        material.current_stock += quantity if transaction_type == "IN" else -quantity
        s.flush()
        return rec


# --------------------------------------------------------------------------
# Admin-only corrections (every call writes an AuditLog row)
# --------------------------------------------------------------------------

def _model_to_dict(obj) -> dict:
    d = {}
    for col in obj.__table__.columns:
        val = getattr(obj, col.name)
        if isinstance(val, (datetime, date)):
            val = val.isoformat()
        d[col.name] = val
    return d


def admin_update_record(department: str, record_id: int, changes: dict, performed_by: str, correction_reason: str):
    if not correction_reason or not correction_reason.strip():
        raise ValueError("Correction Reason is mandatory for every edit.")
    model = ENTRY_MODELS[department]
    with get_session() as s:
        rec = s.get(model, record_id)
        if not rec:
            raise ValueError("Record not found.")
        before = _model_to_dict(rec)
        for k, v in changes.items():
            setattr(rec, k, v)
        s.flush()
        after = _model_to_dict(rec)
        s.add(AuditLog(
            table_name=model.__tablename__, record_id=record_id, action="EDIT",
            before_data=json.dumps(before, default=str), after_data=json.dumps(after, default=str),
            correction_reason=correction_reason.strip(), performed_by=performed_by,
        ))


def admin_delete_record(department: str, record_id: int, performed_by: str, correction_reason: str):
    if not correction_reason or not correction_reason.strip():
        raise ValueError("Correction Reason is mandatory for every deletion.")
    model = ENTRY_MODELS[department]
    with get_session() as s:
        rec = s.get(model, record_id)
        if not rec:
            raise ValueError("Record not found.")
        before = _model_to_dict(rec)
        s.add(AuditLog(
            table_name=model.__tablename__, record_id=record_id, action="DELETE",
            before_data=json.dumps(before, default=str), after_data=None,
            correction_reason=correction_reason.strip(), performed_by=performed_by,
        ))
        s.delete(rec)


def get_record_dict(department: str, record_id: int) -> Optional[dict]:
    """Raw column values (not joined display names) — used to pre-fill the admin correction form."""
    model = ENTRY_MODELS[department]
    with get_session() as s:
        rec = s.get(model, record_id)
        return _model_to_dict(rec) if rec else None


def get_audit_log_df(limit: int = 500):
    import pandas as pd
    with get_session() as s:
        rows = s.query(AuditLog).order_by(AuditLog.performed_at.desc()).limit(limit).all()
        return pd.DataFrame([{
            "id": r.id, "table": r.table_name, "record_id": r.record_id, "action": r.action,
            "before": r.before_data, "after": r.after_data, "reason": r.correction_reason,
            "by": r.performed_by, "at": r.performed_at,
        } for r in rows])


# --------------------------------------------------------------------------
# Query helpers (DataFrames, used by dashboard / exports / reports)
# --------------------------------------------------------------------------

def _apply_common_filters(query, model, start_date=None, end_date=None, shift=None):
    if start_date:
        query = query.filter(model.entry_date >= start_date)
    if end_date:
        query = query.filter(model.entry_date <= end_date)
    if shift and shift != "All":
        query = query.filter(model.shift_name == shift)
    return query


def get_production_df(start_date=None, end_date=None, shift=None, product_id=None):
    import pandas as pd
    with get_session() as s:
        q = s.query(ProductionEntry)
        q = _apply_common_filters(q, ProductionEntry, start_date, end_date, shift)
        if product_id:
            q = q.filter(ProductionEntry.product_id == product_id)
        rows = q.order_by(ProductionEntry.entry_date.desc()).all()
        return pd.DataFrame([{
            "id": r.id, "entry_date": r.entry_date, "shift_name": r.shift_name,
            "sku_code": r.product.sku_code if r.product else None,
            "product_name": r.product.name if r.product else None,
            "batch_no": r.batch_no,
            "machine": r.machine.name if r.machine else None,
            "planned_qty": r.planned_qty, "actual_qty": r.actual_qty, "rejected_qty": r.rejected_qty,
            "entered_by": r.entered_by, "created_at": r.created_at,
        } for r in rows])


def get_qc_df(start_date=None, end_date=None, shift=None):
    import pandas as pd
    with get_session() as s:
        q = _apply_common_filters(s.query(QCEntry), QCEntry, start_date, end_date, shift)
        rows = q.order_by(QCEntry.entry_date.desc()).all()
        return pd.DataFrame([{
            "id": r.id, "entry_date": r.entry_date, "shift_name": r.shift_name, "batch_no": r.batch_no,
            "samples_tested": r.samples_tested, "passed_samples": r.passed_samples,
            "failed_samples": r.failed_samples, "defect_category": r.defect_category,
            "entered_by": r.entered_by, "created_at": r.created_at,
        } for r in rows])


def get_maintenance_df(start_date=None, end_date=None, shift=None):
    import pandas as pd
    with get_session() as s:
        q = _apply_common_filters(s.query(MaintenanceEntry), MaintenanceEntry, start_date, end_date, shift)
        rows = q.order_by(MaintenanceEntry.entry_date.desc()).all()
        return pd.DataFrame([{
            "id": r.id, "entry_date": r.entry_date, "shift_name": r.shift_name,
            "machine": r.machine.name if r.machine else None,
            "breakdown_start": r.breakdown_start, "restart_end": r.restart_end,
            "downtime_minutes": r.downtime_minutes, "issue_category": r.issue_category,
            "status": r.status, "entered_by": r.entered_by, "created_at": r.created_at,
        } for r in rows])


def get_inventory_df(start_date=None, end_date=None, shift=None):
    import pandas as pd
    with get_session() as s:
        q = _apply_common_filters(s.query(InventoryLedger), InventoryLedger, start_date, end_date, shift)
        rows = q.order_by(InventoryLedger.entry_date.desc()).all()
        return pd.DataFrame([{
            "id": r.id, "entry_date": r.entry_date, "shift_name": r.shift_name,
            "material_code": r.material.material_code if r.material else None,
            "material_name": r.material.name if r.material else None,
            "transaction_type": r.transaction_type, "quantity": r.quantity,
            "reference_batch_no": r.reference_batch_no, "remarks": r.remarks,
            "entered_by": r.entered_by, "created_at": r.created_at,
        } for r in rows])


def get_low_stock_materials():
    with get_session() as s:
        rows = s.query(RawMaterial).filter(
            RawMaterial.is_active == True,  # noqa: E712
            RawMaterial.current_stock <= RawMaterial.reorder_level,
        ).all()
        return [{"material_code": r.material_code, "name": r.name, "current_stock": r.current_stock,
                  "reorder_level": r.reorder_level, "unit": r.unit} for r in rows]


def get_products(active_only: bool = True):
    with get_session() as s:
        q = s.query(Product)
        if active_only:
            q = q.filter(Product.is_active == True)  # noqa: E712
        return q.order_by(Product.sku_code).all()


def get_machines(active_only: bool = True):
    with get_session() as s:
        q = s.query(Machine)
        if active_only:
            q = q.filter(Machine.is_active == True)  # noqa: E712
        return q.order_by(Machine.machine_code).all()


def get_materials(active_only: bool = True, material_type: Optional[str] = None):
    with get_session() as s:
        q = s.query(RawMaterial)
        if active_only:
            q = q.filter(RawMaterial.is_active == True)  # noqa: E712
        if material_type:
            q = q.filter(RawMaterial.material_type == material_type)
        return q.order_by(RawMaterial.material_code).all()


def get_users():
    with get_session() as s:
        return s.query(User).order_by(User.role, User.username).all()


def get_user_by_username(username: str) -> Optional[User]:
    with get_session() as s:
        return s.query(User).filter(User.username == username.strip()).first()


# --------------------------------------------------------------------------
# User management (admin-only, called from the User Management page)
# --------------------------------------------------------------------------

def create_user(username: str, password_hash: str, full_name: str, role: str, shift: Optional[str]) -> User:
    username = username.strip()
    if not username:
        raise ValueError("Username is mandatory.")
    with get_session() as s:
        if s.query(User).filter(User.username == username).first():
            raise ValueError(f"Username '{username}' already exists.")
        rec = User(
            username=username, password_hash=password_hash, full_name=full_name or username,
            role=role, shift=shift, department=ROLE_DEPARTMENT.get(role, "General"), is_active=True,
        )
        s.add(rec)
        s.flush()
        return rec


def set_user_active(user_id: int, is_active: bool) -> None:
    with get_session() as s:
        u = s.get(User, user_id)
        if u:
            u.is_active = is_active


def reset_user_password(user_id: int, new_password_hash: str) -> None:
    with get_session() as s:
        u = s.get(User, user_id)
        if not u:
            raise ValueError("User not found.")
        u.password_hash = new_password_hash


# --------------------------------------------------------------------------
# Master data management
# --------------------------------------------------------------------------

def add_product(sku_code: str, name: str, category: str, unit: str, target_qty_per_shift: int) -> Product:
    sku_code = sku_code.strip()
    if not sku_code or not name.strip():
        raise ValueError("SKU Code and Name are mandatory.")
    with get_session() as s:
        if s.query(Product).filter(Product.sku_code == sku_code).first():
            raise ValueError(f"SKU Code '{sku_code}' already exists.")
        rec = Product(sku_code=sku_code, name=name.strip(), category=category, unit=unit,
                       target_qty_per_shift=target_qty_per_shift, is_active=True)
        s.add(rec)
        s.flush()
        return rec


def add_machine(machine_code: str, name: str, line_name: str, status: str = "Running") -> Machine:
    machine_code = machine_code.strip()
    if not machine_code or not name.strip():
        raise ValueError("Machine Code and Name are mandatory.")
    with get_session() as s:
        if s.query(Machine).filter(Machine.machine_code == machine_code).first():
            raise ValueError(f"Machine Code '{machine_code}' already exists.")
        rec = Machine(machine_code=machine_code, name=name.strip(), line_name=line_name, status=status, is_active=True)
        s.add(rec)
        s.flush()
        return rec


def set_machine_status(machine_id: int, status: str) -> None:
    with get_session() as s:
        m = s.get(Machine, machine_id)
        if m:
            m.status = status


def add_material(material_code: str, name: str, material_type: str, unit: str,
                  current_stock: float, reorder_level: float) -> RawMaterial:
    material_code = material_code.strip()
    if not material_code or not name.strip():
        raise ValueError("Material Code and Name are mandatory.")
    _require_non_negative(current_stock=current_stock, reorder_level=reorder_level)
    with get_session() as s:
        if s.query(RawMaterial).filter(RawMaterial.material_code == material_code).first():
            raise ValueError(f"Material Code '{material_code}' already exists.")
        rec = RawMaterial(material_code=material_code, name=name.strip(), material_type=material_type,
                           unit=unit, current_stock=current_stock, reorder_level=reorder_level, is_active=True)
        s.add(rec)
        s.flush()
        return rec


def update_material_reorder_level(material_id: int, new_reorder_level: float) -> None:
    _require_non_negative(new_reorder_level=new_reorder_level)
    with get_session() as s:
        m = s.get(RawMaterial, material_id)
        if m:
            m.reorder_level = new_reorder_level


def set_record_active(table: str, record_id: int, is_active: bool) -> None:
    model = {"products": Product, "machines": Machine, "raw_materials": RawMaterial}[table]
    with get_session() as s:
        rec = s.get(model, record_id)
        if rec:
            rec.is_active = is_active
