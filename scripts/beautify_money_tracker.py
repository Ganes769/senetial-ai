"""Rebuild money_tracker -uk.xlsx with clean formatting.

Amount values in column C are copied through untouched. The only maths change is
that a row marked "Paid" now contributes 0 to the outstanding column instead of
a negative amount, so the total is the real remaining balance.
"""

import shutil
from pathlib import Path

import openpyxl
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

SRC = Path("/Users/ganesh/Downloads/money_tracker -uk.xlsx")
BACKUP = SRC.with_name("money_tracker -uk (original backup).xlsx")

NAVY = "FF1F3864"
SLATE = "FF44546A"
LIGHT = "FFF4F6FA"
BAND = "FFF9FAFC"
LINE = "FFD6DCE5"
MONEY = '"NPR "#,##0.00'

HEADER_ROW = 8
FIRST_DATA = 9
SPARE_ROWS = 8

src_wb = openpyxl.load_workbook(SRC)
src_ws = src_wb["Money Tracker"]
records = [[src_ws.cell(r, c).value for c in range(1, 7)] for r in range(2, 23)]

last_data = FIRST_DATA + len(records) + SPARE_ROWS - 1
total_row = last_data + 2

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "Money Tracker"

thin = Side(style="thin", color=LINE)
box = Border(left=thin, right=thin, top=thin, bottom=thin)


def money_range(col):
    return f"${col}${FIRST_DATA}:${col}${last_data}"


# ---------------------------------------------------------------- title block
ws.merge_cells(f"A1:F1")
title = ws["A1"]
title.value = "MONEY TRACKER"
title.font = Font(name="Calibri", size=20, bold=True, color="FFFFFFFF")
title.fill = PatternFill("solid", fgColor=NAVY)
title.alignment = Alignment(horizontal="left", vertical="center", indent=1)
ws.row_dimensions[1].height = 34

ws.merge_cells("A2:F2")
sub = ws["A2"]
sub.value = "All amounts in NPR  ·  rows marked Paid are struck through and excluded from the outstanding total"
sub.font = Font(name="Calibri", size=10, italic=True, color="FFFFFFFF")
sub.fill = PatternFill("solid", fgColor=SLATE)
sub.alignment = Alignment(horizontal="left", vertical="center", indent=1)
ws.row_dimensions[2].height = 20
ws.row_dimensions[3].height = 7

# ------------------------------------------------------------- summary block
summary = [
    ("Total borrowed", f"=SUM({money_range('C')})", "FFFFFFFF", NAVY),
    ("Total paid", f'=SUMIF({money_range("E")},"Paid",{money_range("C")})', "FFFFFFFF", "FF2E7D32"),
    ("Remaining to pay", f"=SUM({money_range('D')})", "FFFFFFFF", "FFB54708"),
]
for offset, (label, formula, fg, bg) in enumerate(summary):
    row = 4 + offset
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
    lab = ws.cell(row, 1, label)
    lab.font = Font(name="Calibri", size=11, bold=True, color=fg)
    lab.fill = PatternFill("solid", fgColor=bg)
    lab.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.cell(row, 2).fill = PatternFill("solid", fgColor=bg)

    val = ws.cell(row, 3, formula)
    val.number_format = MONEY
    val.font = Font(name="Calibri", size=12, bold=True, color=bg)
    val.fill = PatternFill("solid", fgColor=LIGHT)
    val.alignment = Alignment(horizontal="right", vertical="center", indent=1)
    val.border = box
    ws.row_dimensions[row].height = 22

counts = [
    ("Entries", f"=COUNTA({money_range('B')})"),
    ("Settled", f'=COUNTIF({money_range("E")},"Paid")'),
    ("Pending", f'=COUNTIF({money_range("E")},"Not Paid")'),
]
for offset, (label, formula) in enumerate(counts):
    row = 4 + offset
    ws.merge_cells(start_row=row, start_column=4, end_row=row, end_column=5)
    lab = ws.cell(row, 4, label)
    lab.font = Font(name="Calibri", size=11, bold=True, color=SLATE)
    lab.fill = PatternFill("solid", fgColor=LIGHT)
    lab.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.cell(row, 5).fill = PatternFill("solid", fgColor=LIGHT)
    ws.cell(row, 5).border = box

    val = ws.cell(row, 6, formula)
    val.font = Font(name="Calibri", size=12, bold=True, color=SLATE)
    val.fill = PatternFill("solid", fgColor=LIGHT)
    val.alignment = Alignment(horizontal="center", vertical="center")
    val.border = box

ws.row_dimensions[7].height = 10

# -------------------------------------------------------------- header + data
headers = ["Date", "Name", "Amount", "Outstanding", "Status", "Notes"]
for col, name in enumerate(headers, start=1):
    cell = ws.cell(HEADER_ROW, col, name)
    cell.font = Font(name="Calibri", size=11, bold=True, color="FFFFFFFF")
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="center", vertical="center")
    cell.border = box
ws.row_dimensions[HEADER_ROW].height = 26

for index in range(len(records) + SPARE_ROWS):
    row = FIRST_DATA + index
    record = records[index] if index < len(records) else [None] * 6
    date, name, amount, _, status, note = record

    ws.cell(row, 1, date)
    ws.cell(row, 2, name)
    ws.cell(row, 3, amount)
    ws.cell(row, 4, f'=IF($B{row}="","",IF($E{row}="Paid",0,$C{row}))')
    ws.cell(row, 5, status if status else ("Not Paid" if name else None))
    ws.cell(row, 6, note)

    ws.row_dimensions[row].height = 20
    for col in range(1, 7):
        cell = ws.cell(row, col)
        cell.border = box
        cell.font = Font(name="Calibri", size=11, color="FF22272F")

    ws.cell(row, 1).alignment = Alignment(horizontal="center", vertical="center")
    if isinstance(date, str):
        ws.cell(row, 1).font = Font(name="Calibri", size=11, color="FF9AA0A6", italic=True)
    else:
        ws.cell(row, 1).number_format = "dd/mm/yyyy"
    ws.cell(row, 2).alignment = Alignment(horizontal="left", vertical="center", indent=1)
    for col in (3, 4):
        ws.cell(row, col).number_format = MONEY
        ws.cell(row, col).alignment = Alignment(horizontal="right", vertical="center", indent=1)
    ws.cell(row, 5).alignment = Alignment(horizontal="center", vertical="center")
    ws.cell(row, 6).alignment = Alignment(horizontal="left", vertical="center", indent=1, wrap_text=True)

# ------------------------------------------------------------------ total row
ws.merge_cells(start_row=total_row, start_column=1, end_row=total_row, end_column=2)
label = ws.cell(total_row, 1, "TOTAL")
label.font = Font(name="Calibri", size=12, bold=True, color="FFFFFFFF")
label.fill = PatternFill("solid", fgColor=NAVY)
label.alignment = Alignment(horizontal="right", vertical="center", indent=1)
ws.cell(total_row, 2).fill = PatternFill("solid", fgColor=NAVY)

for col, formula in ((3, f"=SUM({money_range('C')})"), (4, f"=SUM({money_range('D')})")):
    cell = ws.cell(total_row, col, formula)
    cell.number_format = MONEY
    cell.font = Font(name="Calibri", size=12, bold=True, color="FFFFFFFF")
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="right", vertical="center", indent=1)

for col in (5, 6):
    ws.cell(total_row, col).fill = PatternFill("solid", fgColor=NAVY)
ws.row_dimensions[total_row].height = 26

note_row = total_row + 2
ws.merge_cells(start_row=note_row, start_column=1, end_row=note_row, end_column=6)
hint = ws.cell(note_row, 1, 'Set Status to "Paid" to strike the row out — Outstanding drops to 0 and the amount leaves the remaining total. Amount is never edited.')
hint.font = Font(name="Calibri", size=9, italic=True, color="FF7A838F")
hint.alignment = Alignment(horizontal="left", vertical="center", indent=1)

# --------------------------------------------------- conditional formatting
data_span = f"A{FIRST_DATA}:F{last_data}"

ws.conditional_formatting.add(
    data_span,
    FormulaRule(
        formula=[f'AND($B{FIRST_DATA}<>"",MOD(ROW(),2)=0)'],
        fill=PatternFill("solid", bgColor=BAND),
    ),
)
ws.conditional_formatting.add(
    data_span,
    FormulaRule(
        formula=[f'AND($B{FIRST_DATA}<>"",$E{FIRST_DATA}="Paid")'],
        font=Font(strike=True, color="FF9AA0A6"),
    ),
)
ws.conditional_formatting.add(
    f"E{FIRST_DATA}:E{last_data}",
    FormulaRule(
        formula=[f'$E{FIRST_DATA}="Paid"'],
        font=Font(bold=True, strike=True, color="FF1B5E20"),
        fill=PatternFill("solid", bgColor="FFD7F0DB"),
    ),
)
ws.conditional_formatting.add(
    f"E{FIRST_DATA}:E{last_data}",
    FormulaRule(
        formula=[f'$E{FIRST_DATA}="Not Paid"'],
        font=Font(bold=True, color="FF9C4221"),
        fill=PatternFill("solid", bgColor="FFFDEBD3"),
    ),
)

# ------------------------------------------------------------------- polish
dv = DataValidation(type="list", formula1='"Not Paid,Paid"', allow_blank=True, showDropDown=False)
ws.add_data_validation(dv)
dv.add(f"E{FIRST_DATA}:E{last_data}")

widths = {"A": 14, "B": 30, "C": 18, "D": 18, "E": 14, "F": 38}
for col, width in widths.items():
    ws.column_dimensions[col].width = width

ws.freeze_panes = f"A{FIRST_DATA}"
ws.auto_filter.ref = f"A{HEADER_ROW}:F{last_data}"
ws.sheet_view.showGridLines = False
ws.print_title_rows = f"{HEADER_ROW}:{HEADER_ROW}"
ws.page_setup.orientation = "landscape"
ws.page_setup.fitToWidth = 1
ws.sheet_properties.pageSetUpPr.fitToPage = True
ws.sheet_properties.tabColor = NAVY.replace("FF", "", 1)

if not BACKUP.exists():
    shutil.copy2(SRC, BACKUP)
wb.save(SRC)

print(f"backup : {BACKUP}")
print(f"written: {SRC}")
print(f"rows   : {len(records)} data + {SPARE_ROWS} spare (rows {FIRST_DATA}-{last_data}), total row {total_row}")
for col in range(1, 7):
    print(" ", get_column_letter(col), headers[col - 1])
