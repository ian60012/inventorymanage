"""
原材料 Excel 匯入工具 — 從 Excel 批量匯入 RawItem
"""
from openpyxl import load_workbook
from extensions import db
from models import RawItem, RawItemInventory, AuditLog
from datetime import datetime
import json

# 列名映射（支援中英文表頭）
RAW_COLUMN_MAPPING = {
    'item_code': ['Item Code', '物料编码', 'item_code', '物料編碼'],
    'name': ['Name', '物料名称', '产品名称', 'name', '物料名稱', '名稱'],
    'spec': ['Spec', '规格', 'spec', 'Specification', '規格'],
    'unit': ['Unit', '单位', '计量单位', 'unit', '單位', '計量單位'],
    'safety_stock': ['Safety Stock', '安全库存', 'safety_stock', '安全庫存'],
    'max_daily_usage': ['Max Daily Usage', '最大日用量', 'max_daily_usage'],
    'avg_daily_usage': ['Avg Daily Usage', '平均日用量', 'avg_daily_usage'],
    'max_lead_time_days': ['Max Lead Time Days', '最大提前期', 'max_lead_time_days'],
    'avg_lead_time_days': ['Avg Lead Time Days', '平均提前期', 'avg_lead_time_days'],
}


def _find_column_index(header_row, possible_names):
    """在表頭行中查找列索引（忽略大小寫匹配）"""
    for idx, cell_value in enumerate(header_row):
        if cell_value is None:
            continue
        cleaned_value = str(cell_value).strip()
        for possible_name in possible_names:
            cleaned_possible = str(possible_name).strip()
            if cleaned_value == cleaned_possible or cleaned_value.lower() == cleaned_possible.lower():
                return idx
    return None


def parse_raw_excel(file_path):
    """
    解析原材料 Excel 檔案，回傳數據行列表。
    每行是一個 dict，key 為 RAW_COLUMN_MAPPING 的 field name。
    """
    wb = load_workbook(file_path, data_only=True)
    ws = wb.active

    # 搜尋前 20 行找表頭
    header_row_idx = None
    max_search_rows = 20

    for idx, row in enumerate(ws.iter_rows(values_only=True, max_row=max_search_rows), 1):
        row_values = [str(cell).strip() if cell is not None else '' for cell in row]
        for col_name in RAW_COLUMN_MAPPING['item_code']:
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
        first_row_values = []
        if ws.max_row and ws.max_row > 0:
            first_row = list(ws.iter_rows(max_row=1, values_only=True))[0]
            first_row_values = [str(cell).strip() if cell is not None else '' for cell in first_row]
        raise ValueError(
            f"無法找到表頭行（包含物料編碼列）。\n"
            f"期望的列名：{', '.join(RAW_COLUMN_MAPPING['item_code'])}\n"
            f"第一行的列名：{', '.join(first_row_values[:10])}"
        )

    # 讀取表頭
    header_row_raw = list(ws.iter_rows(min_row=header_row_idx, max_row=header_row_idx, values_only=True))[0]
    header_row = [str(cell).strip() if cell is not None else '' for cell in header_row_raw]

    # 找各列索引
    col_indices = {}
    for field, possible_names in RAW_COLUMN_MAPPING.items():
        idx = _find_column_index(header_row, possible_names)
        if idx is not None:
            col_indices[field] = idx

    if 'item_code' not in col_indices:
        available_headers = ', '.join([f"'{h}'" for h in header_row if h])
        raise ValueError(
            f"無法找到物料編碼列。\n"
            f"期望的列名：{', '.join(RAW_COLUMN_MAPPING['item_code'])}\n"
            f"實際找到的列名：{available_headers}"
        )

    # 讀取數據行
    detail_rows = []
    for row in ws.iter_rows(min_row=header_row_idx + 1, values_only=True):
        row_dict = {}
        for field, col_idx in col_indices.items():
            value = row[col_idx] if col_idx < len(row) else None
            if value is not None:
                if isinstance(value, (int, float)):
                    row_dict[field] = value
                else:
                    row_dict[field] = str(value).strip()
            else:
                row_dict[field] = None

        item_code_val = row_dict.get('item_code')
        if item_code_val:
            # 跳過說明行（item_code 超過 50 字元視為說明文字）
            if isinstance(item_code_val, str) and len(item_code_val) > 50:
                continue
            detail_rows.append(row_dict)

    return detail_rows


def import_raw_items_from_excel(file_path):
    """
    從 Excel 檔案批量匯入原材料。
    已存在的 item_code → 更新；不存在 → 新建 RawItem + RawItemInventory。

    Returns:
        dict: {'items_created', 'items_updated', 'raw_rows_scanned', 'unique_items'}
    """
    detail_rows = parse_raw_excel(file_path)

    # 以 item_code 去重
    unique_items = {}
    for row in detail_rows:
        item_code = str(row.get('item_code', '')).strip()
        if not item_code:
            continue
        # 後出現的行覆蓋先前的（保留最後一次出現的數據）
        unique_items[item_code] = row

    items_created = 0
    items_updated = 0

    for item_code, row_data in unique_items.items():
        name = str(row_data.get('name', '')).strip()
        spec = str(row_data.get('spec', '')).strip() or None
        unit = str(row_data.get('unit', '')).strip() or 'kg'
        safety_stock_raw = row_data.get('safety_stock')
        safety_stock = None
        if safety_stock_raw is not None:
            try:
                safety_stock = float(safety_stock_raw)
            except (ValueError, TypeError):
                safety_stock = None

        # 安全库存计算参数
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

        max_daily_usage = _parse_float(row_data.get('max_daily_usage'))
        avg_daily_usage = _parse_float(row_data.get('avg_daily_usage'))
        max_lead_time_days = _parse_int(row_data.get('max_lead_time_days'))
        avg_lead_time_days = _parse_int(row_data.get('avg_lead_time_days'))

        existing = RawItem.query.filter_by(item_code=item_code).first()
        if existing:
            if name:
                existing.name = name
            if spec is not None:
                existing.spec = spec
            if unit:
                existing.unit = unit
            if safety_stock is not None:
                existing.safety_stock = safety_stock
            if max_daily_usage is not None:
                existing.max_daily_usage = max_daily_usage
            if avg_daily_usage is not None:
                existing.avg_daily_usage = avg_daily_usage
            if max_lead_time_days is not None:
                existing.max_lead_time_days = max_lead_time_days
            if avg_lead_time_days is not None:
                existing.avg_lead_time_days = avg_lead_time_days
            existing.updated_at = datetime.utcnow()
            items_updated += 1
        else:
            if not name:
                name = item_code  # fallback: 用編碼當名稱
            new_item = RawItem(
                item_code=item_code,
                name=name,
                spec=spec,
                unit=unit,
                safety_stock=safety_stock,
                max_daily_usage=max_daily_usage,
                avg_daily_usage=avg_daily_usage,
                max_lead_time_days=max_lead_time_days,
                avg_lead_time_days=avg_lead_time_days,
            )
            db.session.add(new_item)
            db.session.flush()
            db.session.add(RawItemInventory(item_id=new_item.id, quantity=0))
            items_created += 1

    db.session.commit()

    # 審計日誌
    audit_details = {
        'filename': file_path,
        'items_created': items_created,
        'items_updated': items_updated,
        'raw_rows_scanned': len(detail_rows),
        'unique_items': len(unique_items),
    }
    audit_log = AuditLog(
        action='import_raw_materials_excel',
        details=json.dumps(audit_details, ensure_ascii=False),
    )
    db.session.add(audit_log)
    db.session.commit()

    return {
        'items_created': items_created,
        'items_updated': items_updated,
        'raw_rows_scanned': len(detail_rows),
        'unique_items': len(unique_items),
    }
