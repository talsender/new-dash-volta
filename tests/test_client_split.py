# tests/test_client_split.py
"""One workbook for Volta, one for us.

Volta is billed the agents' bonuses the way it always was — on occupancy —
and must never learn that the agents themselves are now paid on calls per
hour. The agents are paid on calls. The difference stays with us.

The workbook used to be attached to the client email whole, so once the agents
moved to calls, every calls figure and the target itself went out to Volta.
The first test below scans every cell the client receives.
"""
import os
import re
import tempfile

import openpyxl
import pytest
from openpyxl.utils import column_index_from_string

from modules.calculator import (calculate_agent_bonus, calculate_client_bonus,
                                calculate_occupancy_bonus)
from modules.excel_exporter import export_monthly_bonus, export_agent_bonus

ELINOR, DAVID, MAYAN = 98752, 96186, 98730

# anything that would tell Volta the agents' target changed, or what we keep
_SECRET = ["שיחות לשעה", "שיחות ליום", "שיחות/שעה", "בונוס שיחות",
           "בונוס שעתי", "שעות ברוטו", "הפרש", "6.5 לשעה"]


def _settings():
    return {"bonus_thresholds": {
        "standard_day_hours": 9,
        "calls_per_hour_tier_a": 6.5, "calls_per_hour_tier_a_bonus": 300,
        "calls_per_hour_tier_b": 6.0, "calls_per_hour_tier_b_bonus": 200,
        "calls_per_hour_tier_c": 5.5, "calls_per_hour_tier_c_bonus": 100,
        "occupancy_tier_a_pct": 35, "occupancy_tier_a_bonus": 300,
        "occupancy_tier_b_pct": 30, "occupancy_tier_b_bonus": 200,
        "phoenix_employee_rate": 50,
    }}


# ── the two rules ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("occ,expected", [(0.55, 300), (0.35, 300), (0.349, 200),
                                          (0.30, 200), (0.299, 0)])
def test_volta_pays_on_the_occupancy_tiers_it_always_had(occ, expected):
    assert calculate_occupancy_bonus(occ, _settings()) == expected


def _kpi_in(calls_per_hour, occupancy):
    return {"meetings": 80, "individual_rate": 1.1, "occupancy_pct": occupancy,
            "idle_pct": 0.015, "feedback_score": 8.52, "phoenix": 3,
            "calls_per_hour": calls_per_hour}


def test_same_agent_two_amounts():
    """מעיין: highest occupancy, weak dialling. Volta pays her the top tier;
    she earns no calls bonus. Every other component is the same on both sides."""
    kpi = _kpi_in(calls_per_hour=5.1, occupancy=0.55)
    client = calculate_client_bonus(kpi, True, _settings())
    agent = calculate_agent_bonus(kpi, True, _settings())

    assert client["occupancy_bonus"] == 300
    assert agent["calls_bonus"] == 0
    for shared in ("meetings_bonus", "center_bonus", "idle_bonus",
                   "feedback_bonus", "phoenix_bonus"):
        assert client[shared] == agent[shared], shared
    assert client["total"] - agent["total"] == 300


def test_client_bonus_never_mentions_calls():
    client = calculate_client_bonus(_kpi_in(6.6, 0.48), True, _settings())
    assert "calls_bonus" not in client


def test_client_bonus_is_prorated_by_time_in_role_as_before():
    client = calculate_client_bonus(_kpi_in(6.6, 0.48), True, _settings(), role_factor=0.5)
    assert client["occupancy_bonus"] == 150


# ── workbook fixtures ──────────────────────────────────────────────────────

def _kpi(emp, name, occ, cph, gross):
    return {"name": name, "employee_id": emp, "hours": gross - 20, "gross_hours": gross,
            "meetings": 80, "meetings_per_hour": 80 / (gross - 20), "occupancy_pct": occ,
            "idle_calls": 10, "idle_pct": 0.015, "answered_calls": 600,
            "total_calls": round(cph * gross), "calls_per_hour": cph,
            "calls_per_day": cph * 9, "feedback_score": 8.5, "phoenix": 2,
            "role_days": 30, "role_factor": 1.0}


def _team():
    kpi = [_kpi(DAVID, "דיוד זיו", 0.48, 6.7, 180.0),
           _kpi(ELINOR, "אלינור אדזיאשוילי", 0.52, 6.1, 175.0),
           _kpi(MAYAN, "מעיין מנשירוב", 0.55, 5.1, 178.0)]
    agent, client = [], []
    for k in kpi:
        ki = {"meetings": k["meetings"], "individual_rate": k["meetings_per_hour"],
              "occupancy_pct": k["occupancy_pct"], "idle_pct": k["idle_pct"],
              "calls_per_hour": k["calls_per_hour"], "feedback_score": k["feedback_score"],
              "phoenix": k["phoenix"]}
        a = calculate_agent_bonus(ki, True, _settings())
        hourly = 525 if k["employee_id"] == ELINOR else 0
        a["hourly_bonus"] = hourly
        a["total"] += hourly
        agent.append({"name": k["name"], "employee_id": k["employee_id"],
                      "role_days": 30, **a})
        c = calculate_client_bonus(ki, True, _settings())
        client.append({"name": k["name"], "employee_id": k["employee_id"],
                       "role_days": 30, **c})
    return kpi, agent, client


def _book(audience):
    kpi, agent, client = _team()
    with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
        path = f.name
    billing = {"hours_by_agent": {}, "total_hours": 0, "phoenix_count": 0, "phoenix_billing": 0}
    data = client if audience == "client" else agent
    export_monthly_bonus(data, billing, "נובמבר 2026", path, kpi_data=kpi,
                         manager_bonus=2000, manager_name="טל סנדר", center_meets=True,
                         audience=audience, client_bonus_data=client)
    wb = openpyxl.load_workbook(path)
    os.unlink(path)
    return wb, agent, client


def _every_cell(wb):
    for ws in wb.worksheets:
        yield ws.title, ws.title
        for row in ws.iter_rows(values_only=True):
            for v in row:
                if v is not None:
                    yield ws.title, str(v)


# ── what Volta receives ────────────────────────────────────────────────────

def test_the_client_workbook_carries_nothing_about_calls_or_our_margin():
    """The test that would have caught the leak: every cell of every sheet."""
    wb, _, _ = _book("client")
    leaks = [(sheet, text) for sheet, text in _every_cell(wb)
             for word in _SECRET if word in text]
    assert leaks == [], f"Volta would see: {leaks[:5]}"


def test_the_client_payment_sheet_bills_occupancy_amounts():
    wb, _, client = _book("client")
    ws = wb['לתשלום']
    billed = {ws.cell(r, 2).value: ws.cell(r, 4).value for r in range(5, ws.max_row + 1)
              if isinstance(ws.cell(r, 2).value, int) and ws.cell(r, 2).value != 92369}
    assert billed == {c["employee_id"]: c["total"] for c in client}


def test_the_client_never_sees_elinors_hourly_line():
    wb, _, _ = _book("client")
    ws = wb['לתשלום']
    elinor_rows = [r for r in range(5, ws.max_row + 1) if ws.cell(r, 2).value == ELINOR]
    assert len(elinor_rows) == 1


def test_the_client_detail_sheet_totals_the_occupancy_bonus():
    wb, _, _ = _book("client")
    ws = wb['פירוט בונוסים']
    hdr = {ws.cell(4, c).value: c for c in range(1, ws.max_column + 1)}
    assert "בונוס תעסוקה" in hdr
    from openpyxl.utils import get_column_letter
    total = str(ws.cell(5, hdr['סה"כ']).value)
    assert f"{get_column_letter(hdr['בונוס תעסוקה'])}5" in total


def test_the_client_personal_sheets_pay_on_occupancy():
    wb, _, _ = _book("client")
    ws = wb['מעיין מנשירוב']
    label = {str(ws.cell(r, 1).value): r for r in range(1, ws.max_row + 1)}
    occ_bonus = str(ws.cell(label["אחוז תעסוקה"], 4).value)
    assert occ_bonus.startswith("=ROUND("), "occupancy must pay in Volta's copy"
    assert not any("שיחות לשעה" in l for l in label)


# ── what stays with us ─────────────────────────────────────────────────────

def test_the_internal_workbook_pays_on_calls():
    wb, agent, _ = _book("internal")
    ws = wb['פירוט בונוסים']
    hdr = {ws.cell(4, c).value for c in range(1, ws.max_column + 1)}
    assert "בונוס שיחות" in hdr and "בונוס תעסוקה" not in hdr


def test_the_internal_workbook_compares_both_sides():
    wb, agent, client = _book("internal")
    assert "השוואה" in wb.sheetnames
    ws = wb["השוואה"]
    hdr = {ws.cell(4, c).value: c for c in range(1, ws.max_column + 1)}
    rows = {ws.cell(r, 1).value: r for r in range(5, ws.max_row + 1)}
    r = rows["מעיין מנשירוב"]
    c = next(x for x in client if x["employee_id"] == MAYAN)
    a = next(x for x in agent if x["employee_id"] == MAYAN)
    assert ws.cell(r, hdr["וולטה משלמת"]).value == c["total"]
    assert ws.cell(r, hdr["הנציג מקבל"]).value == a["total"]
    assert ws.cell(r, hdr["הפרש"]).value == c["total"] - a["total"]


# ── the formulas are right in both copies, by construction ─────────────────

@pytest.mark.parametrize("audience", ["client", "internal"])
def test_every_detail_total_adds_exactly_the_bonus_columns(audience):
    wb, _, _ = _book(audience)
    ws = wb['פירוט בונוסים']
    hdr = {c: str(ws.cell(4, c).value) for c in range(1, ws.max_column + 1)}
    total_col = next(c for c, h in hdr.items() if h == 'סה"כ')
    formula = str(ws.cell(5, total_col).value)
    added = {hdr[column_index_from_string(x)] for x in re.findall(r'([A-Z]+)5', formula)}
    bonus_like = {h for h in hdr.values()
                  if h.startswith("בונוס") or h.startswith("עמלת") or h.startswith("עסקת פניקס")}
    assert added == bonus_like, f"{audience}: adds {added}, should add {bonus_like}"


@pytest.mark.parametrize("audience", ["client", "internal"])
def test_every_detail_summary_cell_aggregates_its_own_column(audience):
    wb, _, _ = _book(audience)
    ws = wb['פירוט בונוסים']
    last = ws.max_row
    for c in range(2, ws.max_column + 1):
        m = re.match(r'=(SUM|AVERAGE)\(([A-Z]+)\d+:', str(ws.cell(last, c).value))
        if m:
            assert column_index_from_string(m.group(2)) == c, ws.cell(4, c).value


@pytest.mark.parametrize("audience", ["client", "internal"])
def test_payment_and_summary_sheets_agree(audience):
    wb, agent, client = _book(audience)
    data = client if audience == "client" else agent
    ws = wb['לתשלום']
    paid = sum(ws.cell(r, 4).value for r in range(5, ws.max_row + 1)
               if isinstance(ws.cell(r, 4).value, (int, float)))
    ws3 = wb['סיכום מוקד']
    grand = {str(ws3.cell(r, 1).value): ws3.cell(r, 2).value
             for r in range(1, ws3.max_row + 1)}['סה"כ לתשלום (₪)']
    assert paid == grand == sum(b["total"] for b in data) + 2000
