"""
Excel导入工具 - 从盘点模板Excel文件导入产品列表
"""
from openpyxl import load_workbook
from extensions import db
from models import Item, ItemInventory, Location, StocktakePlan, StocktakeLine, AuditLog
from datetime import datetime
import json

# 列名映射配置（支持中英文表头，与 product_import_template.xlsx 英文列名一致）
COLUMN_MAPPING = {
    'location': ['Zone', '区域', '库区', 'location', 'Location'],
    'item_code': ['Item Code', '物料编码', 'item_code'],
    'name': ['Product Name', '物料名称', 'name', 'Name', '产品名称'],
    'spec': ['Spec', '规格', 'spec', 'Specification'],
    'pack_info': ['Pack Info', '单位', '箱规', 'pack_info', '单位/箱规'],
    'book_qty_case': ['Book Qty Case', '账面箱数', '账面数量_箱', 'book_qty_case'],
    'book_qty_inner': ['Book Qty Inner', '账面包数', '账面数量_包', 'book_qty_inner'],
    'max_daily_usage': ['Max Daily Usage', '最大日用量', 'max_daily_usage'],
    'avg_daily_usage': ['Avg Daily Usage', '平均日用量', 'avg_daily_usage'],
    'max_lead_time_days': ['Max Lead Time Days', '最大提前期', 'max_lead_time_days'],
    'avg_lead_time_days': ['Avg Lead Time Days', '平均提前期', 'avg_lead_time_days'],
    'packs_per_case': ['Packs Per Case', '每箱包数', 'packs_per_case'],
}

def find_column_index(header_row, possible_names):
    """在表头行中查找列索引（支持模糊匹配）"""
    for idx, cell_value in enumerate(header_row):
        if cell_value is None:
            continue
        # 清理单元格值：去除空格、换行符等
        cleaned_value = str(cell_value).strip()
        # 检查是否完全匹配或包含在可能的名字列表中
        for possible_name in possible_names:
            cleaned_possible = str(possible_name).strip()
            # 完全匹配或忽略大小写匹配
            if cleaned_value == cleaned_possible or cleaned_value.lower() == cleaned_possible.lower():
                return idx
    return None

def parse_excel_file(file_path):
    """
    解析Excel文件，返回详情表格数据
    
    返回: (header_info, detail_rows)
    - header_info: 字典，包含计划信息
    - detail_rows: 列表，每个元素是一个字典，包含一行详情数据
    """
    wb = load_workbook(file_path, data_only=True)
    ws = wb.active
    
    # 调试信息：记录工作表名称和行数
    print(f"[调试] 正在解析文件: {file_path}")
    print(f"[调试] 工作表名称: {ws.title}, 总行数: {ws.max_row}, 总列数: {ws.max_column}")
    
    # 查找详情表格的起始行（通常表头包含中文列名）
    # 搜索前20行（通常表头不会太靠后）
    header_row_idx = None
    max_search_rows = 20
    
    for idx, row in enumerate(ws.iter_rows(values_only=True, max_row=max_search_rows), 1):
        # 清理行值
        row_values = []
        for cell in row:
            if cell is None:
                row_values.append('')
            else:
                cleaned = str(cell).strip()
                row_values.append(cleaned)
        
        # 检查是否包含物料编码列（支持模糊匹配）
        for col_name in COLUMN_MAPPING['item_code']:
            cleaned_col = str(col_name).strip()
            for row_val in row_values:
                if row_val == cleaned_col or row_val.lower() == cleaned_col.lower():
                    header_row_idx = idx
                    break
            if header_row_idx:
                break
        if header_row_idx:
            break
    
    if header_row_idx is None:
        # 提供更详细的错误信息
        first_row_values = []
        if ws.max_row > 0:
            first_row = list(ws.iter_rows(max_row=1, values_only=True))[0]
            first_row_values = [str(cell).strip() if cell is not None else '' for cell in first_row]
        raise ValueError(
            f"无法找到详情表格的表头行（包含物料编码列）。\n"
            f"期望的列名：{', '.join(COLUMN_MAPPING['item_code'])}\n"
            f"第一行的列名：{', '.join(first_row_values[:10])}"
        )
    
    # 读取表头（使用iter_rows获取指定行）
    header_row_raw = list(ws.iter_rows(min_row=header_row_idx, max_row=header_row_idx, values_only=True))[0]
    header_row = []
    for cell_value in header_row_raw:
        if cell_value is None:
            header_row.append('')
        else:
            header_row.append(str(cell_value).strip())
    
    # 找到各列的索引
    col_indices = {}
    for field, possible_names in COLUMN_MAPPING.items():
        idx = find_column_index(header_row, possible_names)
        if idx is not None:
            col_indices[field] = idx
            print(f"[调试] 找到列 '{field}' 在第 {idx + 1} 列 (索引 {idx}): '{header_row[idx]}'")
    
    if 'item_code' not in col_indices:
        # 提供详细的调试信息
        available_headers = ', '.join([f"'{h}'" for h in header_row if h])
        print(f"[调试] 表头行（第 {header_row_idx} 行）的所有列名: {available_headers}")
        raise ValueError(
            f"无法找到物料编码列。\n"
            f"期望的列名：{', '.join(COLUMN_MAPPING['item_code'])}\n"
            f"实际找到的列名：{available_headers}\n"
            f"请确保Excel文件的第一行（或表头行）包含'物料编码'列。"
        )
    
    print(f"[调试] 成功识别表头，开始读取数据行...")
    
    # 读取详情行
    detail_rows = []
    for row in ws.iter_rows(min_row=header_row_idx + 1, values_only=True):
        row_dict = {}
        for field, col_idx in col_indices.items():
            value = row[col_idx] if col_idx < len(row) else None
            if value is not None:
                # 清理数据
                if isinstance(value, (int, float)):
                    row_dict[field] = value
                else:
                    row_dict[field] = str(value).strip()
            else:
                row_dict[field] = None
        
        # 只添加有物料编码的行
        if row_dict.get('item_code'):
            detail_rows.append(row_dict)
    
    # 提取表头信息（可选）
    header_info = {}
    # 可以在这里添加提取计划名称、日期等信息的逻辑
    
    return header_info, detail_rows

def import_items_from_excel(file_path, create_plan=False):
    """
    从Excel文件导入产品列表到Item表
    
    Args:
        file_path: Excel文件路径
        create_plan: 是否同时创建初始盘点计划
    
    Returns:
        dict: 包含导入统计信息
    """
    header_info, detail_rows = parse_excel_file(file_path)
    
    # 去重：基于 item_code, name, spec, pack_info 的组合
    unique_items = {}
    locations_seen = set()
    
    for row in detail_rows:
        item_code = row.get('item_code')
        if not item_code:
            continue
        
        # 构建唯一键
        unique_key = (
            str(item_code).strip(),
            str(row.get('name', '')).strip(),
            str(row.get('spec', '')).strip(),
            str(row.get('pack_info', '')).strip()
        )
        
        if unique_key not in unique_items:
            unique_items[unique_key] = {
                'item_code': unique_key[0],
                'name': unique_key[1],
                'spec': unique_key[2],
                'pack_info': unique_key[3],
                'max_daily_usage': row.get('max_daily_usage'),
                'avg_daily_usage': row.get('avg_daily_usage'),
                'max_lead_time_days': row.get('max_lead_time_days'),
                'avg_lead_time_days': row.get('avg_lead_time_days'),
                'packs_per_case': row.get('packs_per_case'),
            }
        else:
            # 后出现的行覆盖安全库存参数（如有值）
            for fld in ('max_daily_usage', 'avg_daily_usage', 'max_lead_time_days',
                        'avg_lead_time_days', 'packs_per_case'):
                val = row.get(fld)
                if val is not None:
                    unique_items[unique_key][fld] = val

        # 收集位置信息
        location_name = row.get('location')
        if location_name:
            locations_seen.add(str(location_name).strip())
    
    # 导入或更新Item记录
    items_created = 0
    items_updated = 0
    
    def _parse_float(val):
        if val is None:
            return None
        try:
            return float(val)
        except (ValueError, TypeError):
            return None

    def _parse_int(val):
        if val is None:
            return None
        try:
            return int(float(val))
        except (ValueError, TypeError):
            return None

    for unique_key, item_data in unique_items.items():
        item_code = item_data['item_code']
        existing_item = Item.query.filter_by(item_code=item_code).first()

        # 解析安全库存计算参数
        max_du = _parse_float(item_data.get('max_daily_usage'))
        avg_du = _parse_float(item_data.get('avg_daily_usage'))
        max_lt = _parse_int(item_data.get('max_lead_time_days'))
        avg_lt = _parse_int(item_data.get('avg_lead_time_days'))
        ppc = _parse_int(item_data.get('packs_per_case'))

        if existing_item:
            # 更新现有记录
            existing_item.name = item_data['name']
            existing_item.spec = item_data['spec']
            existing_item.pack_info = item_data['pack_info']
            if max_du is not None:
                existing_item.max_daily_usage = max_du
            if avg_du is not None:
                existing_item.avg_daily_usage = avg_du
            if max_lt is not None:
                existing_item.max_lead_time_days = max_lt
            if avg_lt is not None:
                existing_item.avg_lead_time_days = avg_lt
            if ppc is not None:
                existing_item.packs_per_case = ppc
            existing_item.updated_at = datetime.utcnow()
            items_updated += 1
        else:
            # 创建新记录
            new_item = Item(
                item_code=item_code,
                name=item_data['name'],
                spec=item_data['spec'],
                pack_info=item_data['pack_info'],
                base_unit='pack',
                max_daily_usage=max_du,
                avg_daily_usage=avg_du,
                max_lead_time_days=max_lt,
                avg_lead_time_days=avg_lt,
                packs_per_case=ppc if ppc is not None else 1,
            )
            db.session.add(new_item)
            db.session.flush()
            db.session.add(ItemInventory(item_id=new_item.id, book_qty_case=0, book_qty_inner=0))
            items_created += 1
    
    # 创建或更新Location记录
    locations_created = 0
    for loc_name in locations_seen:
        if not loc_name:
            continue
        existing_loc = Location.query.filter_by(name=loc_name).first()
        if not existing_loc:
            new_loc = Location(name=loc_name)
            db.session.add(new_loc)
            locations_created += 1
    
    db.session.commit()
    
    # 创建审计日志
    audit_details = {
        'filename': file_path,
        'items_created': items_created,
        'items_updated': items_updated,
        'locations_created': locations_created,
        'raw_rows_scanned': len(detail_rows),
        'unique_items': len(unique_items)
    }
    
    audit_log = AuditLog(
        action='import_initial_excel',
        details=json.dumps(audit_details, ensure_ascii=False)
    )
    db.session.add(audit_log)
    db.session.commit()
    
    result = {
        'items_created': items_created,
        'items_updated': items_updated,
        'locations_created': locations_created,
        'raw_rows_scanned': len(detail_rows),
        'unique_items': len(unique_items)
    }
    
    # 可选：创建初始盘点计划
    if create_plan:
        plan_result = create_initial_plan_from_excel(file_path, header_info, detail_rows)
        result['plan_created'] = plan_result.get('plan_id')
        result['plan_lines_created'] = plan_result.get('lines_created', 0)
    
    return result

def create_initial_plan_from_excel(file_path, header_info, detail_rows):
    """
    从Excel数据创建初始盘点计划
    """
    # 创建计划
    plan = StocktakePlan(
        name=f"初始盘点计划（从Excel导入）",
        scope_text="从Excel文件导入的初始盘点",
        base_date=datetime.utcnow().date(),
        status='reviewing'
    )
    db.session.add(plan)
    db.session.flush()  # 获取plan.id
    
    lines_created = 0
    
    # 为每个详情行创建StocktakeLine
    for row in detail_rows:
        item_code = row.get('item_code')
        location_name = row.get('location')
        
        if not item_code or not location_name:
            continue
        
        # 查找Item
        item = Item.query.filter_by(item_code=str(item_code).strip()).first()
        if not item:
            continue
        
        # 查找或创建Location
        location = Location.query.filter_by(name=str(location_name).strip()).first()
        if not location:
            location = Location(name=str(location_name).strip())
            db.session.add(location)
            db.session.flush()
        
        # 创建StocktakeLine
        line = StocktakeLine(
            plan_id=plan.id,
            item_id=item.id,
            location_id=location.id,
            book_qty_case=int(row.get('book_qty_case', 0)) if row.get('book_qty_case') else 0,
            book_qty_inner=int(row.get('book_qty_inner', 0)) if row.get('book_qty_inner') else 0,
            counted_qty_case=0,
            counted_qty_inner=0,
        )
        db.session.add(line)
        lines_created += 1
    
    db.session.commit()
    
    return {
        'plan_id': plan.id,
        'lines_created': lines_created
    }

def import_initial_stocktake(file_path, create_plan=False):
    """
    导入初始盘点数据（首次启动时调用）
    """
    return import_items_from_excel(file_path, create_plan=create_plan)

