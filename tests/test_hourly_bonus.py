# tests/test_hourly_bonus.py
"""אלינור's hourly bonus: ₪3 per gross hour, approved by Josh, hers alone.

It is paid as its own line on the payment sheet and shown in her personal
report. Every total that means "what she is paid" must count it exactly once.
"""
import os
import tempfile

import openpyxl
import pytest

from modules.calculator import calculate_hourly_bonus
from modules.excel_exporter import export_monthly_bonus, export_agent_bonus

ELINOR = 98752
DAVID = 96186


# ── the rule ───────────────────────────────────────────────────────────────

def test_elinor_earns_three_shekels_per_gross_hour():
    assert calculate_hourly_bonus(ELINOR, 89.8) == 269      # 269.4, rounded


def test_nobody_else_earns_it():
    assert calculate_hourly_bonus(DAVID, 89.8) == 0


def test_no_hours_no_bonus():
    assert calculate_hourly_bonus(ELINOR, 0) == 0


# ── fixtures ───────────────────────────────────────────────────────────────

def _bonus(emp, name, regular, hourly):
    return {"name": name, "employee_id": emp, "meetings_bonus": 400, "center_bonus": 80,
            "calls_bonus": 0, "idle_bonus": 150, "feedback_bonus": 150,
            "phoenix_bonus": 100, "hourly_bonus": hourly,
            "total": regular + hourly, "role_days": 30}


def _kpi(emp, name, gross):
    return {"name": name, "employee_id": emp, "hours": gross - 9, "gross_hours": gross,
            "meetings": 80, "meetings_per_hour": 1.0, "occupancy_pct": 0.8,
            "idle_calls": 10, "idle_pct": 0.01, "answered_calls": 400,
            "total_calls": 478, "calls_per_hour": 5.3, "calls_per_day": 47.9,
            "feedback_score": 8.5, "phoenix": 2, "role_days": 30}


def _payment_sheet(bonus_data, kpi_data):
    with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
        path = f.name
    billing = {"hours_by_agent": {}, "total_hours": 0, "phoenix_count": 0,
               "phoenix_billing": 0}
    export_monthly_bonus(bonus_data, billing, "נובמבר 2026", path,
                         kpi_data=kpi_data, manager_bonus=2000, manager_name="טל סנדר")
    wb = openpyxl.load_workbook(path)
    os.unlink(path)
    return wb


def _rows(ws, first=5):
    return [[ws.cell(r, c).value for c in range(1, 5)] for r in range(first, ws.max_row + 1)]


# ── the payment sheet ──────────────────────────────────────────────────────

def test_payment_sheet_gives_elinor_a_second_row():
    wb = _payment_sheet([_bonus(ELINOR, "אלינור אדזיאשוילי", 950, 269)],
                        [_kpi(ELINOR, "אלינור אדזיאשוילי", 89.8)])
    rows = _rows(wb['לתשלום'])
    assert rows[0] == ["טל סנדר", ELINOR, "אלינור אדזיאשוילי", 950]
    assert rows[1][0] == "טל סנדר"
    assert rows[1][1] == ELINOR
    assert "בונוס שעתי" in rows[1][2]
    assert rows[1][3] == 269


def test_payment_sheet_counts_the_hourly_bonus_once():
    """Her main row carries the regular bonus, the extra row the hourly one —
    never both in the same row, or the column total pays her twice."""
    wb = _payment_sheet([_bonus(ELINOR, "אלינור אדזיאשוילי", 950, 269)],
                        [_kpi(ELINOR, "אלינור אדזיאשוילי", 89.8)])
    ws = wb['לתשלום']
    amounts = [r[3] for r in _rows(ws) if isinstance(r[3], (int, float))]
    assert sum(amounts) == 950 + 269 + 2000        # her two rows + the manager


def test_payment_sheet_has_no_extra_row_for_anyone_else():
    wb = _payment_sheet([_bonus(DAVID, "דיוד זיו", 1030, 0)],
                        [_kpi(DAVID, "דיוד זיו", 67.9)])
    names = [str(r[2]) for r in _rows(wb['לתשלום'])]
    assert not any("בונוס שעתי" in n for n in names)


# ── the bonus detail sheet ─────────────────────────────────────────────────

def test_detail_sheet_row_total_includes_the_hourly_bonus():
    wb = _payment_sheet([_bonus(ELINOR, "אלינור אדזיאשוילי", 950, 269)],
                        [_kpi(ELINOR, "אלינור אדזיאשוילי", 89.8)])
    ws = wb['פירוט בונוסים']
    hdr = {ws.cell(4, c).value: c for c in range(1, ws.max_column + 1)}
    assert "בונוס שעתי" in hdr
    assert ws.cell(5, hdr["בונוס שעתי"]).value == 269
    from openpyxl.utils import get_column_letter
    total = str(ws.cell(5, hdr['סה"כ']).value)
    assert f"{get_column_letter(hdr['בונוס שעתי'])}5" in total


# ── her personal report ────────────────────────────────────────────────────

def _personal(kpi, bonus):
    with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
        path = f.name
    export_agent_bonus(kpi, bonus, "נובמבר 2026", path, center_meets=True)
    ws = openpyxl.load_workbook(path)['בונוס אישי']
    os.unlink(path)
    return ws


def test_personal_report_shows_the_hourly_bonus_and_counts_it():
    ws = _personal(_kpi(ELINOR, "אלינור אדזיאשוילי", 89.8),
                   _bonus(ELINOR, "אלינור אדזיאשוילי", 950, 269))
    label = {str(ws.cell(r, 1).value): r for r in range(1, ws.max_row + 1)}
    row = next(r for l, r in label.items() if "בונוס שעתי" in l)
    assert ws.cell(row, 4).value == 269
    assert "89.8" in str(ws.cell(row, 2).value)

    total_row = label['סה"כ בונוס לתשלום']
    import re
    lo, hi = map(int, re.findall(r'D(\d+)', str(ws.cell(total_row, 4).value)))
    assert lo <= row <= hi, "the total must add the hourly row"


def test_personal_report_for_anyone_else_has_no_hourly_row():
    ws = _personal(_kpi(DAVID, "דיוד זיו", 67.9), _bonus(DAVID, "דיוד זיו", 1030, 0))
    labels = [str(ws.cell(r, 1).value) for r in range(1, ws.max_row + 1)]
    assert not any("בונוס שעתי" in l for l in labels)
