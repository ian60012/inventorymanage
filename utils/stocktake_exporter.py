"""
盘点计划导出工具 - 将盘点计划导出为Excel文件
"""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from io import BytesIO
from datetime import datetime
from utils.timezone_utils import format_datetime_melbourne

def export_stocktake_to_excel(plan, lines):
    """
    导出盘点计划为Excel文件
    
    Args:
        plan: StocktakePlan对象
        lines: StocktakeLine列表
    
    Returns:
        BytesIO: Excel文件的字节流
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "盘点报告"
    
    # 设置列宽
    column_widths = {
        'A': 15,  # 位置
        'B': 20,  # 物料编码
        'C': 30,  # 物料名称
        'D': 15,  # 规格
        'E': 15,  # 箱规
        'F': 12,  # 账面箱数
        'G': 12,  # 账面包数
        'H': 12,  # 盘点箱数
        'I': 12,  # 盘面包数
        'J': 15,  # 差异箱数
        'K': 15,  # 差异包数
        'L': 30,  # 备注
    }
    
    for col, width in column_widths.items():
        ws.column_dimensions[col].width = width
    
    # 样式定义
    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    
    title_font = Font(bold=True, size=14)
    label_font = Font(bold=True, size=10)
    data_font = Font(size=10)
    
    data_alignment = Alignment(horizontal="left", vertical="center")
    number_alignment = Alignment(horizontal="right", vertical="center")
    center_alignment = Alignment(horizontal="center", vertical="center")
    
    border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )
    
    # 状态映射
    status_map = {
        'draft': '草稿',
        'counting': '盘点中',
        'reviewing': '审核中',
        'completed': '已完成'
    }
    
    current_row = 1
    
    # 1. 写入计划信息
    ws.merge_cells(f'A{current_row}:L{current_row}')
    title_cell = ws.cell(row=current_row, column=1)
    title_cell.value = f"盘点计划：{plan.name}"
    title_cell.font = title_font
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    current_row += 1
    
    # 计划详情
    info_rows = [
        ("状态", status_map.get(plan.status, plan.status)),
        ("基准日期", plan.base_date.strftime('%Y-%m-%d') if plan.base_date else '-'),
        ("盘点范围", plan.scope_text or '-'),
        ("盘点位置说明", plan.locations_text or '-'),
        ("创建时间", format_datetime_melbourne(plan.created_at)),
        ("更新时间", format_datetime_melbourne(plan.updated_at) if plan.updated_at else '-'),
    ]
    
    for label, value in info_rows:
        ws.merge_cells(f'A{current_row}:B{current_row}')
        label_cell = ws.cell(row=current_row, column=1)
        label_cell.value = label + "："
        label_cell.font = label_font
        label_cell.alignment = Alignment(horizontal="right", vertical="center")
        
        ws.merge_cells(f'C{current_row}:L{current_row}')
        value_cell = ws.cell(row=current_row, column=3)
        value_cell.value = value
        value_cell.font = data_font
        value_cell.alignment = Alignment(horizontal="left", vertical="center")
        current_row += 1
    
    current_row += 1  # 空行
    
    # 2. 写入表头
    headers = [
        "库区", "物料编码", "物料名称", "规格", "箱规",
        "账面箱数", "账面包数", "盘点箱数", "盘面包数",
        "差异箱数", "差异包数", "备注"
    ]
    
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=current_row, column=col_idx)
        cell.value = header
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
        cell.border = border
    
    current_row += 1
    
    # 3. 写入数据行
    for line in lines:
        # 计算差异
        counted_case = line.counted_qty_case if line.counted_qty_case is not None else 0
        counted_inner = line.counted_qty_inner if line.counted_qty_inner is not None else 0
        diff_case = counted_case - line.book_qty_case
        diff_inner = counted_inner - line.book_qty_inner
        
        row_data = [
            line.location.name,
            line.item.item_code,
            line.item.name,
            line.item.spec or '-',
            line.item.pack_info or '-',
            line.book_qty_case,
            line.book_qty_inner,
            counted_case if line.counted_qty_case is not None else '-',
            counted_inner if line.counted_qty_inner is not None else '-',
            diff_case,
            diff_inner,
            line.notes or '-'
        ]
        
        for col_idx, value in enumerate(row_data, start=1):
            cell = ws.cell(row=current_row, column=col_idx)
            cell.value = value
            cell.font = data_font
            cell.border = border
            
            # 数字列右对齐
            if col_idx in [6, 7, 8, 9, 10, 11]:
                cell.alignment = number_alignment
            else:
                cell.alignment = data_alignment
            
            # 差异列颜色标记
            if col_idx == 10:  # 差异箱数
                if diff_case > 0:
                    cell.fill = PatternFill(start_color="d4edda", end_color="d4edda", fill_type="solid")
                elif diff_case < 0:
                    cell.fill = PatternFill(start_color="f8d7da", end_color="f8d7da", fill_type="solid")
            
            if col_idx == 11:  # 差异包数
                if diff_inner > 0:
                    cell.fill = PatternFill(start_color="d4edda", end_color="d4edda", fill_type="solid")
                elif diff_inner < 0:
                    cell.fill = PatternFill(start_color="f8d7da", end_color="f8d7da", fill_type="solid")
        
        current_row += 1
    
    # 4. 添加统计信息
    current_row += 1
    ws.merge_cells(f'A{current_row}:L{current_row}')
    summary_cell = ws.cell(row=current_row, column=1)
    summary_cell.value = "统计信息"
    summary_cell.font = title_font
    summary_cell.alignment = Alignment(horizontal="left", vertical="center")
    current_row += 1
    
    # 统计已盘点行数
    counted_lines = sum(1 for line in lines if line.counted_qty_case is not None or line.counted_qty_inner is not None)
    total_lines = len(lines)
    
    stats = [
        ("总盘点行数", total_lines),
        ("已盘点行数", counted_lines),
        ("未盘点行数", total_lines - counted_lines),
    ]
    
    for label, value in stats:
        ws.merge_cells(f'A{current_row}:B{current_row}')
        label_cell = ws.cell(row=current_row, column=1)
        label_cell.value = label + "："
        label_cell.font = label_font
        label_cell.alignment = Alignment(horizontal="right", vertical="center")
        
        value_cell = ws.cell(row=current_row, column=3)
        value_cell.value = value
        value_cell.font = data_font
        value_cell.alignment = number_alignment
        current_row += 1
    
    # 保存到BytesIO
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    
    return output

