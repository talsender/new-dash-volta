# modules/excel_exporter.py
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from modules.config_manager import load_settings
from modules.calculator import calculate_answer_rate, hourly_bonus_rate
from modules.month_calc import days_in_month
from datetime import datetime

# ── Palette ───────────────────────────────────────────────────────────────────
_NAVY    = "0B1E35"
_NAVY_MD = "1A3A60"
_GOLD    = "F5A800"
_WHITE   = "FFFFFF"
_STRIPE  = "EDF4FD"
_META_BG = "F4F8FD"
_META_FG = "7090A8"
_GOOD_BG = "D4EDDA"
_GOOD_FG = "0E5C23"
_WARN_BG = "FFF3CD"
_WARN_FG = "7C5C00"
_BAD_BG  = "FAD7DA"
_BAD_FG  = "7C1422"
_BORDER_CLR = "C8D8E8"

# ── Shared style atoms ────────────────────────────────────────────────────────
_T     = Side(style="thin",   color=_BORDER_CLR)
_GT    = Side(style="thin",   color=_GOLD)
_GM    = Side(style="medium", color=_GOLD)

_B     = Border(left=_T, right=_T, top=_T,  bottom=_T)
_B_HDR = Border(left=_T, right=_T, top=_GT, bottom=_GM)
_B_SUM = Border(left=_T, right=_T, top=_GM, bottom=_T)

_CTR = Alignment(horizontal="center", vertical="center", readingOrder=2)
_RGT = Alignment(horizontal="right",  vertical="center", readingOrder=2)


# ── Low-level helpers ─────────────────────────────────────────────────────────

def _fill(color):
    return PatternFill("solid", fgColor=color)

def _font(color, bold=False, size=11):
    return Font(color=color, bold=bold, size=size, name="Calibri")

def _answer_rate(kpi: dict) -> float:
    """Answer rate of a KPI dict, recomputed from call counts when absent."""
    if "answer_rate" in kpi:
        return kpi["answer_rate"]
    return calculate_answer_rate(kpi.get("answered_calls", 0), kpi.get("total_calls", 0))


def _role_period_label(kpi: dict, month_days: int) -> str:
    """'12/09–30/09' when the agent entered or left mid-month, else the whole month."""
    start, end = kpi.get("role_start"), kpi.get("role_end")
    if not start and not end:
        return f"כל החודש ({month_days} ימים)"
    if start and end:
        return f"{start.strftime('%d/%m')}–{end.strftime('%d/%m')}"
    if start:
        return f"מ-{start.strftime('%d/%m')}"
    return f"עד {end.strftime('%d/%m')}"


def _status_color(value, good_thr, warn_thr, higher_is_better=True):
    if higher_is_better:
        if value >= good_thr: return _GOOD_BG, _GOOD_FG
        if value >= warn_thr: return _WARN_BG, _WARN_FG
    else:
        if value <= good_thr: return _GOOD_BG, _GOOD_FG
        if value <= warn_thr: return _WARN_BG, _WARN_FG
    return _BAD_BG, _BAD_FG

def _bonus_color(total):
    if total >= 1500: return _GOOD_BG, _GOOD_FG
    if total >= 800:  return _WARN_BG, _WARN_FG
    return _BAD_BG, _BAD_FG

def _cell(ws, row, col, value, bg=None, fg=None, fmt=None, bold=False, align=None):
    stripe = _STRIPE if row % 2 == 0 else _WHITE
    c = ws.cell(row, col, value)
    c.fill      = _fill(bg if bg is not None else stripe)
    c.font      = _font(fg or _NAVY, bold=bold)
    c.alignment = align or _CTR
    c.border    = _B
    if fmt:
        c.number_format = fmt
    return c

def _bonus_cell(ws, row, col, amount, row_bg):
    bg = _GOOD_BG if amount > 0 else row_bg
    fg = _GOOD_FG if amount > 0 else _META_FG
    _cell(ws, row, col, amount, bg=bg, fg=fg, fmt="#,##0 ₪")

def _summary_row(ws, row, ncols, cells):
    for ci in range(1, ncols + 1):
        c = ws.cell(row, ci)
        c.fill = _fill(_NAVY); c.font = _font(_GOLD, bold=True)
        c.border = _B_SUM;     c.alignment = _CTR
    for entry in cells:
        col, val = entry[0], entry[1]
        fmt = entry[2] if len(entry) > 2 else None
        c = ws.cell(row, col, val)
        c.fill = _fill(_NAVY); c.font = _font(_GOLD, bold=True)
        c.border = _B_SUM
        c.alignment = _RGT if col == 1 else _CTR
        if fmt: c.number_format = fmt
    ws.row_dimensions[row].height = 26


# ── History summary export ────────────────────────────────────────────────────

def export_history_summary(history: list, path: str) -> None:
    """Write center-level monthly summary to an RTL-styled Excel file."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "סיכום חודשי"
    ws.sheet_view.rightToLeft = True

    COLS = [
        ("חודש",          18, None),
        ("שעות",          10, "#,##0.0"),
        ("תיאומים",       12, "#,##0"),
        ("תיאומים/שעה",   14, "#,##0.00"),
        ("שיחות סרק",     12, "#,##0"),
        ('סה"כ שיחות',    13, "#,##0"),
        ("אחוז מענה",        11, "0.0%"),
        ("פניקס",         10, "#,##0"),
    ]

    # ── Title row ──────────────────────────────────────────────────────────
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(COLS))
    title_cell = ws.cell(1, 1, "סיכום חודשים — ביצועי מוקד")
    title_cell.font      = Font(name="Calibri", bold=True, size=14, color=_WHITE)
    title_cell.fill      = _fill(_NAVY)
    title_cell.alignment = Alignment(horizontal="center", vertical="center",
                                     readingOrder=2)
    title_cell.border    = _B_HDR
    ws.row_dimensions[1].height = 30

    # ── Meta: generated date ───────────────────────────────────────────────
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(COLS))
    meta = ws.cell(2, 1, f"הופק: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    meta.font      = Font(name="Calibri", size=9, color=_META_FG)
    meta.fill      = _fill(_META_BG)
    meta.alignment = Alignment(horizontal="center", vertical="center", readingOrder=2)
    ws.row_dimensions[2].height = 16

    # ── Header row ─────────────────────────────────────────────────────────
    HDR_ROW = 3
    for ci, (hdr, width, _) in enumerate(COLS, 1):
        c = ws.cell(HDR_ROW, ci, hdr)
        c.font      = Font(name="Calibri", bold=True, size=11, color=_WHITE)
        c.fill      = _fill(_NAVY_MD)
        c.alignment = _CTR
        c.border    = _B_HDR
        ws.column_dimensions[get_column_letter(ci)].width = width
    ws.row_dimensions[HDR_ROW].height = 22

    # ── Data rows ──────────────────────────────────────────────────────────
    for ri, h in enumerate(history):
        row = HDR_ROW + 1 + ri
        meets = h.get("center_met_target", True)
        stripe = _STRIPE if ri % 2 == 0 else _WHITE

        def _v(key, fallback=0):
            v = h.get(key, fallback)
            return v if isinstance(v, (int, float)) else fallback

        values = [
            h.get("label", h.get("month", "")),
            _v("total_hours"),
            _v("total_meetings"),
            _v("center_rate"),
            _v("total_idle_calls"),
            _v("total_calls", _v("total_answered_calls")),
            # months saved before the metric existed have no rate to show
            h["answer_rate"] if isinstance(h.get("answer_rate"), (int, float)) else "—",
            _v("total_phoenix"),
        ]

        for ci, ((_, _, fmt), val) in enumerate(zip(COLS, values), 1):
            bg = stripe
            fg = _NAVY
            if ci == 4:  # תיאומים/שעה — color by target
                bg, fg = (_GOOD_BG, _GOOD_FG) if meets else (_WARN_BG, _WARN_FG)
            c = ws.cell(row, ci, val)
            c.font      = Font(name="Calibri", size=11, color=fg,
                               bold=(ci == 1))
            c.fill      = _fill(bg)
            c.alignment = _CTR if ci > 1 else _RGT
            c.border    = _B
            if fmt and isinstance(val, (int, float)):
                c.number_format = fmt
        ws.row_dimensions[row].height = 20

    # ── Totals / averages row ──────────────────────────────────────────────
    if history:
        sum_row = HDR_ROW + 1 + len(history)
        _hist_total_calls = sum(
            h.get("total_calls", h.get("total_answered_calls", 0)) for h in history)
        _rated = [h for h in history
                  if isinstance(h.get("answer_rate"), (int, float))]
        _rated_calls = sum(h.get("total_calls", 0) for h in _rated)
        numeric_cols = {
            2: sum(h.get("total_hours", 0) for h in history),
            3: sum(h.get("total_meetings", 0) for h in history),
            4: (sum(h.get("center_rate", 0) for h in history) / len(history)),
            5: sum(h.get("total_idle_calls", 0) for h in history),
            6: _hist_total_calls,
            7: (calculate_answer_rate(
                    sum(h["answer_rate"] * h.get("total_calls", 0) for h in _rated),
                    _rated_calls)
                if _rated else "—"),
            8: sum(h.get("total_phoenix", 0) for h in history),
        }
        _summary_row(ws, sum_row, len(COLS), [
            (1, "סה\"כ / ממוצע"),
            *[(ci, val, COLS[ci - 1][2]) for ci, val in numeric_cols.items()],
        ])

    wb.save(path)

def _header_row(ws, cols):
    for ci, label in enumerate(cols, 1):
        c = ws.cell(4, ci, label)
        c.fill = _fill(_NAVY); c.font = _font(_GOLD, bold=True, size=11)
        c.alignment = _CTR; c.border = _B_HDR
    ws.row_dimensions[4].height = 26

def _brand_header(ws, title, ncols, meta=""):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    c = ws.cell(1, 1, "⚡  Volta Solar  |  קורדיס")
    c.fill = _fill(_NAVY); c.font = Font(name="Calibri", bold=True, size=13, color=_GOLD)
    c.alignment = _CTR; ws.row_dimensions[1].height = 36

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
    c = ws.cell(2, 1, title)
    c.fill = _fill(_NAVY_MD); c.font = Font(name="Calibri", bold=True, size=16, color=_WHITE)
    c.alignment = _CTR; ws.row_dimensions[2].height = 32

    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=ncols)
    c = ws.cell(3, 1, meta)
    c.fill = _fill(_META_BG); c.font = Font(name="Calibri", size=9, color=_META_FG)
    c.alignment = _CTR; ws.row_dimensions[3].height = 18

def _init_sheet(ws, title, ncols, meta="", tab_color=None):
    ws.sheet_view.rightToLeft   = True
    ws.sheet_view.showGridLines = False
    if tab_color:
        ws.sheet_properties.tabColor = tab_color
    _brand_header(ws, title, ncols, meta)
    return 5  # data starts at row 5

def _autofit(ws, overrides=None):
    overrides = overrides or {}
    for col_cells in ws.columns:
        letter = get_column_letter(col_cells[0].column)
        if letter in overrides:
            ws.column_dimensions[letter].width = overrides[letter]
        else:
            w = max(len(str(c.value or "")) for c in col_cells)
            ws.column_dimensions[letter].width = min(max(w + 4, 10), 40)

def _print_setup(ws):
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize   = 9
    ws.page_setup.fitToPage   = True
    ws.page_setup.fitToWidth  = 1
    ws.page_setup.fitToHeight = 0
    ws.print_options.horizontalCentered = True


# ── Weekly KPI ────────────────────────────────────────────────────────────────

def export_weekly_kpi(kpi_data: list, filepath: str) -> None:
    s   = load_settings()["bonus_thresholds"]
    now = datetime.now().strftime("%d/%m/%Y %H:%M")

    mph_good  = s["meetings_per_hour_tier_a"]
    mph_warn  = mph_good * 0.75
    occ_good  = s["occupancy_tier_a_pct"] / 100
    occ_warn  = s["occupancy_tier_b_pct"] / 100
    idle_good = s["idle_tier_a_pct"] / 100
    idle_warn = s["idle_tier_b_pct"] / 100
    cph_good  = s.get("calls_per_hour_tier_a", 6.5)
    cph_warn  = s.get("calls_per_hour_tier_c", 5.5)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "KPI שבועי"

    COLS  = ["נציג", "שעות נטו", "שעות ברוטו", "תיאומים", "תיאומים/שעה",
             "תעסוקה %", "סרק %", "פניקס", 'סה"כ שיחות', "אחוז מענה",
             "שיחות/שעה", "שיחות ליום"]
    ncols = len(COLS)
    ds    = _init_sheet(ws, "דוח KPI שבועי", ncols,
                        meta=f"הופק: {now}  |  נציגים: {len(kpi_data)}",
                        tab_color=_GOLD)
    _header_row(ws, COLS)
    ws.freeze_panes = "A5"

    for ri, a in enumerate(kpi_data, ds):
        stripe = _STRIPE if ri % 2 == 0 else _WHITE
        ws.row_dimensions[ri].height = 22
        _cell(ws, ri, 1, a["name"],             bg=stripe, align=_RGT, bold=True)
        _cell(ws, ri, 2, round(a["hours"], 1),  bg=stripe, fmt="0.0")
        _cell(ws, ri, 3, round(a.get("gross_hours", a["hours"]), 1), bg=stripe, fmt="0.0")
        _cell(ws, ri, 4, a["meetings"],          bg=stripe)

        mph = a["meetings_per_hour"]
        bg, fg = _status_color(mph, mph_good, mph_warn, True)
        _cell(ws, ri, 5, f"=D{ri}/B{ri}", bg=bg, fg=fg, bold=True, fmt="0.00")

        occ = a["occupancy_pct"]
        bg, fg = _status_color(occ, occ_good, occ_warn, True)
        _cell(ws, ri, 6, occ, bg=bg, fg=fg, fmt="0.0%")

        idl = a["idle_pct"]
        bg, fg = _status_color(idl, idle_good, idle_warn, False)
        _cell(ws, ri, 7, idl, bg=bg, fg=fg, fmt="0.00%")

        _cell(ws, ri, 8, a["phoenix"],                bg=stripe)
        _cell(ws, ri, 9, a.get("total_calls", a.get("answered_calls", 0)), bg=stripe)
        _cell(ws, ri, 10, _answer_rate(a), bg=stripe, fmt="0.0%")
        _cell(ws, ri, 11, a.get("calls_per_hour", 0.0), bg=stripe, fmt="0.00")
        bg, fg = _status_color(a.get("calls_per_hour", 0.0), cph_good, cph_warn, True)
        _cell(ws, ri, 12, a.get("calls_per_day", 0.0), bg=bg, fg=fg, fmt="0.0")

    n  = len(kpi_data)
    tm = sum(a["meetings"]               for a in kpi_data)
    th = sum(a["hours"]                  for a in kpi_data)
    ta = sum(a.get("total_calls", a.get("answered_calls", 0)) for a in kpi_data)
    tans = sum(a.get("answered_calls", 0) for a in kpi_data)
    tp = sum(a["phoenix"]                for a in kpi_data)
    cmph     = round(tm / th, 2) if th else 0
    avg_occ  = sum(a["occupancy_pct"] for a in kpi_data) / n if n else 0
    avg_idle = sum(a["idle_pct"]      for a in kpi_data) / n if n else 0

    sr = n + ds
    _summary_row(ws, sr, ncols, [
        (1, "סיכום מוקד"),
        (2, f"=SUM(B{ds}:B{sr-1})", "0.0"),
        (3, f"=SUM(C{ds}:C{sr-1})", "0.0"),
        (4, f"=SUM(D{ds}:D{sr-1})"),
        (5, f"=D{sr}/B{sr}", "0.00"),
        (8, f"=SUM(H{ds}:H{sr-1})"),
        (9, f"=SUM(I{ds}:I{sr-1})"),
        (10, calculate_answer_rate(tans, ta), "0.0%"),
        (11, f"=AVERAGE(K{ds}:K{sr-1})", "0.00"),
        (12, f"=AVERAGE(L{ds}:L{sr-1})", "0.0"),
    ])
    for col, col_letter, avg_val, fmt, bg, fg in [
        (6, "F", avg_occ,  "0.0%",  *_status_color(avg_occ,  occ_good,  occ_warn,  True)),
        (7, "G", avg_idle, "0.00%", *_status_color(avg_idle, idle_good, idle_warn, False)),
    ]:
        c = ws.cell(sr, col, f"=AVERAGE({col_letter}{ds}:{col_letter}{sr-1})")
        c.fill = _fill(bg); c.font = _font(fg, bold=True)
        c.border = _B_SUM; c.alignment = _CTR; c.number_format = fmt

    _autofit(ws, {"A": 22, "B": 12, "C": 13, "D": 14, "E": 16,
                  "F": 14, "G": 14, "H": 12, "I": 16, "J": 12, "K": 12,
                  "L": 13})
    _print_setup(ws)
    wb.save(filepath)


# ── Monthly Bonus — center-wide workbook ──────────────────────────────────────

def export_monthly_bonus(bonus_data: list, billing: dict,
                         month_label: str, filepath: str,
                         kpi_data: list = None,
                         manager_bonus: float = 0,
                         manager_name: str = "טל סנדר",
                         center_meets: bool = False,
                         audience: str = "internal",
                         client_bonus_data: list = None) -> None:
    """The monthly bonus workbook, in one of two copies.

    audience="client" is what Volta is billed against: bonus_data holds the
    occupancy-based amounts, and nothing in the file measures calls or shows
    what we keep. "internal" is what the agents are actually paid, on calls,
    plus a השוואה sheet setting it against client_bonus_data.
    """
    internal       = audience != "client"
    s              = load_settings()["bonus_thresholds"]
    occ_good       = s["occupancy_tier_a_pct"] / 100
    occ_warn       = s["occupancy_tier_b_pct"] / 100
    idle_good      = s["idle_tier_a_pct"] / 100
    idle_warn      = s["idle_tier_b_pct"] / 100
    mph_good       = s["meetings_per_hour_tier_a"]
    month_days     = days_in_month(month_label)
    cph_good       = s.get("calls_per_hour_tier_a", 6.5)
    cph_warn       = s.get("calls_per_hour_tier_c", 5.5)
    mph_warn       = mph_good * 0.75
    rate_a         = s["meetings_per_hour_tier_a_rate"]   # 5 ₪
    rate_b         = s["meetings_per_hour_tier_b_rate"]   # 4 ₪
    center_rate    = s.get("center_target_bonus_per_meeting", 1)  # +1 ₪ if center meets
    ph_emp_rate    = s["phoenix_employee_rate"]    # 50 ₪ — agent payment (לתשלום)
    ph_client_rate = s["phoenix_client_rate"]      # 100 ₪ — billing detail (פירוט)

    now          = datetime.now().strftime("%d/%m/%Y %H:%M")
    kpi_map      = {k["name"]: k for k in (kpi_data or [])}
    agents_total = sum(b["total"] for b in bonus_data)
    grand_total  = agents_total + manager_bonus

    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    # ── 1. לתשלום — format matches טמפלט בונוס: מנהל|מספר עובד|שם מלא|בונוס ──
    ws = wb.create_sheet("לתשלום")
    n  = 4
    ds = _init_sheet(ws, f"בונוסים לתשלום  |  {month_label}", n,
                     meta=f"הופק: {now}  |  נציגים: {len(bonus_data)}  |  סה\"כ ₪{grand_total:,.0f}",
                     tab_color=_NAVY)
    _header_row(ws, ["מנהל", "מספר עובד", "שם מלא", "בונוס"])
    ws.freeze_panes = "A5"

    ri = ds
    for b in bonus_data:
        # an approved hourly bonus is paid as its own line; the main row keeps the
        # rest, so the column total counts it exactly once
        hourly = b.get("hourly_bonus", 0)
        lines = [(b["name"], b["total"] - hourly)]
        if hourly:
            lines.append((f'{b["name"]} — בונוס שעתי', hourly))
        for name, amount in lines:
            stripe = _STRIPE if ri % 2 == 0 else _WHITE
            ws.row_dimensions[ri].height = 22
            _cell(ws, ri, 1, manager_name,     bg=stripe, align=_CTR)
            _cell(ws, ri, 2, b["employee_id"], bg=stripe, align=_CTR)
            _cell(ws, ri, 3, name,             bg=stripe, align=_RGT, bold=True)
            bg, fg = _bonus_color(amount)
            _cell(ws, ri, 4, amount, bg=bg, fg=fg, bold=True, fmt="#,##0 ₪")
            ri += 1

    mgr_ri = ri
    ws.row_dimensions[mgr_ri].height = 22
    _cell(ws, mgr_ri, 1, "תמי פריד",  bg="E8F0FE", align=_CTR)
    _cell(ws, mgr_ri, 2, 92369,        bg="E8F0FE", align=_CTR)
    _cell(ws, mgr_ri, 3, manager_name, bg="E8F0FE", align=_RGT, bold=True)
    mbg, mfg = _bonus_color(manager_bonus)
    _cell(ws, mgr_ri, 4, manager_bonus, bg=mbg, fg=mfg, bold=True, fmt="#,##0 ₪")

    _summary_row(ws, mgr_ri + 1, n, [
        (1, 'סה"כ לתשלום'),
        (4, f"=SUM(D{ds}:D{mgr_ri})", "#,##0 ₪"),
    ])
    _autofit(ws, {"A": 18, "B": 14, "C": 22, "D": 18})
    _print_setup(ws)

    # ── 2. פירוט בונוסים ─────────────────────────────────────────────────────
    # Built from a column list: Volta's copy and ours carry different columns, and
    # every formula is written from where its columns actually landed, so neither
    # copy depends on letters typed by hand.
    #   key            header                                fmt        bonus?
    spec = [
        ("name",        "שם נציג",                           None,      False),
        ("net",         "שעות נטו" if internal else "שעות",  "0.0",     False),
        ("gross",       "שעות ברוטו",                        "0.0",     False),
        ("role_days",   "ימים בתפקיד",                       None,      False),
        ("meetings",    "תיאומים",                           None,      False),
        ("mph",         "תיאומים/שעה",                       "0.00",    False),
        ("mtg_comm",    "עמלת תיאומים",                      "#,##0 ₪", True),
        ("occ",         "תעסוקה %",                          "0.0%",    False),
        ("occ_bonus",   "בונוס תעסוקה",                      "#,##0 ₪", True),
        ("calls_day",   "שיחות ליום",                        "0.0",     False),
        ("calls_bonus", "בונוס שיחות",                       "#,##0 ₪", True),
        ("idle_calls",  "שיחות סרק",                         None,      False),
        ("total_calls", 'סה"כ שיחות',                        "#,##0",   False),
        ("answer",      "אחוז מענה",                         "0.0%",    False),
        ("idle_pct",    "% סרק",                             "0.00%",   False),
        ("idle_bonus",  "בונוס סרק",                         "#,##0 ₪", True),
        ("fb",          "ציון משוב",                         "0.0",     False),
        ("fb_bonus",    "בונוס משוב",                        "#,##0 ₪", True),
        ("phoenix",     f"עסקת פניקס ({ph_client_rate}₪)",   "#,##0 ₪", True),
        ("ctr",         "בונוס ליעד צוותי",                  "#,##0 ₪", True),
        ("hourly",      "בונוס שעתי",                        "#,##0 ₪", True),
        ("total",       'סה"כ',                              "#,##0 ₪", False),
    ]
    ours_only   = {"gross", "calls_day", "calls_bonus", "hourly"}
    voltas_only = {"occ_bonus"}
    spec = [c for c in spec
            if (internal or c[0] not in ours_only) and (not internal or c[0] not in voltas_only)]
    col = {key: i for i, (key, *_) in enumerate(spec, 1)}
    L   = {key: get_column_letter(i) for key, i in col.items()}
    fmt = {key: f for key, _, f, _ in spec}
    bonus_keys = [key for key, _, _, is_bonus in spec if is_bonus]

    ws2 = wb.create_sheet("פירוט בונוסים")
    n2  = len(spec)
    cm  = "✅ מוקד עמד ביעד" if center_meets else "❌ מוקד לא עמד ביעד"
    ds2 = _init_sheet(ws2, f"פירוט בונוסים  |  {month_label}", n2,
                      meta=f"הופק: {now}  |  {cm}  |  נציגים: {len(bonus_data)}",
                      tab_color="1B5FAA")
    _header_row(ws2, [h for _, h, _, _ in spec])
    ws2.freeze_panes = "A5"

    _sum_calls, _sum_answered, _fb_scores = 0, 0, []

    for ri, b in enumerate(bonus_data, ds2):
        stripe = _STRIPE if ri % 2 == 0 else _WHITE
        ws2.row_dimensions[ri].height = 22
        k   = kpi_map.get(b["name"], {})
        mph = k.get("meetings_per_hour", 0)
        occ = k.get("occupancy_pct", 0)
        idl = k.get("idle_pct", 0)
        mtg = k.get("meetings", 0)
        fs  = k.get("feedback_score")
        tc  = k.get("total_calls", k.get("answered_calls", 0))

        mtg_base  = mtg * (rate_a if mph >= mph_good else rate_b)
        ctr_bonus = mtg * center_rate if center_meets else 0
        amounts = {"mtg_comm": mtg_base, "occ_bonus": b.get("occupancy_bonus", 0),
                   "calls_bonus": b.get("calls_bonus", 0), "idle_bonus": b["idle_bonus"],
                   "fb_bonus": b["feedback_bonus"],
                   "phoenix": k.get("phoenix", 0) * ph_client_rate,
                   "ctr": ctr_bonus, "hourly": b.get("hourly_bonus", 0)}

        _sum_calls    += tc
        _sum_answered += k.get("answered_calls", 0)
        if fs is not None:
            _fb_scores.append(fs)

        values = {
            "name":        b["name"],
            "net":         round(k.get("hours", 0), 1),
            "gross":       round(k.get("gross_hours", k.get("hours", 0)), 1),
            "role_days":   b.get("role_days", k.get("role_days", month_days)),
            "meetings":    mtg,
            "mph":         f"={L['meetings']}{ri}/{L['net']}{ri}",
            "mtg_comm":    (f"=IF({L['mph']}{ri}>={mph_good},"
                            f"{L['meetings']}{ri}*{rate_a},{L['meetings']}{ri}*{rate_b})"),
            "occ":         occ,
            "calls_day":   k.get("calls_per_day", 0.0),
            "idle_calls":  k.get("idle_calls", 0),
            "total_calls": tc,
            "answer":      _answer_rate(k),
            "idle_pct":    idl,
            "fb":          fs if fs is not None else "—",
            "total":       "=" + "+".join(f"{L[key]}{ri}" for key in bonus_keys),
        }
        for key, c in col.items():
            if key in amounts and key != "mtg_comm":
                _bonus_cell(ws2, ri, c, amounts[key], stripe)
                continue
            bg, fg, bold, align = stripe, None, False, None
            if key == "name":
                bold, align = True, _RGT
            elif key == "mph":
                bg, fg = _status_color(mph, mph_good, mph_warn, True)
            elif key == "mtg_comm":
                bg, fg = (_GOOD_BG, _GOOD_FG) if mtg_base > 0 else (stripe, _META_FG)
            elif key == "occ":
                bg, fg = _status_color(occ, occ_good, occ_warn, True)
            elif key == "calls_day":
                bg, fg = _status_color(k.get("calls_per_hour", 0.0), cph_good, cph_warn, True)
            elif key == "idle_pct":
                bg, fg = _status_color(idl, idle_good, idle_warn, False)
            elif key == "fb":
                bg = _GOOD_BG if fs and fs >= 8.5 else _WARN_BG if fs and fs >= 8.0 else stripe
            elif key == "total":
                bg, fg = _bonus_color(sum(amounts[x] for x in bonus_keys))
                bold = True
            _cell(ws2, ri, c, values[key], bg=bg, fg=fg, bold=bold, align=align,
                  fmt=None if (key == "fb" and fs is None) else fmt[key])

    sr2 = len(bonus_data) + ds2
    first, last = ds2, sr2 - 1
    cells = [(col["name"], 'סה"כ')]
    for key in col:
        if key == "name":
            continue
        if key == "mph":
            cells.append((col[key], f"={L['meetings']}{sr2}/{L['net']}{sr2}", fmt[key]))
        elif key == "answer":
            cells.append((col[key], calculate_answer_rate(_sum_answered, _sum_calls), fmt[key]))
        elif key == "fb":
            avg = round(sum(_fb_scores) / len(_fb_scores), 1) if _fb_scores else None
            cells.append((col[key], avg, fmt[key]) if avg is not None else (col[key], "—"))
        elif key in ("occ", "calls_day", "idle_pct"):
            cells.append((col[key], f"=AVERAGE({L[key]}{first}:{L[key]}{last})", fmt[key]))
        elif fmt[key]:
            cells.append((col[key], f"=SUM({L[key]}{first}:{L[key]}{last})", fmt[key]))
        else:
            cells.append((col[key], f"=SUM({L[key]}{first}:{L[key]}{last})"))
    _summary_row(ws2, sr2, n2, cells)

    widths = {"name": 20, "net": 11, "gross": 12, "role_days": 12, "meetings": 12,
              "mph": 14, "mtg_comm": 16, "occ": 12, "occ_bonus": 14, "calls_day": 12,
              "calls_bonus": 14, "idle_calls": 14, "total_calls": 14, "answer": 12,
              "idle_pct": 10, "idle_bonus": 14, "fb": 12, "fb_bonus": 14,
              "phoenix": 18, "ctr": 18, "hourly": 13, "total": 14}
    _autofit(ws2, {L[key]: widths[key] for key in col})
    _print_setup(ws2)

    # ── 3. סיכום מוקד ────────────────────────────────────────────────────────
    ws3 = wb.create_sheet("סיכום מוקד")
    n3  = 4
    ds3 = _init_sheet(ws3, f"סיכום מוקד  |  {month_label}", n3,
                      meta=f"הופק: {now}", tab_color="217346")
    _header_row(ws3, ["מדד", "ערך", "יעד", "סטטוס"])

    summary_rows = []
    if kpi_data:
        tm       = sum(k["meetings"]      for k in kpi_data)
        th       = sum(k["hours"]         for k in kpi_data)
        tph      = sum(k["phoenix"]       for k in kpi_data)
        tc_total = sum(k.get("total_calls", k.get("answered_calls", 0)) for k in kpi_data)
        ans_total = calculate_answer_rate(
            sum(k.get("answered_calls", 0) for k in kpi_data), tc_total)
        ao  = sum(k["occupancy_pct"] for k in kpi_data) / len(kpi_data)
        ai  = sum(k["idle_pct"]      for k in kpi_data) / len(kpi_data)
        cmph = tm / th if th else 0
        summary_rows = [
            ("קצב מוקד (תיאומים/שעה)", round(cmph, 2),       f"≥{mph_good}",    cmph >= mph_good),
            ('סה"כ תיאומים',           tm,                    "—",               None),
            ('סה"כ שעות עבודה',        round(th, 1),          "—",               None),
            ("ממוצע תעסוקה",            f"{ao*100:.1f}%",     f"≥{occ_good*100:.0f}%", ao >= occ_good),
            ("ממוצע סרק",               f"{ai*100:.2f}%",     f"≤{idle_good*100:.0f}%", ai <= idle_good),
            ('סה"כ פניקס (עסקאות)',    tph,                   "—",               None),
            ('סה"כ שיחות',             tc_total,              "—",               None),
            ("אחוז מענה",               f"{ans_total*100:.1f}%", "—",              None),
        ]
    summary_rows += [
        ('סה"כ בונוסים נציגים (₪)',           agents_total,  "—", None),
        (f"בונוס מנהל — {manager_name} (₪)",  manager_bonus, "—", None),
        ('סה"כ לתשלום (₪)',                    grand_total,   "—", None),
    ]
    for ri, (label, val, target, met) in enumerate(summary_rows, ds3):
        stripe = _STRIPE if ri % 2 == 0 else _WHITE
        ws3.row_dimensions[ri].height = 22
        _cell(ws3, ri, 1, label,  bg=stripe, align=_RGT, bold=True)
        _cell(ws3, ri, 2, val,    bg=stripe)
        _cell(ws3, ri, 3, target, bg=stripe)
        if met is True:
            _cell(ws3, ri, 4, "✅ עמד ביעד", bg=_GOOD_BG, fg=_GOOD_FG, bold=True)
        elif met is False:
            _cell(ws3, ri, 4, "❌ לא עמד",   bg=_BAD_BG,  fg=_BAD_FG,  bold=True)
        else:
            _cell(ws3, ri, 4, "—", bg=stripe)
    _autofit(ws3, {"A": 34, "B": 18, "C": 14, "D": 18})
    _print_setup(ws3)

    # ── 4. Per-agent sheets ───────────────────────────────────────────────────
    if kpi_data:
        for k in kpi_data:
            b = next((x for x in bonus_data if x["name"] == k["name"]), None)
            if b is None:
                continue
            ws_a = wb.create_sheet(k["name"][:31])
            _populate_agent_sheet(ws_a, k, b, month_label, s, now, center_meets,
                                  audience=audience)

    # ── 5. השוואה — what Volta pays, what we pay, what we keep. Ours alone. ───
    # Volta pays ₪100 a phoenix deal and the agent gets ₪50; Volta is billed the
    # occupancy bonus and the agent is paid the calls bonus; the hourly bonus is
    # ours alone. Every other component passes straight through.
    if internal and client_bonus_data:
        ws5 = wb.create_sheet("השוואה", 1)
        cols5 = ["נציג",
                 "פניקס — וולטה", "פניקס — נציג", "פניקס — רווח",
                 "תעסוקה — וולטה", "שיחות — נציג", "תעסוקה/שיחות — רווח",
                 "בונוס שעתי — עלות", 'סה"כ רווח']
        ds5 = _init_sheet(ws5, f"וולטה מול נציגים  |  {month_label}", len(cols5),
                          meta=f"פנימי בלבד — לא נשלח ללקוח  |  הופק: {now}",
                          tab_color=_GOLD)
        _header_row(ws5, cols5)
        ws5.freeze_panes = "A5"

        billed = {c["employee_id"]: c for c in client_bonus_data}
        tot = {"ph_v": 0, "ph_a": 0, "occ": 0, "calls": 0, "hourly": 0, "shared": 0}
        for ri, b in enumerate(bonus_data, ds5):
            stripe = _STRIPE if ri % 2 == 0 else _WHITE
            ws5.row_dimensions[ri].height = 22
            c      = billed.get(b["employee_id"], {})
            deals  = kpi_map.get(b["name"], {}).get("phoenix", 0)
            ph_v   = deals * ph_client_rate
            ph_a   = b.get("phoenix_bonus", 0)
            occ    = c.get("occupancy_bonus", 0)
            calls  = b.get("calls_bonus", 0)
            hourly = b.get("hourly_bonus", 0)
            shared = b["total"] - calls - ph_a - hourly
            for key, val in (("ph_v", ph_v), ("ph_a", ph_a), ("occ", occ),
                             ("calls", calls), ("hourly", hourly), ("shared", shared)):
                tot[key] += val
            profit = (ph_v - ph_a) + (occ - calls) - hourly

            _cell(ws5, ri, 1, b["name"], bg=stripe, align=_RGT, bold=True)
            for ci, val in enumerate((ph_v, ph_a, ph_v - ph_a,
                                      occ, calls, occ - calls, hourly), 2):
                _cell(ws5, ri, ci, val, bg=stripe, fmt="#,##0 ₪")
            _cell(ws5, ri, 9, profit, bg=_GOOD_BG if profit >= 0 else _BAD_BG,
                  fg=_GOOD_FG if profit >= 0 else _BAD_FG, bold=True, fmt="#,##0 ₪")

        sr5 = len(bonus_data) + ds5
        _summary_row(ws5, sr5, len(cols5),
                     [(1, 'סה"כ')] + [(ci, f"=SUM({get_column_letter(ci)}{ds5}:"
                                           f"{get_column_letter(ci)}{sr5-1})", "#,##0 ₪")
                                      for ci in range(2, len(cols5) + 1)])

        # ── the whole month, by component ──────────────────────────────────
        hr = sr5 + 2
        for ci, label in enumerate(["רכיב", "וולטה משלמת", "אנחנו משלמים", "רווח"], 1):
            cell = ws5.cell(hr, ci, label)
            cell.fill = _fill(_NAVY); cell.font = _font(_GOLD, bold=True, size=11)
            cell.alignment = _CTR; cell.border = _B_HDR
        ws5.row_dimensions[hr].height = 26

        lines = [
            ("פניקס",            tot["ph_v"],   tot["ph_a"]),
            ("תעסוקה / שיחות",   tot["occ"],    tot["calls"]),
            ("בונוס שעתי",       0,             tot["hourly"]),
            ("שאר הבונוסים",     tot["shared"], tot["shared"]),
            ("בונוס מנהל",       manager_bonus, manager_bonus),
        ]
        for ri, (label, volta, ours) in enumerate(lines, hr + 1):
            stripe = _STRIPE if ri % 2 == 0 else _WHITE
            ws5.row_dimensions[ri].height = 22
            _cell(ws5, ri, 1, label, bg=stripe, align=_RGT, bold=True)
            _cell(ws5, ri, 2, volta, bg=stripe, fmt="#,##0 ₪")
            _cell(ws5, ri, 3, ours,  bg=stripe, fmt="#,##0 ₪")
            gap = volta - ours
            _cell(ws5, ri, 4, gap, bg=_GOOD_BG if gap > 0 else _BAD_BG if gap < 0 else stripe,
                  fg=_GOOD_FG if gap > 0 else _BAD_FG if gap < 0 else None,
                  bold=True, fmt="#,##0 ₪")
        volta_all = sum(v for _, v, _ in lines)
        ours_all  = sum(o for _, _, o in lines)
        _summary_row(ws5, hr + 1 + len(lines), 4, [
            (1, 'סה"כ'),
            (2, volta_all, "#,##0 ₪"),
            (3, ours_all, "#,##0 ₪"),
            (4, volta_all - ours_all, "#,##0 ₪"),
        ])
        ws5.cell(hr + 2 + len(lines), 1,
                 "שאר הבונוסים: עמלת תיאומים, יעד צוותי, סרק ומשוב — זהים בשני הצדדים"
                 ).font = _font(_META_FG, size=9)

        _autofit(ws5, {"A": 24, "B": 15, "C": 15, "D": 14, "E": 15,
                       "F": 15, "G": 19, "H": 17, "I": 14})
        _print_setup(ws5)

    wb.save(filepath)


# ── Per-agent sheet helper ────────────────────────────────────────────────────

def _populate_agent_sheet(ws, kpi: dict, bonus: dict,
                          month_label: str, s: dict, now: str,
                          center_meets: bool = False,
                          audience: str = "internal") -> None:
    """One agent's sheet.

    audience="client" is Volta's copy: occupancy pays, and nothing measures
    calls — no gross hours, no calls rate, no hourly line. "internal" is what
    the agent is actually paid on, and what is emailed to them.
    """
    internal    = audience != "client"
    occ_good    = s["occupancy_tier_a_pct"] / 100
    occ_warn    = s["occupancy_tier_b_pct"] / 100
    occ_bon_a   = s.get("occupancy_tier_a_bonus", 300)
    occ_bon_b   = s.get("occupancy_tier_b_bonus", 200)
    idle_good   = s["idle_tier_a_pct"] / 100
    idle_warn   = s["idle_tier_b_pct"] / 100
    idle_bon_a  = s["idle_tier_a_bonus"]
    idle_bon_b  = s["idle_tier_b_bonus"]
    fb_a        = s["feedback_tier_a_score"]
    fb_b        = s["feedback_tier_b_score"]
    fb_bon_a    = s["feedback_tier_a_bonus"]
    fb_bon_b    = s["feedback_tier_b_bonus"]
    mph_good    = s["meetings_per_hour_tier_a"]
    mph_warn    = mph_good * 0.75
    rate_a      = s["meetings_per_hour_tier_a_rate"]
    rate_b      = s["meetings_per_hour_tier_b_rate"]
    center_rate = s.get("center_target_bonus_per_meeting", 1)
    ph_emp_rate = s["phoenix_employee_rate"]
    std_day     = s.get("standard_day_hours", 9)
    cph_a       = s.get("calls_per_hour_tier_a", 6.5)
    cph_b       = s.get("calls_per_hour_tier_b", 6.0)
    cph_c       = s.get("calls_per_hour_tier_c", 5.5)
    cph_a_bon   = s.get("calls_per_hour_tier_a_bonus", 300)
    cph_b_bon   = s.get("calls_per_hour_tier_b_bonus", 200)
    cph_c_bon   = s.get("calls_per_hour_tier_c_bonus", 100)

    mph      = kpi.get("meetings_per_hour", 0)
    meetings = kpi.get("meetings", 0)
    occ      = kpi.get("occupancy_pct", 0)
    idl      = kpi.get("idle_pct", 0)
    fs       = kpi.get("feedback_score")
    ph_count = kpi.get("phoenix", 0)
    month_days = days_in_month(month_label)
    role_days  = kpi.get("role_days", month_days)
    # live Excel proration — editing the days cell moves the fixed bonuses with it
    wd_mult  = f"*MIN(1,B{{}}/{month_days})"
    base_r   = rate_a if mph >= mph_good else rate_b
    ctr_b    = meetings * center_rate if center_meets else 0

    ncols = 4
    ds    = _init_sheet(ws, f"דוח בונוס אישי  —  {kpi['name']}", ncols,
                        meta=f"{month_label}  |  הופק: {now}",
                        tab_color=_GOLD)
    _header_row(ws, ["מדד", "ביצועים", "יעד", "בונוס (₪)"])

    # Row indices for formula cross-references, assigned in order so either
    # copy can drop rows without any formula pointing at the wrong one.
    order = ["hrs",    # שעות נטו — לתיאומים/שעה
             "ghrs",   # שעות ברוטו — לשיחות/שעה          (internal only)
             "wd",     # ימים בתפקיד
             "mtg",    # תיאומים
             "mph",    # תיאומים לשעה
             "mtgb",   # עמלת תיאומים
             "ctr",    # בונוס ליעד צוותי
             "occ",    # אחוז תעסוקה
             "idlc",   # שיחות סרק
             "ans",    # שיחות שנענו
             "totc",   # סה"כ שיחות
             "cph",    # שיחות לשעה                        (internal only)
             "ansr",   # אחוז מענה
             "idl",    # אחוז סרק
             "fb",     # ציון משוב
             "ph"]     # עסקת פניקס
    if not internal:
        order = [k for k in order if k not in ("ghrs", "cph")]
    R = {k: ds + i for i, k in enumerate(order)}
    r_hrs, r_wd, r_mtg, r_mph = R["hrs"], R["wd"], R["mtg"], R["mph"]
    r_mtgb, r_ctr, r_occ, r_idlc = R["mtgb"], R["ctr"], R["occ"], R["idlc"]
    r_ans, r_totc, r_ansr, r_idl = R["ans"], R["totc"], R["ansr"], R["idl"]
    r_fb, r_ph = R["fb"], R["ph"]
    r_ghrs, r_cph = R.get("ghrs"), R.get("cph")

    rows = [
        (r_hrs,  "שעות נטו" if internal else "שעות עבודה",
         round(kpi.get("hours", 0), 1), "0.0",
         "ללא הפסקות — לתיאומים/שעה" if internal else "—", None, None, "—"),

        (r_wd,   "ימים בתפקיד",
         role_days, None,
         _role_period_label(kpi, month_days), None, None, "—"),

        (r_mtg,  "תיאומים",
         meetings, None,
         "—", None, None, "—"),

        (r_mph,  "תיאומים לשעה",
         f"=B{r_mtg}/B{r_hrs}", "0.00",
         f"≥ {mph_good}",
         *_status_color(mph, mph_good, mph_warn, True), "—"),

        (r_mtgb, "עמלת תיאומים",
         f"שער {'A' if base_r == rate_a else 'B'}  ({base_r}₪ לתיאום)", None,
         f"=IF(B{r_mph}>={mph_good},{rate_a},{rate_b})₪ × תיאומים",
         _GOOD_BG, _GOOD_FG,
         f"=IF(B{r_mph}>={mph_good},B{r_mtg}*{rate_a},B{r_mtg}*{rate_b})"),

        (r_ctr,  "בונוס ליעד צוותי",
         "✅ עמד" if center_meets else "❌ לא עמד", None,
         f"+{center_rate}₪ לתיאום",
         _GOOD_BG if center_meets else _BAD_BG,
         _GOOD_FG if center_meets else _BAD_FG,
         f"=B{r_mtg}*{center_rate}*{int(center_meets)}"),

        # Volta is billed on occupancy; the agent is not paid on it
        (r_occ,  "אחוז תעסוקה",
         occ, "0.0%",
         "—" if internal else f"≥ {occ_good*100:.0f}%",
         *_status_color(occ, occ_good, occ_warn, True),
         "—" if internal else
         f"=ROUND(IF(B{r_occ}>={occ_good},{occ_bon_a},IF(B{r_occ}>={occ_warn},{occ_bon_b},0))"
         + wd_mult.format(r_wd) + ",0)"),

        (r_idlc, "שיחות סרק",
         kpi.get("idle_calls", 0), None,
         "—", None, None, "—"),

        (r_ans,  "שיחות שנענו",
         kpi.get("answered_calls", 0), None,
         "—", None, None, "—"),

        (r_totc, 'סה"כ שיחות',
         kpi.get("total_calls", kpi.get("answered_calls", 0)), None,
         "—", None, None, "—"),

        (r_ansr, "אחוז מענה",
         f"=IF(B{r_totc}=0,0,B{r_ans}/B{r_totc})", "0.0%",
         "—", None, None, "—"),

        (r_idl,  "אחוז סרק",
         idl, "0.00%",
         f"≤ {idle_good*100:.0f}%",
         *_status_color(idl, idle_good, idle_warn, False),
         f"=ROUND(IF(B{r_idl}<={idle_good},{idle_bon_a},IF(B{r_idl}<={idle_warn},{idle_bon_b},0))"
         + wd_mult.format(r_wd) + ",0)"),

        (r_fb,   "ציון משוב",
         fs if fs is not None else "—", "0.0" if fs else None,
         f"≥ {fb_b}",
         _GOOD_BG if fs and fs >= fb_a else _WARN_BG if fs and fs >= fb_b else None, None,
         f"=ROUND(IF(ISNUMBER(B{r_fb}),IF(B{r_fb}>={fb_a},{fb_bon_a},"
         f"IF(B{r_fb}>={fb_b},{fb_bon_b},0)),0)" + wd_mult.format(r_wd) + ",0)"),

        (r_ph,   "עסקת פניקס",
         ph_count, None,
         f"{ph_emp_rate}₪ לעסקה",
         _GOOD_BG if ph_count > 0 else None, _GOOD_FG if ph_count > 0 else None,
         f"=B{r_ph}*{ph_emp_rate}"),
    ]
    if internal:
        rows += [
            (r_ghrs, "שעות ברוטו",
             round(kpi.get("gross_hours", kpi.get("hours", 0)), 1), "0.0",
             "כולל הפסקות — לשיחות/שעה", None, None, "—"),

            (r_cph,  "שיחות לשעה",
             f"=IF(B{r_ghrs}=0,0,B{r_totc}/B{r_ghrs})", "0.00",
             f"≥ {cph_a} לשעה  ({cph_a * std_day:.1f} ליום)",
             *_status_color(kpi.get("calls_per_hour", 0), cph_a, cph_c, True),
             f"=ROUND(IF(B{r_cph}>={cph_a},{cph_a_bon},"
             f"IF(B{r_cph}>={cph_b},{cph_b_bon},IF(B{r_cph}>={cph_c},{cph_c_bon},0)))"
             + wd_mult.format(r_wd) + ",0)"),
        ]

    # an approved hourly bonus gets its own line, right above the total — ours to pay
    hourly = bonus.get("hourly_bonus", 0) if internal else 0
    r_last = r_ph
    if hourly:
        r_last = r_ph + 1
        gross  = kpi.get("gross_hours", kpi.get("hours", 0))
        rows.append(
            (r_last, "בונוס שעתי (באישור ג'וש)",
             f"{gross:.1f} שעות × ₪{hourly_bonus_rate(kpi.get('employee_id'))}", None,
             "—", None, None, hourly))

    for ri, label, perf, pfmt, target, p_bg, p_fg, bval in rows:
        stripe = _STRIPE if ri % 2 == 0 else _WHITE
        ws.row_dimensions[ri].height = 22
        _cell(ws, ri, 1, label,  bg=stripe, align=_RGT, bold=True)
        _cell(ws, ri, 2, perf,   bg=p_bg or stripe, fg=p_fg, fmt=pfmt)
        _cell(ws, ri, 3, target, bg=stripe, fg=_META_FG)
        if bval == "—":
            _cell(ws, ri, 4, "—", bg=stripe, fg=_META_FG)
        else:
            # formula string: write & keep styling of bonus cell
            stripe_d = _STRIPE if ri % 2 == 0 else _WHITE
            py_val = 0
            try:
                py_val = float(bval) if not str(bval).startswith("=") else 1
            except (TypeError, ValueError):
                pass
            bg_d = _GOOD_BG if py_val > 0 else stripe_d
            fg_d = _GOOD_FG if py_val > 0 else _META_FG
            if str(bval).startswith("="):
                # formula — color based on Python-computed value for reference
                bname_map = {
                    r_mtgb: bonus["meetings_bonus"] - ctr_b,
                    r_ctr:  ctr_b,
                    r_cph:  bonus.get("calls_bonus", 0),
                    r_occ:  bonus.get("occupancy_bonus", 0),
                    r_idl:  bonus["idle_bonus"],
                    r_fb:   bonus["feedback_bonus"],
                    r_ph:   bonus["phoenix_bonus"],
                }
                py_ref = bname_map.get(ri, 0)
                bg_d = _GOOD_BG if py_ref > 0 else stripe_d
                fg_d = _GOOD_FG if py_ref > 0 else _META_FG
            _cell(ws, ri, 4, bval, bg=bg_d, fg=fg_d, bold=True, fmt="#,##0 ₪")

    total_row = r_last + 1
    ws.row_dimensions[total_row].height = 28
    bg, fg = _bonus_color(bonus["total"])
    _summary_row(ws, total_row, ncols, [
        (1, 'סה"כ בונוס לתשלום'),
        (4, f"=SUM(D{ds}:D{total_row-1})", "#,##0 ₪"),
    ])
    ws.cell(total_row, 4).fill = _fill(bg)
    ws.cell(total_row, 4).font = _font(fg, bold=True, size=14)

    # ── Feedback details section ──────────────────────────────────────────────
    fb_details = kpi.get("feedback_details") or {}
    criteria   = fb_details.get("criteria", [])
    strengths  = fb_details.get("strengths", [])
    improvs    = fb_details.get("improvements", [])

    if criteria or strengths or improvs:
        cur = total_row + 2  # blank separator

        # Section header
        ws.merge_cells(start_row=cur, start_column=1, end_row=cur, end_column=ncols)
        c = ws.cell(cur, 1, "פירוט משוב")
        c.fill = _fill(_NAVY_MD); c.font = _font(_GOLD, bold=True, size=12)
        c.alignment = _CTR; ws.row_dimensions[cur].height = 24
        cur += 1

        # Criteria table
        if criteria:
            _cell(ws, cur, 1, "קריטריון",     bg=_NAVY, fg=_GOLD, bold=True)
            _cell(ws, cur, 2, "ציון ממוצע",   bg=_NAVY, fg=_GOLD, bold=True)
            _cell(ws, cur, 3, "ציון שיחה 1", bg=_NAVY, fg=_GOLD, bold=True)
            _cell(ws, cur, 4, "ציון שיחה 2+",bg=_NAVY, fg=_GOLD, bold=True)
            ws.row_dimensions[cur].height = 20
            cur += 1

            for ci, crit in enumerate(criteria):
                stripe = _STRIPE if ci % 2 == 0 else _WHITE
                avg = crit["avg"]
                avg_bg = _GOOD_BG if avg >= fb_a else _WARN_BG if avg >= fb_b else _BAD_BG
                avg_fg = _GOOD_FG if avg >= fb_a else _WARN_FG if avg >= fb_b else _BAD_FG
                _cell(ws, cur, 1, crit["label"], bg=stripe, align=_RGT, bold=True)
                _cell(ws, cur, 2, avg,           bg=avg_bg, fg=avg_fg, fmt="0.0", bold=True)
                scores = crit.get("scores", [])
                _cell(ws, cur, 3, scores[0] if len(scores) > 0 else "—", bg=stripe, fmt="0.0")
                extra = f"{', '.join(str(x) for x in scores[1:])}" if len(scores) > 1 else "—"
                _cell(ws, cur, 4, extra, bg=stripe)
                ws.row_dimensions[cur].height = 20
                cur += 1

        # Strengths
        if strengths:
            cur += 1
            ws.merge_cells(start_row=cur, start_column=1, end_row=cur, end_column=ncols)
            c = ws.cell(cur, 1, "✅  נקודות לשימור")
            c.fill = _fill(_GOOD_BG); c.font = _font(_GOOD_FG, bold=True)
            c.alignment = _RGT; ws.row_dimensions[cur].height = 20
            cur += 1
            for txt in strengths:
                ws.merge_cells(start_row=cur, start_column=1, end_row=cur, end_column=ncols)
                c = ws.cell(cur, 1, f"• {txt}")
                c.fill = _fill(_STRIPE); c.font = _font(_NAVY)
                c.alignment = Alignment(horizontal="right", vertical="center",
                                        readingOrder=2, wrap_text=True)
                ws.row_dimensions[cur].height = 32
                cur += 1

        # Improvements
        if improvs:
            cur += 1
            ws.merge_cells(start_row=cur, start_column=1, end_row=cur, end_column=ncols)
            c = ws.cell(cur, 1, "📌  נקודות לשיפור")
            c.fill = _fill(_WARN_BG); c.font = _font(_WARN_FG, bold=True)
            c.alignment = _RGT; ws.row_dimensions[cur].height = 20
            cur += 1
            for txt in improvs:
                ws.merge_cells(start_row=cur, start_column=1, end_row=cur, end_column=ncols)
                c = ws.cell(cur, 1, f"• {txt}")
                c.fill = _fill(_STRIPE); c.font = _font(_NAVY)
                c.alignment = Alignment(horizontal="right", vertical="center",
                                        readingOrder=2, wrap_text=True)
                ws.row_dimensions[cur].height = 32
                cur += 1

    _autofit(ws, {"A": 28, "B": 20, "C": 24, "D": 16})
    _print_setup(ws)


# ── Per-agent bonus file ───────────────────────────────────────────────────────

def export_agent_bonus(kpi: dict, bonus: dict,
                       month_label: str, filepath: str,
                       center_meets: bool = False) -> None:
    s   = load_settings()["bonus_thresholds"]
    now = datetime.now().strftime("%d/%m/%Y %H:%M")
    wb  = openpyxl.Workbook()
    ws  = wb.active
    ws.title = "בונוס אישי"
    _populate_agent_sheet(ws, kpi, bonus, month_label, s, now, center_meets)
    wb.save(filepath)
