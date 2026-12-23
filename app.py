"""
app.py — CosmoTrack: Live Manufacturing Intelligence System.

Single entry point. Role-based st.navigation() means a user's sidebar only ever
contains the page functions their role is allowed to see (auth.ROLE_PAGES) — no
unauthorized page is even constructed, let alone rendered.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

import auth
import db
import notifications
import reports
import ui_theme

# --------------------------------------------------------------------------
# Page config & global styling
# --------------------------------------------------------------------------

st.set_page_config(page_title="CosmoTrack — Live Manufacturing Intelligence", page_icon="🧴", layout="wide")
ui_theme.inject_global_css()


@st.cache_resource
def _bootstrap_db():
    db.init_db()
    return True


_bootstrap_db()


# --------------------------------------------------------------------------
# Small shared UI helpers
# --------------------------------------------------------------------------

def date_preset_picker(key_prefix: str, default: str = "Today"):
    preset = st.selectbox("Date Range", ["Today", "Last 30 Days", "Custom Range"],
                           index=["Today", "Last 30 Days", "Custom Range"].index(default), key=f"{key_prefix}_preset")
    today = date.today()
    if preset == "Today":
        return today, today
    if preset == "Last 30 Days":
        return today - timedelta(days=29), today
    c1, c2 = st.columns(2)
    start = c1.date_input("From Date", value=today - timedelta(days=7), key=f"{key_prefix}_start")
    end = c2.date_input("To Date", value=today, key=f"{key_prefix}_end")
    return start, end


def render_filter_bar(key_prefix: str, default_preset: str = "Today", show_product: bool = True):
    with ui_theme.card():
        c1, c2, c3 = st.columns([2, 1, 1.4])
        with c1:
            start, end = date_preset_picker(key_prefix, default_preset)
        with c2:
            shift = st.selectbox("Shift", ["All"] + db.SHIFTS, key=f"{key_prefix}_shift")
        product_id = None
        with c3:
            if show_product:
                products = db.get_products()
                options = ["All"] + [f"{p.sku_code} — {p.name}" for p in products]
                choice = st.selectbox("Product / SKU", options, key=f"{key_prefix}_product")
                if choice != "All":
                    sku = choice.split(" — ")[0]
                    match = next((p for p in products if p.sku_code == sku), None)
                    product_id = match.id if match else None
    return start, end, shift, product_id


def describe_filters(start, end, shift: str, extra: str | None = None) -> list:
    pills = [f"📅 {start.strftime('%d %b %Y')}" if start == end else f"📅 {start.strftime('%d %b')} – {end.strftime('%d %b %Y')}",
             f"🕐 Shift {shift}" if shift != "All" else "🕐 All Shifts"]
    if extra:
        pills.append(extra)
    return pills


def render_kpi_row(prod_df: pd.DataFrame, qc_df: pd.DataFrame, maint_df: pd.DataFrame, low_stock: list):
    planned = int(prod_df["planned_qty"].sum()) if not prod_df.empty else 0
    actual = int(prod_df["actual_qty"].sum()) if not prod_df.empty else 0
    rejected = int(prod_df["rejected_qty"].sum()) if not prod_df.empty else 0
    rejection_pct = round((rejected / actual) * 100, 1) if actual else 0.0

    tested = int(qc_df["samples_tested"].sum()) if not qc_df.empty else 0
    passed = int(qc_df["passed_samples"].sum()) if not qc_df.empty else 0
    pass_pct = round((passed / tested) * 100, 1) if tested else 0.0

    open_downtime = float(maint_df.loc[maint_df["status"] == "Open", "downtime_minutes"].fillna(0).sum()) if not maint_df.empty else 0.0
    target_pct = round((actual / planned) * 100, 1) if planned else None

    ui_theme.render_kpi_row([
        {"label": "Actual / Planned Output", "value": f"{actual:,} / {planned:,}",
         "sub": (f"{target_pct}% of target" if target_pct is not None else "No plan set"), "status": "neutral"},
        {"label": "Rejection Rate", "value": f"{rejection_pct}%", "sub": f"{rejected:,} units rejected",
         "status": ui_theme.rejection_status(rejection_pct) if actual else "neutral"},
        {"label": "QC Pass Rate", "value": f"{pass_pct}%", "sub": f"{tested:,} samples tested",
         "status": ui_theme.qc_pass_status(pass_pct) if tested else "neutral"},
        {"label": "Open Downtime", "value": f"{open_downtime:,.0f} min",
         "status": ui_theme.downtime_status(open_downtime)},
        {"label": "Low-Stock Alerts", "value": f"{len(low_stock)}",
         "status": ui_theme.low_stock_status(len(low_stock))},
    ])


def render_production_chart(prod_df: pd.DataFrame):
    with ui_theme.card("📊 Production: Planned vs Actual"):
        if prod_df.empty:
            ui_theme.render_cosmetic_empty_state("serum", "No Production Data Yet",
                                                  "Try expanding your date range or shift filter.")
            return
        by_day = prod_df.groupby("entry_date", as_index=False)[["planned_qty", "actual_qty", "rejected_qty"]].sum()
        by_day = by_day.sort_values("entry_date")
        fig = px.bar(by_day, x="entry_date", y=["planned_qty", "actual_qty"], barmode="group",
                     labels={"value": "Units", "entry_date": "Date", "variable": "Metric"})
        ui_theme.style_plotly(fig)
        st.plotly_chart(fig, use_container_width=True)


def render_rejection_trend(prod_df: pd.DataFrame):
    with ui_theme.card("📉 Rejection % Trend"):
        if prod_df.empty:
            ui_theme.render_cosmetic_empty_state("serum", "No Rejection Data Yet",
                                                  "Try expanding your date range or shift filter.")
            return
        by_day = prod_df.groupby("entry_date", as_index=False)[["actual_qty", "rejected_qty"]].sum()
        by_day["rejection_pct"] = (by_day["rejected_qty"] / by_day["actual_qty"].replace(0, pd.NA) * 100).fillna(0).round(2)
        fig = px.line(by_day.sort_values("entry_date"), x="entry_date", y="rejection_pct", markers=True,
                      labels={"rejection_pct": "Rejection %", "entry_date": "Date"})
        ui_theme.style_plotly(fig)
        st.plotly_chart(fig, use_container_width=True)


def render_downtime_pareto(maint_df: pd.DataFrame):
    with ui_theme.card("🛠️ Downtime by Machine (minutes)"):
        if maint_df.empty:
            ui_theme.render_empty_state("No downtime logged for this date range.", icon="✅")
            return
        by_machine = maint_df.groupby("machine", as_index=False)["downtime_minutes"].sum().sort_values(
            "downtime_minutes", ascending=False)
        fig = px.bar(by_machine, x="machine", y="downtime_minutes",
                     labels={"downtime_minutes": "Minutes", "machine": "Machine"})
        ui_theme.style_plotly(fig)
        st.plotly_chart(fig, use_container_width=True)


def render_low_stock_table(low_stock: list):
    with ui_theme.card("📦 Low-Stock Alerts"):
        if not low_stock:
            st.markdown(ui_theme.render_status_badge("All materials are above their reorder level", "good"),
                        unsafe_allow_html=True)
            return
        st.dataframe(pd.DataFrame(low_stock), use_container_width=True, hide_index=True)


# --------------------------------------------------------------------------
# PAGE: Production Entry  (prod_shift1/2/3)
# --------------------------------------------------------------------------

def page_production_entry():
    auth.require_role(["production", "admin"])
    user = auth.current_user()
    ui_theme.render_page_header("Production Entry", icon="🏭",
                                 subtitle="Duplicate batch numbers are blocked automatically — once submitted, an entry is locked.")

    products = db.get_products()
    machines = db.get_machines()
    if not products or not machines:
        ui_theme.render_empty_state("No active Products or Machines are configured yet. Ask the Factory Manager to set up Master Data.", icon="⚙️")
        return

    auto_shift = db.get_current_shift()
    with st.form("production_entry_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        entry_date = c1.date_input("Date", value=date.today())
        shift = c2.selectbox(f"Shift (auto-detected: Shift {auto_shift})", db.SHIFTS, index=db.SHIFTS.index(auto_shift))

        product = st.selectbox("Product / SKU *", products, format_func=lambda p: f"{p.sku_code} — {p.name}")
        batch_no = st.text_input("Batch Number *", placeholder="e.g. BATCH-2026-001")
        machine = st.selectbox("Machine *", machines, format_func=lambda m: f"{m.machine_code} — {m.name}")

        c3, c4, c5 = st.columns(3)
        planned_qty = c3.number_input("Planned Qty", min_value=0, step=1, value=0)
        actual_qty = c4.number_input("Actual Produced Qty", min_value=0, step=1, value=0)
        rejected_qty = c5.number_input("Rejected Qty", min_value=0, step=1, value=0)

        submitted = st.form_submit_button("Submit Entry", type="primary", use_container_width=True)
        if submitted:
            try:
                db.add_production_entry(
                    entry_date, shift, product.id, batch_no, machine.id,
                    int(planned_qty), int(actual_qty), int(rejected_qty),
                    entered_by=user["username"], shift_override=(shift != auto_shift),
                )
                st.success(f"Production entry saved for Batch **{batch_no}**.")
            except ValueError as e:
                st.error(str(e))

    st.markdown("####")
    with ui_theme.card("My submissions today"):
        df = db.get_production_df(start_date=date.today(), end_date=date.today())
        if not df.empty:
            df = df[df["entered_by"] == user["username"]]
        if df.empty:
            ui_theme.render_empty_state("No submissions yet today.")
        else:
            st.dataframe(df.drop(columns=["id"], errors="ignore"), use_container_width=True, hide_index=True)
    st.caption("Entries cannot be edited or deleted once submitted. Contact the Factory Manager for corrections.")


# --------------------------------------------------------------------------
# PAGE: QC Inspection Entry  (qc_shift1/2/3)
# --------------------------------------------------------------------------

def page_qc_entry():
    auth.require_role(["qc", "admin"])
    user = auth.current_user()
    ui_theme.render_page_header("Quality Control Inspection Entry", icon="🔬",
                                 subtitle="Failed samples can never exceed samples tested.")

    recent = db.get_production_df(start_date=date.today() - timedelta(days=7), end_date=date.today())
    recent_batches = sorted(recent["batch_no"].dropna().unique().tolist()) if not recent.empty else []

    auto_shift = db.get_current_shift()
    with st.form("qc_entry_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        entry_date = c1.date_input("Date", value=date.today())
        shift = c2.selectbox(f"Shift (auto-detected: Shift {auto_shift})", db.SHIFTS, index=db.SHIFTS.index(auto_shift))

        if recent_batches:
            batch_choice = st.selectbox("Batch Number *", ["Type manually..."] + recent_batches)
            batch_no = st.text_input("Enter Batch Number") if batch_choice == "Type manually..." else batch_choice
        else:
            batch_no = st.text_input("Batch Number *")

        c3, c4, c5 = st.columns(3)
        samples_tested = c3.number_input("Samples Tested", min_value=0, step=1, value=0)
        passed_samples = c4.number_input("Passed Samples", min_value=0, step=1, value=0)
        failed_samples = c5.number_input("Failed Samples", min_value=0, step=1, value=0)

        defect_category = st.selectbox("Defect Category", db.DEFECT_CATEGORIES)

        submitted = st.form_submit_button("Submit Entry", type="primary", use_container_width=True)
        if submitted:
            try:
                db.add_qc_entry(
                    entry_date, shift, batch_no, int(samples_tested), int(passed_samples), int(failed_samples),
                    defect_category, entered_by=user["username"], shift_override=(shift != auto_shift),
                )
                st.success(f"QC entry saved for Batch **{batch_no}**.")
            except ValueError as e:
                st.error(str(e))

    st.markdown("####")
    with ui_theme.card("My submissions today"):
        df = db.get_qc_df(start_date=date.today(), end_date=date.today())
        if not df.empty:
            df = df[df["entered_by"] == user["username"]]
        if df.empty:
            ui_theme.render_empty_state("No submissions yet today.")
        else:
            st.dataframe(df.drop(columns=["id"], errors="ignore"), use_container_width=True, hide_index=True)
    st.caption("Entries cannot be edited or deleted once submitted. Contact the Factory Manager for corrections.")


# --------------------------------------------------------------------------
# PAGE: Machine Breakdown & Downtime  (maint_shift1/2/3)
# --------------------------------------------------------------------------

def page_maintenance_entry():
    auth.require_role(["maintenance", "admin"])
    user = auth.current_user()
    ui_theme.render_page_header("Machine Breakdown & Downtime", icon="🛠️",
                                 subtitle="Downtime minutes are calculated automatically from Start and Restart times.")

    machines = db.get_machines()
    if not machines:
        ui_theme.render_empty_state("No active Machines are configured yet. Ask the Factory Manager to set up Master Data.", icon="⚙️")
        return

    auto_shift = db.get_current_shift()
    with st.form("maintenance_entry_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        entry_date = c1.date_input("Date", value=date.today())
        shift = c2.selectbox(f"Shift (auto-detected: Shift {auto_shift})", db.SHIFTS, index=db.SHIFTS.index(auto_shift))

        machine = st.selectbox("Machine *", machines, format_func=lambda m: f"{m.machine_code} — {m.name}")
        issue_category = st.selectbox("Issue Category", db.MAINTENANCE_ISSUE_CATEGORIES)
        status = st.selectbox("Status", ["Open", "Resolved"])

        c3, c4 = st.columns(2)
        bd_date = c3.date_input("Breakdown Start Date", value=date.today())
        bd_time = c4.time_input("Breakdown Start Time", value=datetime.now().time().replace(microsecond=0))

        restart_dt = None
        if status == "Resolved":
            c5, c6 = st.columns(2)
            rs_date = c5.date_input("Restart/End Date", value=date.today())
            rs_time = c6.time_input("Restart/End Time", value=datetime.now().time().replace(microsecond=0))
            restart_dt = datetime.combine(rs_date, rs_time)

        submitted = st.form_submit_button("Submit Entry", type="primary", use_container_width=True)
        if submitted:
            try:
                breakdown_start = datetime.combine(bd_date, bd_time)
                if status == "Resolved" and restart_dt is None:
                    raise ValueError("Restart/End Time is required to mark this breakdown as Resolved.")
                rec = db.add_maintenance_entry(
                    entry_date, shift, machine.id, breakdown_start, restart_dt, issue_category, status,
                    entered_by=user["username"], shift_override=(shift != auto_shift),
                )
                extra = f" — downtime: {rec.downtime_minutes} min" if rec.downtime_minutes is not None else ""
                st.success(f"Maintenance entry saved for {machine.name}{extra}.")
            except ValueError as e:
                st.error(str(e))

    st.markdown("####")
    with ui_theme.card("My submissions today"):
        df = db.get_maintenance_df(start_date=date.today(), end_date=date.today())
        if not df.empty:
            df = df[df["entered_by"] == user["username"]]
        if df.empty:
            ui_theme.render_empty_state("No submissions yet today.")
        else:
            st.dataframe(df.drop(columns=["id"], errors="ignore"), use_container_width=True, hide_index=True)
    st.caption("Entries cannot be edited or deleted once submitted. Contact the Factory Manager for corrections.")


# --------------------------------------------------------------------------
# PAGE: Raw Material / Packaging Ledger + Master Data  (store_admin)
# --------------------------------------------------------------------------

def page_inventory_ledger():
    auth.require_role(["store", "admin"])
    user = auth.current_user()
    ui_theme.render_page_header("Raw Material & Packaging Ledger", icon="📦",
                                 subtitle="Live stock updates automatically with every IN/OUT entry.")

    materials = db.get_materials()
    if not materials:
        ui_theme.render_empty_state("No active Raw/Packaging Materials are configured yet. Set them up under Master Data.", icon="⚙️")
        return

    auto_shift = db.get_current_shift()
    with st.form("inventory_entry_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        entry_date = c1.date_input("Date", value=date.today())
        shift = c2.selectbox(f"Shift (auto-detected: Shift {auto_shift})", db.SHIFTS, index=db.SHIFTS.index(auto_shift))

        material = st.selectbox("Material *", materials,
                                 format_func=lambda m: f"{m.material_code} — {m.name} ({m.current_stock} {m.unit} in stock)")
        transaction_type = st.radio("Transaction Type", ["IN (Receipt)", "OUT (Batch Consumption)"], horizontal=True)
        quantity = st.number_input(f"Quantity ({material.unit})", min_value=0.0, step=1.0, value=0.0)
        reference_batch_no = st.text_input("Reference Batch Number (for OUT / consumption)", value="")
        remarks = st.text_input("Remarks", value="")

        submitted = st.form_submit_button("Submit Entry", type="primary", use_container_width=True)
        if submitted:
            try:
                db.add_inventory_entry(
                    entry_date, shift, material.id, "IN" if transaction_type.startswith("IN") else "OUT",
                    float(quantity), entered_by=user["username"],
                    reference_batch_no=reference_batch_no or None, remarks=remarks,
                )
                st.success("Inventory ledger entry saved.")
            except ValueError as e:
                st.error(str(e))

    st.markdown("####")
    with ui_theme.card("Live Stock & Reorder Status"):
        mats = db.get_materials()
        rows = [{"Code": m.material_code, "Name": m.name, "Type": m.material_type, "Stock": m.current_stock,
                 "Unit": m.unit, "Reorder Level": m.reorder_level,
                 "Status": "⚠️ LOW STOCK" if m.current_stock <= m.reorder_level else "✅ OK"} for m in mats]
        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        else:
            ui_theme.render_empty_state("No materials configured yet.")

    st.markdown("####")
    with ui_theme.card("Recent Ledger Entries (last 30 days)"):
        df = db.get_inventory_df(start_date=date.today() - timedelta(days=30), end_date=date.today())
        if df.empty:
            ui_theme.render_empty_state("No ledger entries in the last 30 days.")
        else:
            st.dataframe(df.drop(columns=["id"], errors="ignore"), use_container_width=True, hide_index=True)


# --------------------------------------------------------------------------
# PAGE: Master Data  (admin: full, store: materials only)
# --------------------------------------------------------------------------

def _active_toggle_table(df: pd.DataFrame, table_name: str, search_cols: list, key: str):
    """A searchable table where only the 'Active' column is editable — wired
    to db.set_record_active(), which already existed but wasn't used anywhere."""
    query = st.text_input("🔎 Search", key=f"{key}_search", placeholder="Filter by name or code…")
    view_df = df
    if query:
        mask = pd.Series(False, index=df.index)
        for col in search_cols:
            mask = mask | df[col].astype(str).str.contains(query, case=False, na=False)
        view_df = df[mask]

    if view_df.empty:
        ui_theme.render_empty_state("No matching records.")
        return

    disabled_cols = [c for c in view_df.columns if c != "Active"]
    edited = st.data_editor(view_df, use_container_width=True, hide_index=True, key=f"{key}_editor",
                             disabled=disabled_cols)
    if st.button("Save Active Status Changes", key=f"{key}_save"):
        before = view_df.set_index("ID")["Active"]
        after = edited.set_index("ID")["Active"]
        changed = after[after != before]
        for record_id, is_active in changed.items():
            db.set_record_active(table_name, int(record_id), bool(is_active))
        if len(changed):
            st.success(f"Updated active status for {len(changed)} record(s).")
            st.rerun()
        else:
            st.info("No changes to save.")


def _render_product_master():
    products = db.get_products(active_only=False)
    df = pd.DataFrame([{"ID": p.id, "SKU": p.sku_code, "Name": p.name, "Category": p.category,
                         "Unit": p.unit, "Target/Shift": p.target_qty_per_shift, "Active": p.is_active}
                        for p in products])
    with ui_theme.card("Products / SKUs", key="md_products_card"):
        _active_toggle_table(df, "products", ["SKU", "Name", "Category"], key="products")
    st.markdown("####")
    with st.form("add_product_form", clear_on_submit=True):
        st.markdown("**Add New Product / SKU**")
        c1, c2 = st.columns(2)
        sku_code = c1.text_input("SKU Code *")
        name = c2.text_input("Product Name *")
        c3, c4, c5 = st.columns(3)
        category = c3.text_input("Category", value="")
        unit = c4.text_input("Unit", value="pcs")
        target_qty = c5.number_input("Target Qty / Shift", min_value=0, step=1, value=0)
        if st.form_submit_button("Add Product", type="primary"):
            try:
                db.add_product(sku_code, name, category, unit, int(target_qty))
                st.success(f"Product '{sku_code}' added.")
                st.rerun()
            except ValueError as e:
                st.error(str(e))


def _render_machine_master():
    machines = db.get_machines(active_only=False)
    df = pd.DataFrame([{"ID": m.id, "Code": m.machine_code, "Name": m.name, "Line": m.line_name,
                         "Status": m.status, "Active": m.is_active} for m in machines])
    with ui_theme.card("Machines / Lines", key="md_machines_card"):
        _active_toggle_table(df, "machines", ["Code", "Name", "Line"], key="machines")

    st.markdown("####")
    with st.form("add_machine_form", clear_on_submit=True):
        st.markdown("**Add New Machine / Line**")
        c1, c2, c3 = st.columns(3)
        machine_code = c1.text_input("Machine Code *")
        name = c2.text_input("Machine Name *")
        line_name = c3.text_input("Line Name", value="")
        if st.form_submit_button("Add Machine", type="primary"):
            try:
                db.add_machine(machine_code, name, line_name)
                st.success(f"Machine '{machine_code}' added.")
                st.rerun()
            except ValueError as e:
                st.error(str(e))

    if machines:
        st.markdown("####")
        with ui_theme.card("Update Machine Status", key="md_machine_status_card"):
            m = st.selectbox("Machine", machines, format_func=lambda x: f"{x.machine_code} — {x.name}", key="status_machine_pick")
            new_status = st.selectbox("New Status", db.MACHINE_STATUSES, index=db.MACHINE_STATUSES.index(m.status), key="status_machine_val")
            if st.button("Update Status"):
                db.set_machine_status(m.id, new_status)
                st.success(f"{m.name} status set to {new_status}.")
                st.rerun()


def _render_material_master(material_type: str):
    materials = db.get_materials(active_only=False, material_type=material_type)
    df = pd.DataFrame([{"ID": m.id, "Code": m.material_code, "Name": m.name, "Unit": m.unit,
                         "Current Stock": m.current_stock, "Reorder Level": m.reorder_level, "Active": m.is_active}
                        for m in materials])

    with ui_theme.card(f"{material_type}s", key=f"md_material_card_{material_type}"):
        if df.empty:
            ui_theme.render_empty_state(f"No {material_type.lower()}s configured yet.")
        else:
            query = st.text_input("🔎 Search", key=f"search_{material_type}", placeholder="Filter by name or code…")
            view_df = df
            if query:
                mask = (df["Code"].astype(str).str.contains(query, case=False, na=False)
                        | df["Name"].astype(str).str.contains(query, case=False, na=False))
                view_df = df[mask]
            if view_df.empty:
                ui_theme.render_empty_state("No matching records.")
            else:
                edited = st.data_editor(
                    view_df, use_container_width=True, hide_index=True, key=f"editor_{material_type}",
                    disabled=["ID", "Code", "Name", "Unit", "Current Stock"],
                    column_config={"Reorder Level": st.column_config.NumberColumn(min_value=0.0)},
                )
                if st.button("Save Changes", key=f"save_{material_type}"):
                    before, after = view_df.set_index("ID"), edited.set_index("ID")
                    n_updates = 0
                    for record_id in after.index:
                        if after.loc[record_id, "Reorder Level"] != before.loc[record_id, "Reorder Level"]:
                            db.update_material_reorder_level(int(record_id), float(after.loc[record_id, "Reorder Level"]))
                            n_updates += 1
                        if after.loc[record_id, "Active"] != before.loc[record_id, "Active"]:
                            db.set_record_active("raw_materials", int(record_id), bool(after.loc[record_id, "Active"]))
                            n_updates += 1
                    if n_updates:
                        st.success(f"Saved {n_updates} change(s).")
                        st.rerun()
                    else:
                        st.info("No changes to save.")

    st.markdown("####")
    with st.form(f"add_material_form_{material_type}", clear_on_submit=True):
        st.markdown(f"**Add New {material_type}**")
        c1, c2 = st.columns(2)
        material_code = c1.text_input("Material Code *")
        name = c2.text_input("Name *")
        c3, c4, c5 = st.columns(3)
        unit = c3.text_input("Unit", value="kg" if material_type == "Raw Material" else "pcs")
        current_stock = c4.number_input("Opening Stock", min_value=0.0, step=1.0, value=0.0)
        reorder_level = c5.number_input("Reorder Level", min_value=0.0, step=1.0, value=0.0)
        if st.form_submit_button(f"Add {material_type}", type="primary"):
            try:
                db.add_material(material_code, name, material_type, unit, float(current_stock), float(reorder_level))
                st.success(f"{material_type} '{material_code}' added.")
                st.rerun()
            except ValueError as e:
                st.error(str(e))


def _render_reorder_alerts():
    low_stock = db.get_low_stock_materials()
    render_low_stock_table(low_stock)


def page_master_data():
    auth.require_role(["admin", "store"])
    user = auth.current_user()
    ui_theme.render_page_header("Master Data", icon="🗂️", subtitle="Products, machines, materials, and reorder thresholds.")

    if user["role"] == "admin":
        tab_names = ["Products / SKUs", "Machines", "Raw Materials", "Packaging Materials", "Reorder Alerts"]
    else:
        tab_names = ["Raw Materials", "Packaging Materials", "Reorder Alerts"]

    tabs = st.tabs(tab_names)
    for name, tab in zip(tab_names, tabs):
        with tab:
            if name == "Products / SKUs":
                _render_product_master()
            elif name == "Machines":
                _render_machine_master()
            elif name == "Raw Materials":
                _render_material_master("Raw Material")
            elif name == "Packaging Materials":
                _render_material_master("Packaging Material")
            elif name == "Reorder Alerts":
                _render_reorder_alerts()


# --------------------------------------------------------------------------
# PAGE: Executive Live Dashboard  (admin)
# --------------------------------------------------------------------------

def page_executive_dashboard():
    auth.require_role(["admin"])
    ui_theme.render_page_header("Executive Live Dashboard", icon="📊", subtitle="Real-time plant performance at a glance.")

    start, end, shift, product_id = render_filter_bar("exec", default_preset="Today")
    refresh_min = st.sidebar.select_slider("Dashboard auto-refresh (minutes)", options=[1, 2, 3, 5], value=2, key="exec_refresh_min")

    pills_html = "".join(ui_theme.render_pill(p) for p in describe_filters(start, end, shift))
    st.markdown(f"<div style='margin:0.7rem 0 1.1rem;'>{pills_html}</div>", unsafe_allow_html=True)

    @st.fragment(run_every=refresh_min * 60)
    def _live_block():
        prod_df = db.get_production_df(start, end, shift, product_id)
        qc_df = db.get_qc_df(start, end, shift)
        maint_df = db.get_maintenance_df(start, end, shift)
        low_stock = db.get_low_stock_materials()

        render_kpi_row(prod_df, qc_df, maint_df, low_stock)
        st.markdown("####")
        col1, col2 = st.columns(2)
        with col1:
            render_production_chart(prod_df)
        with col2:
            render_rejection_trend(prod_df)
        render_downtime_pareto(maint_df)
        render_low_stock_table(low_stock)
        st.markdown(
            ui_theme.render_live_dot(ui_theme.ACCENT, f"Live · updated {datetime.now().strftime('%H:%M:%S')} · refreshes every {refresh_min} min"),
            unsafe_allow_html=True,
        )

    _live_block()


# --------------------------------------------------------------------------
# PAGE: Shop-Floor TV Mode  (tv_display, admin)
# --------------------------------------------------------------------------

def page_tv_mode():
    auth.require_role(["tv", "admin"])
    user = auth.current_user()

    if user["role"] == "tv":
        st.markdown(
            """<style>
            [data-testid="stSidebar"] { display: none; }
            [data-testid="stSidebarCollapsedControl"] { display: none; }
            </style>""",
            unsafe_allow_html=True,
        )

    # Tight spacing so the whole board fits a single 16:9 screen without scrolling.
    st.markdown(
        """<style>
        div.block-container { padding-top: 0.9rem !important; padding-bottom: 0.6rem !important; }
        div[data-testid="stVerticalBlock"] { gap: 0.5rem; }
        </style>""",
        unsafe_allow_html=True,
    )

    refresh_sec = 60

    @st.fragment(run_every=refresh_sec)
    def _tv_block():
        today = date.today()
        shift = db.get_current_shift()
        prod_df = db.get_production_df(today, today)
        qc_df = db.get_qc_df(today, today)
        maint_df = db.get_maintenance_df(today, today)
        machines = db.get_machines()

        planned = int(prod_df["planned_qty"].sum()) if not prod_df.empty else 0
        actual = int(prod_df["actual_qty"].sum()) if not prod_df.empty else 0
        pct = min(100, round((actual / planned) * 100, 1)) if planned else 0

        tested = int(qc_df["samples_tested"].sum()) if not qc_df.empty else 0
        passed = int(qc_df["passed_samples"].sum()) if not qc_df.empty else 0
        pass_pct = round((passed / tested) * 100, 1) if tested else 0.0

        open_downtime = float(maint_df.loc[maint_df["status"] == "Open", "downtime_minutes"].fillna(0).sum()) if not maint_df.empty else 0.0

        # ---- Top bar: brand · shift pill · live pulse · clock · countdown ----
        top_l, top_r = st.columns([1.6, 2])
        with top_l:
            st.markdown(
                f"<div style='display:flex; align-items:center; gap:12px;'>"
                f"<span style='font-size:1.4rem; font-weight:800;'>🧴 CosmoTrack</span>"
                f"{ui_theme.render_pill('Shift ' + shift)}</div>",
                unsafe_allow_html=True,
            )
        with top_r:
            ui_theme.render_live_header(countdown_seconds=refresh_sec)

        # ---- 4 KPI cards ----
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            ui_theme.render_kpi_card("Target vs Actual", f"{actual:,} / {planned:,}")
            ui_theme.render_shimmer_progress(pct, label=f"{pct}% of target")
        with c2:
            ui_theme.render_kpi_card("Units Produced Today", f"{actual:,}")
        with c3:
            ui_theme.render_kpi_card("Quality Pass %", f"{pass_pct}%", sub=f"{tested:,} samples tested",
                                      status=ui_theme.qc_pass_status(pass_pct) if tested else "neutral")
        with c4:
            ui_theme.render_kpi_card("Open Downtime", f"{open_downtime:,.0f} min",
                                      status=ui_theme.downtime_status(open_downtime))

        # ---- Shift-wise output: chart (left) + Shift A/B/C cards (right) ----
        col_chart, col_shifts = st.columns([2, 1])
        with col_chart:
            with ui_theme.card("Shift-wise Output (Today)"):
                if not prod_df.empty:
                    by_shift = prod_df.groupby("shift_name", as_index=False)["actual_qty"].sum()
                    fig = px.bar(by_shift, x="shift_name", y="actual_qty",
                                 labels={"shift_name": "Shift", "actual_qty": "Units"})
                    ui_theme.style_plotly(fig, height=210)
                    st.plotly_chart(fig, use_container_width=True)
                else:
                    ui_theme.render_empty_state("No production logged yet today.")
        with col_shifts:
            by_shift_map = prod_df.groupby("shift_name")["actual_qty"].sum().to_dict() if not prod_df.empty else {}
            for s in db.SHIFTS:
                is_now = s == shift
                units = int(by_shift_map.get(s, 0))
                border = ui_theme.ACCENT if is_now else ui_theme.BORDER
                st.markdown(
                    f"<div class='cm-card' style='border-color:{border}; padding:0.6rem 1rem; margin-bottom:0.45rem;'>"
                    f"<div style='color:{ui_theme.MUTED}; font-size:0.74rem; font-weight:700;'>SHIFT {s}{' · NOW' if is_now else ''}</div>"
                    f"<div style='font-size:1.25rem; font-weight:800;'>{units:,} units</div></div>",
                    unsafe_allow_html=True,
                )

        # ---- Machine status: 3-column grid of machine cards ----
        st.markdown("<div style='font-weight:700; margin: 0.2rem 0 0.4rem;'>Machine Status</div>", unsafe_allow_html=True)
        if machines:
            m_cols = st.columns(3)
            for i, m in enumerate(machines):
                with m_cols[i % 3]:
                    ui_theme.render_machine_card(m.machine_code, m.name, m.line_name, m.status)
        else:
            ui_theme.render_empty_state("No machines configured.")

    _tv_block()


# --------------------------------------------------------------------------
# PAGE: Shift Handover Summary  (admin)
# --------------------------------------------------------------------------

def page_shift_summary():
    auth.require_role(["admin"])
    ui_theme.render_page_header("Shift Handover Summary", icon="🔁",
                                 subtitle="Compile and push the handover report for any date & shift.")

    with ui_theme.card():
        c1, c2 = st.columns(2)
        entry_date = c1.date_input("Date", value=date.today())
        shift = c2.selectbox("Shift", db.SHIFTS)

    summary = reports.build_shift_summary(entry_date, shift)
    summary_text = reports.format_shift_summary_text(summary)

    st.markdown("####")
    ui_theme.render_kpi_row([
        {"label": "Output", "value": f"{summary['actual_qty']:,} / {summary['planned_qty']:,}", "status": "neutral"},
        {"label": "Rejection %", "value": f"{summary['rejection_pct']}%",
         "status": ui_theme.rejection_status(summary["rejection_pct"]) if summary["actual_qty"] else "neutral"},
        {"label": "QC Pass %", "value": f"{summary['qc_pass_pct']}%",
         "status": ui_theme.qc_pass_status(summary["qc_pass_pct"]) if summary["samples_tested"] else "neutral"},
        {"label": "Open Downtime", "value": f"{summary['open_downtime_minutes']} min",
         "status": ui_theme.downtime_status(summary["open_downtime_minutes"])},
    ])

    st.markdown("####")
    with ui_theme.card("Report Preview"):
        ui_theme.render_terminal(summary_text)
        st.caption("Use the copy icon on the box below, or the WhatsApp button, to copy the report text.")
        st.code(summary_text, language=None)

    st.markdown("####")
    with ui_theme.card("Send Now"):
        col_send, col_copy = st.columns([2, 1])
        with col_send:
            send_tg = st.checkbox("Send via Telegram", value=notifications.telegram_is_configured())
            send_em = st.checkbox("Send via Email", value=notifications.smtp_is_configured())
            if st.button("📤 Send Shift Summary Now", type="primary"):
                results = notifications.send_shift_summary_now(summary_text, send_tg, send_em)
                if not results:
                    st.warning("Select at least one channel to send on.")
                for channel, ok, msg in results:
                    (st.success if ok else st.error)(f"**{channel}**: {msg}")
        with col_copy:
            st.markdown("<div style='height:1.7rem'></div>", unsafe_allow_html=True)
            ui_theme.render_copy_button(summary_text, label="📋 Copy for WhatsApp", key="shift_summary_copy")


# --------------------------------------------------------------------------
# PAGE: Department Analytics  (admin)
# --------------------------------------------------------------------------

def _analytics_kpi_cards(department: str, df: pd.DataFrame):
    if department == "Production":
        planned = int(df["planned_qty"].sum()) if not df.empty else 0
        actual = int(df["actual_qty"].sum()) if not df.empty else 0
        rejected = int(df["rejected_qty"].sum()) if not df.empty else 0
        rej_pct = round((rejected / actual) * 100, 1) if actual else 0.0
        ui_theme.render_kpi_row([
            {"label": "Planned Qty", "value": f"{planned:,}"},
            {"label": "Actual Qty", "value": f"{actual:,}"},
            {"label": "Rejected Qty", "value": f"{rejected:,}"},
            {"label": "Rejection %", "value": f"{rej_pct}%", "status": ui_theme.rejection_status(rej_pct) if actual else "neutral"},
        ])
    elif department == "QC":
        tested = int(df["samples_tested"].sum()) if not df.empty else 0
        passed = int(df["passed_samples"].sum()) if not df.empty else 0
        failed = int(df["failed_samples"].sum()) if not df.empty else 0
        pass_pct = round((passed / tested) * 100, 1) if tested else 0.0
        ui_theme.render_kpi_row([
            {"label": "Samples Tested", "value": f"{tested:,}"},
            {"label": "Passed", "value": f"{passed:,}"},
            {"label": "Failed", "value": f"{failed:,}"},
            {"label": "Pass Rate", "value": f"{pass_pct}%", "status": ui_theme.qc_pass_status(pass_pct) if tested else "neutral"},
        ])
    elif department == "Maintenance":
        total_dt = float(df["downtime_minutes"].fillna(0).sum()) if not df.empty else 0.0
        open_dt = float(df.loc[df["status"] == "Open", "downtime_minutes"].fillna(0).sum()) if not df.empty else 0.0
        n_open = int((df["status"] == "Open").sum()) if not df.empty else 0
        n_resolved = int((df["status"] == "Resolved").sum()) if not df.empty else 0
        ui_theme.render_kpi_row([
            {"label": "Total Downtime", "value": f"{total_dt:,.0f} min"},
            {"label": "Open Downtime", "value": f"{open_dt:,.0f} min", "status": ui_theme.downtime_status(open_dt)},
            {"label": "Open Incidents", "value": f"{n_open}"},
            {"label": "Resolved Incidents", "value": f"{n_resolved}"},
        ])
    else:
        in_qty = float(df.loc[df["transaction_type"] == "IN", "quantity"].sum()) if not df.empty else 0.0
        out_qty = float(df.loc[df["transaction_type"] == "OUT", "quantity"].sum()) if not df.empty else 0.0
        ui_theme.render_kpi_row([
            {"label": "Total Received (IN)", "value": f"{in_qty:,.0f}"},
            {"label": "Total Consumed (OUT)", "value": f"{out_qty:,.0f}"},
            {"label": "Net Change", "value": f"{in_qty - out_qty:,.0f}"},
        ])


def _analytics_trend_chart(department: str, df: pd.DataFrame):
    if department == "Production":
        trend = df.groupby("entry_date", as_index=False)[["planned_qty", "actual_qty"]].sum().sort_values("entry_date")
        fig = px.line(trend, x="entry_date", y=["planned_qty", "actual_qty"], markers=True,
                      labels={"value": "Units", "entry_date": "Date", "variable": "Metric"})
    elif department == "QC":
        trend = df.groupby("entry_date", as_index=False)[["samples_tested", "passed_samples"]].sum().sort_values("entry_date")
        fig = px.line(trend, x="entry_date", y=["samples_tested", "passed_samples"], markers=True,
                      labels={"value": "Count", "entry_date": "Date", "variable": "Metric"})
    elif department == "Maintenance":
        trend = df.groupby("entry_date", as_index=False)["downtime_minutes"].sum().sort_values("entry_date")
        fig = px.bar(trend, x="entry_date", y="downtime_minutes", labels={"downtime_minutes": "Minutes", "entry_date": "Date"})
    else:
        trend = df.groupby(["entry_date", "transaction_type"], as_index=False)["quantity"].sum()
        fig = px.bar(trend, x="entry_date", y="quantity", color="transaction_type", barmode="group",
                     labels={"quantity": "Qty", "entry_date": "Date", "transaction_type": "Type"})
    ui_theme.style_plotly(fig)
    st.plotly_chart(fig, use_container_width=True)


def page_analytics():
    auth.require_role(["admin"])
    ui_theme.render_page_header("Department Analytics", icon="📈", subtitle="Historical reporting across every department.")

    with ui_theme.card():
        t1, t2, t3, t4 = st.columns([1, 1.6, 1, 1.4])
        with t1:
            department = st.selectbox("Department", db.DEPARTMENTS, key="analytics_dept")
        with t2:
            start, end = date_preset_picker("analytics", default="Last 30 Days")
        with t3:
            shift = st.selectbox("Shift", ["All"] + db.SHIFTS, key="analytics_shift")
        product_id = None
        with t4:
            if department == "Production":
                products = db.get_products()
                options = ["All"] + [f"{p.sku_code} — {p.name}" for p in products]
                choice = st.selectbox("Product / SKU", options, key="analytics_product")
                if choice != "All":
                    sku = choice.split(" — ")[0]
                    match = next((p for p in products if p.sku_code == sku), None)
                    product_id = match.id if match else None

    if department == "Production":
        df = db.get_production_df(start, end, shift, product_id)
    elif department == "QC":
        df = db.get_qc_df(start, end, shift)
    elif department == "Maintenance":
        df = db.get_maintenance_df(start, end, shift)
    else:
        df = db.get_inventory_df(start, end, shift)

    st.markdown("####")
    _analytics_kpi_cards(department, df)

    st.markdown("####")
    with ui_theme.card(f"{department} Trend", key="analytics_trend_card"):
        if df.empty:
            ui_theme.render_cosmetic_empty_state("beaker", "No Records Found",
                                                  "Try expanding your date range or shift filter.")
        else:
            _analytics_trend_chart(department, df)

    st.markdown("####")
    with ui_theme.card(f"{department} Records"):
        if df.empty:
            ui_theme.render_cosmetic_empty_state("beaker", "No Records Found",
                                                  "Try expanding your date range or shift filter.")
        else:
            st.dataframe(df, use_container_width=True, hide_index=True)
            st.caption(f"{len(df)} record(s) for the selected filters.")

    st.markdown("####")
    with ui_theme.card("Export"):
        c1, c2 = st.columns(2)
        with c1:
            st.download_button("⬇️ Download CSV", data=reports.dataframe_to_csv_bytes(df),
                                file_name=f"cosmotrack_{department.lower()}_{start}_{end}.csv", mime="text/csv",
                                type="primary", use_container_width=True)
        with c2:
            all_sheets = {
                "Production": db.get_production_df(start, end, shift),
                "QC": db.get_qc_df(start, end, shift),
                "Maintenance": db.get_maintenance_df(start, end, shift),
                "Inventory": db.get_inventory_df(start, end, shift),
            }
            st.download_button("⬇️ Download Multi-Sheet Excel (all departments)",
                                data=reports.dataframes_to_excel_bytes(all_sheets),
                                file_name=f"cosmotrack_export_{start}_{end}.xlsx",
                                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                type="primary", use_container_width=True)


# --------------------------------------------------------------------------
# PAGE: User Management  (admin)
# --------------------------------------------------------------------------

def page_user_management():
    auth.require_role(["admin"])
    ui_theme.render_page_header("User / Password Management", icon="👤",
                                 subtitle="Create accounts, reset passwords, and control access.")
    ui_theme.render_security_banner(
        "Every seeded account starts with the password ChangeMe@123 — change each one below before production use."
    )

    users = db.get_users()
    with ui_theme.card("Active Users"):
        active_count = sum(1 for u in users if u.is_active)
        st.markdown(
            ui_theme.render_status_badge(f"{active_count} Active", "good")
            + " " + ui_theme.render_status_badge(f"{len(users) - active_count} Inactive", "neutral"),
            unsafe_allow_html=True,
        )
        f1, f2 = st.columns([1, 2])
        with f1:
            role_filter = st.selectbox("Role", ["All"] + list(auth.ROLE_LABELS.keys()), key="um_role_filter",
                                        format_func=lambda r: "All Roles" if r == "All" else auth.ROLE_LABELS[r])
        with f2:
            search = st.text_input("🔎 Search by username or name", key="um_search")

        rows = [{"ID": u.id, "Username": u.username,
                 "Role": ui_theme.role_label_with_dot(u.role, auth.ROLE_LABELS.get(u.role, u.role)),
                 "Full Name": u.full_name, "Shift": u.shift, "Department": u.department, "Active": u.is_active}
                for u in users if (role_filter == "All" or u.role == role_filter)]
        view_df = pd.DataFrame(rows)
        if search and not view_df.empty:
            mask = (view_df["Username"].str.contains(search, case=False, na=False)
                    | view_df["Full Name"].astype(str).str.contains(search, case=False, na=False))
            view_df = view_df[mask]

        if view_df.empty:
            ui_theme.render_empty_state("No matching users.")
        else:
            st.dataframe(view_df, use_container_width=True, hide_index=True)

    st.markdown("####")
    tab1, tab2, tab3 = st.tabs(["➕ Add User", "🔑 Reset Password", "🔁 Activate / Deactivate"])

    with tab1:
        with st.form("add_user_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            username = c1.text_input("Username *")
            full_name = c2.text_input("Full Name")
            role = st.selectbox("Role", list(auth.ROLE_LABELS.keys()), format_func=lambda r: auth.ROLE_LABELS[r])
            shift = st.selectbox("Shift", ["None"] + db.SHIFTS) if role in ("production", "qc", "maintenance") else "None"
            password = st.text_input("Temporary Password *", type="password")
            if st.form_submit_button("Create User", type="primary"):
                try:
                    if not password:
                        raise ValueError("A temporary password is required.")
                    db.create_user(username, auth.hash_password(password), full_name, role,
                                    None if shift == "None" else shift)
                    st.success(f"User '{username}' created.")
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))

    with tab2:
        with ui_theme.card():
            if users:
                target = st.selectbox("User", users, format_func=lambda u: u.username, key="reset_pw_user")
                new_pw = st.text_input("New Password", type="password", key="reset_pw_val")
                if st.button("Reset Password", type="primary"):
                    if not new_pw:
                        st.error("Enter a new password.")
                    else:
                        db.reset_user_password(target.id, auth.hash_password(new_pw))
                        st.success(f"Password reset for '{target.username}'.")

    with tab3:
        with ui_theme.card():
            if users:
                target = st.selectbox("User", users, format_func=lambda u: f"{u.username} ({'active' if u.is_active else 'inactive'})", key="toggle_user")
                new_state = st.toggle("Active", value=target.is_active, key="toggle_state")
                if st.button("Apply", type="primary"):
                    db.set_user_active(target.id, new_state)
                    st.success(f"'{target.username}' is now {'active' if new_state else 'inactive'}.")
                    st.rerun()


# --------------------------------------------------------------------------
# PAGE: Record Correction / Edit / Delete Console  (admin)
# --------------------------------------------------------------------------

_EDITABLE_FIELDS = {
    "Production": ["entry_date", "shift_name", "batch_no", "planned_qty", "actual_qty", "rejected_qty"],
    "QC": ["entry_date", "shift_name", "batch_no", "samples_tested", "passed_samples", "failed_samples", "defect_category"],
    "Maintenance": ["entry_date", "shift_name", "issue_category", "status", "downtime_minutes"],
    "Inventory": ["entry_date", "shift_name", "transaction_type", "quantity", "reference_batch_no", "remarks"],
}


def page_correction_console():
    auth.require_role(["admin"])
    user = auth.current_user()
    ui_theme.render_page_header(
        "Record Correction / Edit / Delete Console", icon="✏️",
        subtitle="Every edit or deletion requires a Correction Reason and is permanently logged with a before/after snapshot.",
        pills=["🔒 Admin-Only", "📝 Audit Logged"],
    )

    tab_correct, tab_audit = st.tabs(["🛠️ Correct a Record", "📜 Audit Log"])

    with tab_correct:
        with ui_theme.card("Find a Record"):
            c1, c2, c3 = st.columns([1, 1.6, 1.2])
            with c1:
                department = st.selectbox("Department", db.DEPARTMENTS, key="corr_dept")
            with c2:
                start, end = date_preset_picker("corr", default="Last 30 Days")
            with c3:
                search_term = st.text_input("🔎 Batch Number / Record ID", key="corr_search")

        if department == "Production":
            df = db.get_production_df(start, end)
        elif department == "QC":
            df = db.get_qc_df(start, end)
        elif department == "Maintenance":
            df = db.get_maintenance_df(start, end)
        else:
            df = db.get_inventory_df(start, end)

        if search_term and not df.empty:
            search_cols = [c for c in ("batch_no", "reference_batch_no", "id") if c in df.columns]
            mask = pd.Series(False, index=df.index)
            for c in search_cols:
                mask = mask | df[c].astype(str).str.contains(search_term, case=False, na=False)
            df = df[mask]

        if df.empty:
            ui_theme.render_empty_state("No records found for this department, date range, or search term — try expanding your filter.")
            return

        with ui_theme.card(f"{department} Records"):
            st.dataframe(df, use_container_width=True, hide_index=True)
            record_id = st.selectbox("Record ID to correct", df["id"].tolist())

        raw = db.get_record_dict(department, int(record_id))
        if not raw:
            st.error("Record not found (it may have just been deleted).")
            return

        st.markdown("####")
        with ui_theme.card("Edit Fields"):
            changes = {}
            fields = _EDITABLE_FIELDS[department]
            cols = st.columns(2)
            for i, field in enumerate(fields):
                col = cols[i % 2]
                current_val = raw.get(field)
                if field == "shift_name":
                    changes[field] = col.selectbox(field, db.SHIFTS, index=db.SHIFTS.index(current_val), key=f"edit_{field}")
                elif field == "status":
                    changes[field] = col.selectbox(field, ["Open", "Resolved"], index=["Open", "Resolved"].index(current_val), key=f"edit_{field}")
                elif field == "transaction_type":
                    changes[field] = col.selectbox(field, ["IN", "OUT"], index=["IN", "OUT"].index(current_val), key=f"edit_{field}")
                elif field == "defect_category":
                    idx = db.DEFECT_CATEGORIES.index(current_val) if current_val in db.DEFECT_CATEGORIES else 0
                    changes[field] = col.selectbox(field, db.DEFECT_CATEGORIES, index=idx, key=f"edit_{field}")
                elif field == "issue_category":
                    idx = db.MAINTENANCE_ISSUE_CATEGORIES.index(current_val) if current_val in db.MAINTENANCE_ISSUE_CATEGORIES else 0
                    changes[field] = col.selectbox(field, db.MAINTENANCE_ISSUE_CATEGORIES, index=idx, key=f"edit_{field}")
                elif field == "entry_date":
                    changes[field] = col.date_input(field, value=pd.to_datetime(current_val).date(), key=f"edit_{field}")
                elif isinstance(current_val, (int, float)):
                    changes[field] = col.number_input(field, value=float(current_val) if current_val is not None else 0.0, key=f"edit_{field}")
                else:
                    changes[field] = col.text_input(field, value=str(current_val or ""), key=f"edit_{field}")

            reason = st.text_area("Correction Reason * (mandatory)",
                                   help="Required for every edit or deletion — saved permanently to the audit log.")

            c1, c2 = st.columns(2)
            if c1.button("💾 Save Correction", type="primary", use_container_width=True):
                try:
                    db.admin_update_record(department, int(record_id), changes, user["username"], reason)
                    st.success("Record updated and logged to the audit trail.")
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))
            if c2.button("🗑️ Delete Record", use_container_width=True):
                try:
                    db.admin_delete_record(department, int(record_id), user["username"], reason)
                    st.success("Record deleted and logged to the audit trail.")
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))

    with tab_audit:
        audit_df = db.get_audit_log_df()
        if audit_df.empty:
            ui_theme.render_empty_state("No corrections have been made yet.")
        else:
            for i, (_, row) in enumerate(audit_df.iterrows()):
                try:
                    before = json.loads(row["before"]) if row["before"] else {}
                    after = json.loads(row["after"]) if pd.notna(row["after"]) and row["after"] else None
                except (TypeError, json.JSONDecodeError):
                    before, after = {}, None
                ui_theme.render_audit_card(
                    row["table"], row["record_id"], row["action"], row["by"], row["at"],
                    before, after, row["reason"], delay_ms=min(i, 8) * 60,
                )


# --------------------------------------------------------------------------
# PAGE: Database Backups  (admin)
# --------------------------------------------------------------------------

def page_backups():
    auth.require_role(["admin"])
    ui_theme.render_page_header("Database Backups", icon="💾", subtitle="Download a point-in-time copy of the live database.")

    if reports.is_sqlite():
        data = reports.get_sqlite_backup_bytes()
        size_kb = (len(data) / 1024) if data else 0.0
        last_download = st.session_state.get("last_backup_download", "Never")  # session-only UI convenience, not a DB fact

        icon_col, kpi_col = st.columns([1, 5])
        with icon_col:
            st.markdown(ui_theme.render_vault_icon(56), unsafe_allow_html=True)
        with kpi_col:
            ui_theme.render_kpi_row([
                {"label": "Database Size", "value": f"{size_kb:,.1f} KB" if data else "—", "status": "good" if data else "bad"},
                {"label": "Backup Status", "value": "Ready" if data else "Not Found", "status": "good" if data else "bad"},
                {"label": "Last Download (this session)", "value": last_download},
            ])

        st.markdown("####")
        with ui_theme.card("Download SQLite Backup"):
            if data:
                clicked = st.download_button(
                    "⬇️ Download SQLite Backup (.db)", data=data,
                    file_name=f"cosmotrack_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db",
                    mime="application/octet-stream", type="primary", use_container_width=True,
                )
                if clicked:
                    st.session_state["last_backup_download"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                st.caption("Store this file somewhere outside the plant PC — a USB drive, network share, or cloud folder.")
            else:
                ui_theme.render_empty_state("Database file not found on disk yet.", icon="🗄️")
    else:
        with ui_theme.card("Managed Backups (PostgreSQL)"):
            st.markdown(
                "This instance is running on **PostgreSQL**. Use `pg_dump` against your `DATABASE_URL` to take a "
                "backup (see README.md → *'Migrating to Supabase PostgreSQL'*), or use your hosting provider's "
                "managed backups."
            )


# --------------------------------------------------------------------------
# Navigation wiring
# --------------------------------------------------------------------------

PAGE_META = {
    "production_entry": ("Production Entry", "🏭", page_production_entry),
    "qc_entry": ("QC Inspection Entry", "🔬", page_qc_entry),
    "maintenance_entry": ("Breakdown & Downtime", "🛠️", page_maintenance_entry),
    "inventory_ledger": ("Material Ledger", "📦", page_inventory_ledger),
    "master_data": ("Master Data", "🗂️", page_master_data),
    "executive_dashboard": ("Executive Dashboard", "📊", page_executive_dashboard),
    "tv_mode": ("Shop-Floor TV Mode", "📺", page_tv_mode),
    "shift_summary": ("Shift Handover Summary", "🔁", page_shift_summary),
    "analytics": ("Department Analytics", "📈", page_analytics),
    "user_management": ("User Management", "👤", page_user_management),
    "correction_console": ("Correction Console", "✏️", page_correction_console),
    "backups": ("Backups", "💾", page_backups),
}


def build_navigation(role: str) -> st.navigation:
    keys = auth.pages_for_role(role)
    pages = [st.Page(PAGE_META[k][2], title=PAGE_META[k][0], icon=PAGE_META[k][1]) for k in keys]
    return st.navigation(pages, position="sidebar")


def render_sidebar_identity():
    user = auth.current_user()
    with st.sidebar:
        st.markdown("<div style='font-weight:800; font-size:1.05rem; margin-bottom:0.3rem;'>🧴 CosmoTrack</div>",
                     unsafe_allow_html=True)
        st.markdown(f"**{user['full_name']}**")
        role_text = auth.ROLE_LABELS.get(user["role"], user["role"]) + (f" · Shift {user['shift']}" if user.get("shift") else "")
        st.markdown(ui_theme.render_status_badge(role_text, "neutral"), unsafe_allow_html=True)
        st.markdown("####")
        if st.button("Log Out", use_container_width=True):
            auth.logout()
            st.rerun()
        st.divider()


def main():
    if not auth.is_logged_in():
        auth.render_login_screen()
        return

    user = auth.current_user()
    render_sidebar_identity()
    nav = build_navigation(user["role"])
    nav.run()


if __name__ == "__main__":
    main()
