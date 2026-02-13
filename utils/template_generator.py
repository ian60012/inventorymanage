"""
Excel模板生成工具 - 生成导入模板文件（英文表头 + 英文下载名）
"""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from io import BytesIO

# 下载时使用的英文文件名（不含路径）
TEMPLATE_DOWNLOAD_FILENAME = "product_import_template.xlsx"

def generate_import_template():
    """
    生成导入模板Excel文件（英文表头、清晰版式）

    Returns:
        BytesIO: Excel文件的字节流
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Product List"

    column_widths = {
        'A': 14,   # Zone
        'B': 18,   # Item Code
        'C': 28,   # Product Name
        'D': 14,   # Spec
        'E': 14,   # Pack Info
        'F': 14,   # Book Qty Case
        'G': 14,   # Book Qty Inner
        'H': 18,   # Max Daily Usage
        'I': 18,   # Avg Daily Usage
        'J': 20,   # Max Lead Time Days
        'K': 20,   # Avg Lead Time Days
        'L': 16,   # Packs Per Case
    }
    for col, width in column_widths.items():
        ws.column_dimensions[col].width = width

    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_alignment = Alignment(horizontal="center", vertical="center")
    data_alignment = Alignment(horizontal="left", vertical="center")

    # Row 1: 英文表头（与 COLUMN_MAPPING 中的英文名一致，便于导入识别）
    headers = [
        "Zone",
        "Item Code",
        "Product Name",
        "Spec",
        "Pack Info",
        "Book Qty Case",
        "Book Qty Inner",
        "Max Daily Usage",
        "Avg Daily Usage",
        "Max Lead Time Days",
        "Avg Lead Time Days",
        "Packs Per Case",
    ]
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.value = header
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment

    # Row 2-4: 示例数据
    example_data = [
        ["HQ Freezer", "SKU001", "Apple Juice", "500ml", "10/case", 100, 50, 20, 12, 14, 7, 10],
        ["HQ Freezer", "SKU002", "Orange Juice", "500ml", "12/case", 80, 40, None, None, None, None, 12],
        ["Sydney WH", "SKU001", "Apple Juice", "500ml", "10/case", 50, 25, None, None, None, None, None],
    ]
    for row_idx, row_data in enumerate(example_data, start=2):
        for col_idx, value in enumerate(row_data, start=1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.value = value
            cell.alignment = data_alignment

    # Row 5: 空行
    # Row 6: 说明（集中底部，不打断数据区）
    note_row = 6
    ws.merge_cells(f'A{note_row}:L{note_row}')
    note_cell = ws.cell(row=note_row, column=1)
    note_cell.value = (
        "Required: Item Code, Product Name. "
        "Optional: Zone, Spec, Pack Info, Book Qty Case/Inner, "
        "Max Daily Usage (packs/day), Avg Daily Usage (packs/day), "
        "Max Lead Time Days, Avg Lead Time Days, Packs Per Case. "
        "If all 4 usage/lead-time params are filled, safety stock is auto-calculated: "
        "(Max Daily Usage x Max Lead Time) - (Avg Daily Usage x Avg Lead Time). "
        "Duplicate rows (same Item Code + Name + Spec + Pack Info) are merged into one product. "
        "You may delete the example rows and fill in your data."
    )
    note_cell.font = Font(size=9, italic=True, color="666666")
    note_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[note_row].height = 55

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output
