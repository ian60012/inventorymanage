"""
原材料匯入範本生成工具 — 生成 Excel 範本供下載填寫
"""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from io import BytesIO

RAW_TEMPLATE_DOWNLOAD_FILENAME = "raw_material_import_template.xlsx"


def generate_raw_import_template():
    """
    生成原材料匯入範本 Excel（英文表頭）。

    Returns:
        BytesIO: Excel 檔案的位元組流
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Raw Materials"

    column_widths = {
        'A': 18,   # Item Code
        'B': 28,   # Name
        'C': 16,   # Spec
        'D': 10,   # Unit
        'E': 14,   # Safety Stock
        'F': 18,   # Max Daily Usage
        'G': 18,   # Avg Daily Usage
        'H': 18,   # Max Lead Time Days
        'I': 18,   # Avg Lead Time Days
    }
    for col, width in column_widths.items():
        ws.column_dimensions[col].width = width

    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_alignment = Alignment(horizontal="center", vertical="center")
    data_alignment = Alignment(horizontal="left", vertical="center")

    # Row 1: 表頭
    headers = [
        "Item Code", "Name", "Spec", "Unit", "Safety Stock",
        "Max Daily Usage", "Avg Daily Usage", "Max Lead Time Days", "Avg Lead Time Days",
    ]
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.value = header
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment

    # Row 2-4: 示例數據
    example_data = [
        ["RM-001", "Flour", "25kg/bag", "kg", 500, 50, 30, 14, 7],
        ["RM-002", "Sugar", "50kg/bag", "kg", 300, None, None, None, None],
        ["RM-003", "Olive Oil", "5L/drum", "L", 100, 10, 6, 21, 10],
    ]
    for row_idx, row_data in enumerate(example_data, start=2):
        for col_idx, value in enumerate(row_data, start=1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.value = value
            cell.alignment = data_alignment

    # Row 6: 說明
    note_row = 6
    ws.merge_cells(f'A{note_row}:I{note_row}')
    note_cell = ws.cell(row=note_row, column=1)
    note_cell.value = (
        "Required: Item Code, Name. "
        "Optional: Spec, Unit (default: kg), Safety Stock, "
        "Max Daily Usage, Avg Daily Usage, Max Lead Time Days, Avg Lead Time Days. "
        "If all 4 calculation params are filled, safety stock is auto-calculated: "
        "(Max Daily Usage x Max Lead Time) - (Avg Daily Usage x Avg Lead Time). "
        "Duplicate Item Code rows are merged (last value wins). "
        "Delete the example rows and fill in your data."
    )
    note_cell.font = Font(size=9, italic=True, color="666666")
    note_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[note_row].height = 50

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output
