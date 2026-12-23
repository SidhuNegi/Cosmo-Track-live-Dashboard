"""
tests/test_db.py — Automated smoke/unit tests for CosmoTrack's data layer.

Run with:
    pytest tests/test_db.py -v

Each test gets a brand-new, throwaway SQLite file (via the `fresh_db` fixture),
so tests never touch your real cosmotrack.db and can run in any order.
"""
from __future__ import annotations

import importlib
import json
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db as db_module  # noqa: E402


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    """Point DATABASE_URL at a fresh temp SQLite file and reload db.py against it."""
    db_file = tmp_path / "test_cosmotrack.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    importlib.reload(db_module)
    db_module.init_db(seed_default_users=True, default_password="Test@12345")
    return db_module


# --------------------------------------------------------------------------
# RBAC
# --------------------------------------------------------------------------

def test_rbac_each_role_sees_only_its_own_pages():
    import auth
    assert auth.pages_for_role("production") == ["production_entry"]
    assert auth.pages_for_role("qc") == ["qc_entry"]
    assert auth.pages_for_role("maintenance") == ["maintenance_entry"]
    assert auth.pages_for_role("tv") == ["tv_mode"]
    assert set(auth.pages_for_role("store")) == {"inventory_ledger", "master_data"}


def test_rbac_admin_has_full_access():
    import auth
    admin_pages = set(auth.pages_for_role("admin"))
    expected = {
        "executive_dashboard", "tv_mode", "shift_summary", "analytics",
        "master_data", "user_management", "correction_console", "backups",
    }
    assert expected.issubset(admin_pages)


def test_rbac_no_cross_department_leakage():
    import auth
    for role in ("production", "qc", "maintenance"):
        pages = auth.pages_for_role(role)
        assert "user_management" not in pages
        assert "correction_console" not in pages
        assert "backups" not in pages


def test_password_hash_roundtrip():
    import auth
    hashed = auth.hash_password("Sup3rSecret!")
    assert auth.verify_password("Sup3rSecret!", hashed)
    assert not auth.verify_password("WrongPassword", hashed)


def test_seeded_users_can_log_in(fresh_db):
    u = fresh_db.get_user_by_username("prod_shift1")
    assert u is not None
    assert u.role == "production"
    assert u.shift == "A"
    assert u.is_active is True


# --------------------------------------------------------------------------
# Immutability of operator entries (structural check: no edit/delete helpers
# exist for operators — only the admin_* functions below, which both require
# a correction reason and write an audit row).
# --------------------------------------------------------------------------

def test_operators_have_no_edit_or_delete_functions(fresh_db):
    forbidden = ["update_production_entry", "delete_production_entry", "update_qc_entry",
                 "delete_qc_entry", "update_maintenance_entry", "delete_maintenance_entry"]
    for name in forbidden:
        assert not hasattr(fresh_db, name), f"db.py must not expose {name}() — only admin_update_record/admin_delete_record may mutate entries."


# --------------------------------------------------------------------------
# Duplicate batch number lock
# --------------------------------------------------------------------------

def test_duplicate_batch_number_is_blocked(fresh_db):
    product = fresh_db.get_products()[0]
    machine = fresh_db.get_machines()[0]

    fresh_db.add_production_entry(date.today(), "A", product.id, "BATCH-001", machine.id, 100, 95, 5, "prod_shift1")

    with pytest.raises(ValueError, match="already exists"):
        fresh_db.add_production_entry(date.today(), "A", product.id, "BATCH-001", machine.id, 100, 90, 10, "prod_shift2")


def test_same_batch_number_allowed_for_different_product(fresh_db):
    products = fresh_db.get_products()
    machine = fresh_db.get_machines()[0]
    fresh_db.add_production_entry(date.today(), "A", products[0].id, "BATCH-SHARED", machine.id, 100, 95, 5, "prod_shift1")
    # Different product, same batch string -> allowed (uniqueness is per-product).
    rec = fresh_db.add_production_entry(date.today(), "A", products[1].id, "BATCH-SHARED", machine.id, 50, 48, 2, "prod_shift1")
    assert rec.id is not None


# --------------------------------------------------------------------------
# Form-level validation
# --------------------------------------------------------------------------

def test_rejected_qty_cannot_exceed_actual_qty(fresh_db):
    product = fresh_db.get_products()[0]
    machine = fresh_db.get_machines()[0]
    with pytest.raises(ValueError, match="Rejected Qty"):
        fresh_db.add_production_entry(date.today(), "A", product.id, "BATCH-BAD", machine.id, 100, 10, 50, "prod_shift1")


def test_negative_quantities_are_rejected(fresh_db):
    product = fresh_db.get_products()[0]
    machine = fresh_db.get_machines()[0]
    with pytest.raises(ValueError):
        fresh_db.add_production_entry(date.today(), "A", product.id, "BATCH-NEG", machine.id, -5, 0, 0, "prod_shift1")


def test_qc_failed_samples_cannot_exceed_tested(fresh_db):
    with pytest.raises(ValueError, match="Failed Samples"):
        fresh_db.add_qc_entry(date.today(), "A", "BATCH-001", 10, 2, 15, "Leakage", "qc_shift1")


def test_mandatory_batch_and_machine_enforced(fresh_db):
    product = fresh_db.get_products()[0]
    machine = fresh_db.get_machines()[0]
    with pytest.raises(ValueError, match="Batch Number"):
        fresh_db.add_production_entry(date.today(), "A", product.id, "", machine.id, 10, 10, 0, "prod_shift1")
    with pytest.raises(ValueError, match="Machine"):
        fresh_db.add_production_entry(date.today(), "A", product.id, "BATCH-XYZ", None, 10, 10, 0, "prod_shift1")


# --------------------------------------------------------------------------
# Admin correction audit trail
# --------------------------------------------------------------------------

def test_admin_correction_requires_reason(fresh_db):
    product = fresh_db.get_products()[0]
    machine = fresh_db.get_machines()[0]
    rec = fresh_db.add_production_entry(date.today(), "A", product.id, "BATCH-AUD1", machine.id, 100, 90, 10, "prod_shift1")
    with pytest.raises(ValueError, match="Correction Reason"):
        fresh_db.admin_update_record("Production", rec.id, {"actual_qty": 95}, "admin", "")


def test_admin_correction_writes_before_after_snapshot(fresh_db):
    product = fresh_db.get_products()[0]
    machine = fresh_db.get_machines()[0]
    rec = fresh_db.add_production_entry(date.today(), "A", product.id, "BATCH-AUD2", machine.id, 100, 90, 10, "prod_shift1")

    fresh_db.admin_update_record("Production", rec.id, {"actual_qty": 92, "rejected_qty": 8}, "admin", "Operator mis-keyed the count")

    audit_df = fresh_db.get_audit_log_df()
    assert len(audit_df) == 1
    row = audit_df.iloc[0]
    assert row["action"] == "EDIT"
    assert row["reason"] == "Operator mis-keyed the count"
    assert row["by"] == "admin"

    before = json.loads(row["before"])
    after = json.loads(row["after"])
    assert before["actual_qty"] == 90
    assert after["actual_qty"] == 92


def test_admin_delete_requires_reason_and_logs(fresh_db):
    product = fresh_db.get_products()[0]
    machine = fresh_db.get_machines()[0]
    rec = fresh_db.add_production_entry(date.today(), "A", product.id, "BATCH-AUD3", machine.id, 100, 90, 10, "prod_shift1")

    with pytest.raises(ValueError, match="Correction Reason"):
        fresh_db.admin_delete_record("Production", rec.id, "admin", "   ")

    fresh_db.admin_delete_record("Production", rec.id, "admin", "Duplicate paper-register entry, removing digital copy")

    audit_df = fresh_db.get_audit_log_df()
    delete_rows = audit_df[audit_df["action"] == "DELETE"]
    assert len(delete_rows) == 1
    assert fresh_db.get_record_dict("Production", rec.id) is None


# --------------------------------------------------------------------------
# Shift auto-detection
# --------------------------------------------------------------------------

@pytest.mark.parametrize("hour,minute,expected", [
    (6, 0, "A"), (13, 59, "A"),
    (14, 0, "B"), (21, 59, "B"),
    (22, 0, "C"), (2, 0, "C"), (5, 59, "C"),
])
def test_shift_boundaries(hour, minute, expected):
    ts = datetime(2026, 1, 1, hour, minute)
    assert db_module.get_current_shift(ts) == expected


# --------------------------------------------------------------------------
# Inventory stock math + low-stock alerts
# --------------------------------------------------------------------------

def test_inventory_in_out_updates_live_stock_and_blocks_overdraw(fresh_db):
    material = fresh_db.get_materials(material_type="Raw Material")[0]
    opening = material.current_stock

    fresh_db.add_inventory_entry(date.today(), "A", material.id, "IN", 50, "store_admin")
    fresh_db.add_inventory_entry(date.today(), "A", material.id, "OUT", 20, "store_admin", reference_batch_no="BATCH-001")

    refreshed = fresh_db.get_materials(material_type="Raw Material")
    updated = next(m for m in refreshed if m.id == material.id)
    assert updated.current_stock == opening + 50 - 20

    with pytest.raises(ValueError, match="only"):
        fresh_db.add_inventory_entry(date.today(), "A", material.id, "OUT", updated.current_stock + 1000, "store_admin")


def test_low_stock_alert_triggers_below_reorder_level(fresh_db):
    material = fresh_db.add_material("RM-TEST", "Test Material", "Raw Material", "kg", current_stock=10, reorder_level=20)
    low = fresh_db.get_low_stock_materials()
    assert any(m["material_code"] == "RM-TEST" for m in low)


# --------------------------------------------------------------------------
# Legacy schema migration
# --------------------------------------------------------------------------

def test_migration_adds_missing_columns_to_legacy_table(tmp_path, monkeypatch):
    db_file = tmp_path / "legacy.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    importlib.reload(db_module)

    # Simulate a pre-upgrade database: production_entries exists but WITHOUT
    # the newer `shift_override` column, and it already has live data in it.
    with db_module.engine.begin() as conn:
        conn.execute(db_module.text("""
            CREATE TABLE production_entries (
                id INTEGER PRIMARY KEY,
                entry_date DATE, shift_name VARCHAR(1), department VARCHAR(30),
                product_id INTEGER, batch_no VARCHAR(60), machine_id INTEGER,
                planned_qty INTEGER, actual_qty INTEGER, rejected_qty INTEGER,
                entered_by VARCHAR(50), created_at DATETIME
            )
        """))
        conn.execute(db_module.text(
            "INSERT INTO production_entries (entry_date, shift_name, department, product_id, batch_no, "
            "machine_id, planned_qty, actual_qty, rejected_qty, entered_by, created_at) "
            "VALUES ('2025-01-01','A','Production',1,'LEGACY-BATCH',1,10,10,0,'legacy_user','2025-01-01 00:00:00')"
        ))

    db_module.migrate_db()  # must not raise, and must not touch existing rows

    inspector = db_module.inspect(db_module.engine)
    cols = {c["name"] for c in inspector.get_columns("production_entries")}
    assert "shift_override" in cols

    with db_module.engine.begin() as conn:
        row = conn.execute(db_module.text("SELECT batch_no, entered_by FROM production_entries")).fetchone()
        assert row[0] == "LEGACY-BATCH"
        assert row[1] == "legacy_user"

    # New tables defined in models (e.g. audit_log) must now exist too.
    assert "audit_log" in inspector.get_table_names()


def test_migrate_db_is_idempotent(fresh_db):
    # Calling migrate_db() repeatedly on an already-current schema must be a no-op, not an error.
    fresh_db.migrate_db()
    fresh_db.migrate_db()
    inspector = fresh_db.inspect(fresh_db.engine)
    assert "production_entries" in inspector.get_table_names()
