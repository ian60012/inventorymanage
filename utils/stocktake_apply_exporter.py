"""
盤點套用報告匯出工具 — 將套用前後數據匯出為 Excel
"""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from io import BytesIO
from utils.timezone_utils import format_datetime_melbourne


def _common_styles():
    """共用樣式"""
    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    title_font = Font(bold=True, size=14)
    label_font = Font(bold=True, size=10)
    data_font = Font(size=10)
    data_alignment = Alignment(horizontal="left", vertical="center")
    number_alignment = Alignment(horizontal="right", vertical="center")
    border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin'),
    )
    green_fill = PatternFill(start_color="d4edda", end_color="d4edda", fill_type="solid")
    red_fill = PatternFill(start_color="f8d7da", end_color="f8d7da", fill_type="solid")
    return {
        'header_fill': header_fill,
        'header_font': header_font,
        'header_alignment': header_alignment,
        'title_font': title_font,
        'label_font': label_font,
        'data_font': data_font,
        'data_alignment': data_alignment,
        'number_alignment': number_alignment,
        'border': border,
        'green_fill': green_fill,
        'red_fill': red_fill,
    }


def export_apply_report_to_excel(plan, apply_record):
    """
    匯出成品盤點套用報告為 Excel。

    Args:
        plan: StocktakePlan 物件
        apply_record: dict with keys: applied_at, applied_by, applied_count, adjustments

    Returns:
        BytesIO: Excel 檔案位元組流
    """
    s = _common_styles()
    wb = Workbook()
    ws = wb.active
    ws.title = "盤點套用報告"

    # 列寬
    col_widths = {
        'A': 18, 'B': 28, 'C': 16,
        'D': 14, 'E': 14, 'F': 14, 'G': 14,
        'H': 14, 'I': 14,
    }
    for col, w in col_widths.items():
        ws.column_dimensions[col].width = w

    current_row = 1

    # 標題
    ws.merge_cells(f'A{current_row}:I{current_row}')
    title_cell = ws.cell(row=current_row, column=1)
    title_cell.value = f"盤點套用報告：{plan.name}"
    title_cell.font = s['title_font']
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    current_row += 1

    # 計畫資訊
    info_rows = [
        ("套用時間", format_datetime_melbourne(apply_record['applied_at'])),
        ("操作人", apply_record['applied_by']),
        ("調整品項數", str(apply_record['applied_count'])),
    ]
    for label, value in info_rows:
        ws.merge_cells(f'A{current_row}:B{current_row}')
        lc = ws.cell(row=current_row, column=1)
        lc.value = label + "："
        lc.font = s['label_font']
        lc.alignment = Alignment(horizontal="right", vertical="center")
        ws.merge_cells(f'C{current_row}:I{current_row}')
        vc = ws.cell(row=current_row, column=3)
        vc.value = value
        vc.font = s['data_font']
        vc.alignment = Alignment(horizontal="left", vertical="center")
        current_row += 1

    current_row += 1  # 空行

    # 表頭
    headers = [
        "物料編碼", "名稱", "庫區",
        "套用前箱數", "套用前包數", "套用後箱數", "套用後包數",
        "差異箱數", "差異包數",
    ]
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=current_row, column=col_idx)
        cell.value = header
        cell.font = s['header_font']
        cell.fill = s['header_fill']
        cell.alignment = s['header_alignment']
        cell.border = s['border']
    current_row += 1

    # 數據行
    adjustments = apply_record.get('adjustments', [])
    for adj in adjustments:
        before = adj.get('before', {})
        after = adj.get('after', {})
        delta = adj.get('delta', {})
        row_data = [
            adj.get('item_code', ''),
            adj.get('item_name', ''),
            adj.get('location', ''),
            before.get('case', 0),
            before.get('inner', 0),
            after.get('case', 0),
            after.get('inner', 0),
            delta.get('case', 0),
            delta.get('inner', 0),
        ]
        for col_idx, value in enumerate(row_data, start=1):
            cell = ws.cell(row=current_row, column=col_idx)
            cell.value = value
            cell.font = s['data_font']
            cell.border = s['border']
            if col_idx >= 4:
                cell.alignment = s['number_alignment']
            else:
                cell.alignment = s['data_alignment']
            # 差異欄顏色
            if col_idx == 8:
                d = delta.get('case', 0)
                if d > 0:
                    cell.fill = s['green_fill']
                elif d < 0:
                    cell.fill = s['red_fill']
            if col_idx == 9:
                d = delta.get('inner', 0)
                if d > 0:
                    cell.fill = s['green_fill']
                elif d < 0:
                    cell.fill = s['red_fill']
        current_row += 1

    # 統計
    current_row += 1
    ws.merge_cells(f'A{current_row}:I{current_row}')
    sc = ws.cell(row=current_row, column=1)
    sc.value = f"共 {len(adjustments)} 個品項有差異調整"
    sc.font = s['label_font']
    sc.alignment = Alignment(horizontal="left", vertical="center")

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output


def export_raw_apply_report_to_excel(plan, apply_record):
    """
    匯出原材料盤點套用報告為 Excel。

    Args:
        plan: RawStocktakePlan 物件
        apply_record: dict with keys: applied_at, applied_by, applied_count, adjustments

    Returns:
        BytesIO: Excel 檔案位元組流
    """
    s = _common_styles()
    wb = Workbook()
    ws = wb.active
    ws.title = "原材料盤點套用報告"

    col_widths = {
        'A': 18, 'B': 28, 'C': 10,
        'D': 16, 'E': 16, 'F': 16,
    }
    for col, w in col_widths.items():
        ws.column_dimensions[col].width = w

    current_row = 1

    # 標題
    ws.merge_cells(f'A{current_row}:F{current_row}')
    title_cell = ws.cell(row=current_row, column=1)
    title_cell.value = f"原材料盤點套用報告：{plan.name}"
    title_cell.font = s['title_font']
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    current_row += 1

    # 計畫資訊
    info_rows = [
        ("套用時間", format_datetime_melbourne(apply_record['applied_at'])),
        ("操作人", apply_record['applied_by']),
        ("調整品項數", str(apply_record['applied_count'])),
    ]
    for label, value in info_rows:
        ws.merge_cells(f'A{current_row}:B{current_row}')
        lc = ws.cell(row=current_row, column=1)
        lc.value = label + "："
        lc.font = s['label_font']
        lc.alignment = Alignment(horizontal="right", vertical="center")
        ws.merge_cells(f'C{current_row}:F{current_row}')
        vc = ws.cell(row=current_row, column=3)
        vc.value = value
        vc.font = s['data_font']
        vc.alignment = Alignment(horizontal="left", vertical="center")
        current_row += 1

    current_row += 1  # 空行

    # 表頭
    headers = ["物料編碼", "名稱", "單位", "套用前數量", "套用後數量", "差異"]
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=current_row, column=col_idx)
        cell.value = header
        cell.font = s['header_font']
        cell.fill = s['header_fill']
        cell.alignment = s['header_alignment']
        cell.border = s['border']
    current_row += 1

    # 數據行
    adjustments = apply_record.get('adjustments', [])
    for adj in adjustments:
        row_data = [
            adj.get('item_code', ''),
            adj.get('item_name', ''),
            adj.get('unit', ''),
            adj.get('before_qty', 0),
            adj.get('after_qty', 0),
            adj.get('delta', 0),
        ]
        for col_idx, value in enumerate(row_data, start=1):
            cell = ws.cell(row=current_row, column=col_idx)
            cell.value = value
            cell.font = s['data_font']
            cell.border = s['border']
            if col_idx >= 4:
                cell.alignment = s['number_alignment']
            else:
                cell.alignment = s['data_alignment']
            # 差異欄顏色
            if col_idx == 6:
                d = adj.get('delta', 0)
                if d > 0:
                    cell.fill = s['green_fill']
                elif d < 0:
                    cell.fill = s['red_fill']
        current_row += 1

    # 統計
    current_row += 1
    ws.merge_cells(f'A{current_row}:F{current_row}')
    sc = ws.cell(row=current_row, column=1)
    sc.value = f"共 {len(adjustments)} 個品項有差異調整"
    sc.font = s['label_font']
    sc.alignment = Alignment(horizontal="left", vertical="center")

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output
