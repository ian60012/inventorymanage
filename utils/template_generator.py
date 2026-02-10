"""
Excel模板生成工具 - 生成导入模板文件
"""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from io import BytesIO

def generate_import_template():
    """
    生成导入模板Excel文件
    
    Returns:
        BytesIO: Excel文件的字节流
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "盘点模板"
    
    # 设置列宽
    column_widths = {
        'A': 15,  # 区域
        'B': 20,  # 物料编码
        'C': 30,  # 物料名称
        'D': 15,  # 规格
        'E': 15,  # 箱规
        'F': 15,  # 账面箱数
        'G': 15,  # 账面包数
    }
    
    for col, width in column_widths.items():
        ws.column_dimensions[col].width = width
    
    # 表头样式
    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_alignment = Alignment(horizontal="center", vertical="center")
    
    # 数据样式
    data_alignment = Alignment(horizontal="left", vertical="center")
    
    # 写入表头
    headers = [
        ("区域", "库区名称，如：A区、B区等"),
        ("物料编码", "必填：产品的唯一编码"),
        ("物料名称", "必填：产品名称"),
        ("规格", "可选：产品规格，如：500ml"),
        ("箱规", "可选：包装信息，如：10包/箱"),
        ("账面箱数", "可选：账面箱数（创建计划时使用）"),
        ("账面包数", "可选：账面包数（创建计划时使用）"),
    ]
    
    for col_idx, (header, note) in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.value = header
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
    
    # 添加示例数据行
    example_data = [
        ["A区", "SKU001", "苹果汁", "500ml", "10包/箱", 100, 50],
        ["A区", "SKU002", "橙汁", "500ml", "12包/箱", 80, 40],
        ["B区", "SKU001", "苹果汁", "500ml", "10包/箱", 50, 25],
    ]
    
    for row_idx, row_data in enumerate(example_data, start=2):
        for col_idx, value in enumerate(row_data, start=1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.value = value
            cell.alignment = data_alignment
    
    # 添加说明行
    note_row = 5
    ws.merge_cells(f'A{note_row}:G{note_row}')
    note_cell = ws.cell(row=note_row, column=1)
    note_cell.value = "说明：1. 物料编码和物料名称为必填项；2. 系统会根据物料编码、名称、规格、箱规自动去重；3. 可以删除示例数据后填入实际数据"
    note_cell.font = Font(size=10, italic=True, color="666666")
    note_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[note_row].height = 40
    
    # 保存到BytesIO
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    
    # 确保文件指针在开头
    return output

