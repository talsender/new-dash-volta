# tests/test_margin.py
"""The השוואה sheet: what Volta pays, what the agents get, and what we keep.

Volta pays ₪100 a phoenix deal and the agents get ₪50. Volta is billed the
occupancy bonus and the agents are paid the calls bonus. אלינור's hourly
bonus is ours alone. Every other component passes straight through.

Each agent's profit must equal the sum of the component profits, and the
agents' side must reconcile with what the payment sheet pays them.
"""
import os
import tempfile

import openpyxl
import pytest

from modules.calculator import calculate_agent_bonus, calculate_client_bonus
from modules.excel_exporter import export_monthly_bonus

ELINOR, DAVID, MAYAN = 98752, 96186, 98730
DEALS = {DAVID: 3, ELINOR: 1, MAYAN: 0}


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


def _team():
    people = [(DAVID, "דיוד זיו", 0.48, 6.7), (ELINOR, "אלינור אדזיאשוילי", 0.52, 6.1),
              (MAYAN, "מעיין מנשירוב", 0.55, 5.1)]
    kpi, agent, client = [], [], []
    for emp, name, occ, cph in people:
        k = {"name": name, "employee_id": emp, "hours": 160.0, "gross_hours": 180.0,
             "meetings": 80, "meetings_per_hour": 0.5, "occupancy_pct": occ,
             "idle_calls": 10, "idle_pct": 0.015, "answered_calls": 600,
             "total_calls": round(cph * 180), "calls_per_hour": cph,
             "calls_per_day": cph * 9, "feedback_score": 8.5, "phoenix": DEALS[emp],
             "role_days": 30, "role_factor": 1.0}
        kpi.append(k)
        ki = {"meetings": 80, "individual_rate": 0.5, "occupancy_pct": occ,
              "idle_pct": 0.015, "calls_per_hour": cph, "feedback_score": 8.5,
              "phoenix": DEALS[emp]}
        a = calculate_agent_bonus(ki, True, _settings())
        a["hourly_bonus"] = 525 if emp == ELINOR else 0
        a["total"] += a["hourly_bonus"]
        agent.append({"name": name, "employee_id": emp, "role_days": 30, **a})
        c = calculate_client_bonus(ki, True, _settings())
        client.append({"name": name, "employee_id": emp, "role_days": 30, **c})
    return kpi, agent, client


@pytest.fixture(scope="module")
def sheet():
    kpi, agent, client = _team()
    with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
        path = f.name
    billing = {"hours_by_agent": {}, "total_hours": 0, "phoenix_count": 4,
               "phoenix_billing": 400}
    export_monthly_bonus(agent, billing, "נובמבר 2026", path, kpi_data=kpi,
                         manager_bonus=2000, center_meets=True,
                         audience="internal", client_bonus_data=client)
    wb = openpyxl.load_workbook(path)
    os.unlink(path)
    ws = wb["השוואה"]
    hdr = {ws.cell(4, c).value: c for c in range(1, ws.max_column + 1)}
    rows = {ws.cell(r, 1).value: r for r in range(5, ws.max_row + 1)}
    return ws, hdr, rows, agent, client


def _v(sheet_tuple, name, header):
    ws, hdr, rows, _, _ = sheet_tuple
    return ws.cell(rows[name], hdr[header]).value


# ── phoenix: ₪100 from Volta, ₪50 to the agent ─────────────────────────────

def test_phoenix_volta_pays_a_hundred_a_deal(sheet):
    assert _v(sheet, "דיוד זיו", "פניקס — וולטה") == 300


def test_phoenix_agent_gets_fifty_a_deal(sheet):
    assert _v(sheet, "דיוד זיו", "פניקס — נציג") == 150


def test_phoenix_profit_is_fifty_a_deal(sheet):
    assert _v(sheet, "דיוד זיו", "פניקס — רווח") == 150


# ── occupancy billed, calls paid ───────────────────────────────────────────

def test_occupancy_against_calls_for_the_widest_gap(sheet):
    """מעיין: top occupancy tier billed, no calls bonus paid."""
    assert _v(sheet, "מעיין מנשירוב", "תעסוקה — וולטה") == 300
    assert _v(sheet, "מעיין מנשירוב", "שיחות — נציג") == 0
    assert _v(sheet, "מעיין מנשירוב", "תעסוקה/שיחות — רווח") == 300


# ── the hourly bonus is a cost ─────────────────────────────────────────────

def test_the_hourly_bonus_is_ours_to_pay(sheet):
    assert _v(sheet, "אלינור אדזיאשוילי", "בונוס שעתי — עלות") == 525
    assert _v(sheet, "דיוד זיו", "בונוס שעתי — עלות") == 0


# ── it all adds up ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["דיוד זיו", "אלינור אדזיאשוילי", "מעיין מנשירוב"])
def test_each_agents_profit_is_the_sum_of_its_parts(sheet, name):
    total = _v(sheet, name, 'סה"כ רווח')
    parts = (_v(sheet, name, "פניקס — רווח") + _v(sheet, name, "תעסוקה/שיחות — רווח")
             - _v(sheet, name, "בונוס שעתי — עלות"))
    assert total == parts


def _summary(sheet_tuple):
    """The component summary block below the per-agent table."""
    ws = sheet_tuple[0]
    start = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "רכיב")
    out = {}
    for r in range(start + 1, ws.max_row + 1):
        label = ws.cell(r, 1).value
        if label:
            out[label] = tuple(ws.cell(r, c).value for c in (2, 3, 4))
    return out


def test_the_summary_lists_every_component(sheet):
    labels = set(_summary(sheet))
    assert {"פניקס", "תעסוקה / שיחות", "בונוס שעתי", "שאר הבונוסים", 'סה"כ'} <= labels


def test_the_summary_reconciles_with_the_payment_sheet(sheet):
    """What we pay out must equal the payment sheet: every agent, plus the manager."""
    _, _, _, agent, _ = sheet
    volta, we_pay, profit = _summary(sheet)['סה"כ']
    assert we_pay == sum(a["total"] for a in agent) + 2000
    assert volta - we_pay == profit


def test_the_manager_bonus_passes_straight_through(sheet):
    volta, we_pay, profit = _summary(sheet)["בונוס מנהל"]
    assert volta == we_pay == 2000 and profit == 0


def test_pass_through_components_make_no_profit(sheet):
    volta, agents, profit = _summary(sheet)["שאר הבונוסים"]
    assert volta == agents and profit == 0
