# Excel 导入格式说明

## 文件要求

- 文件格式：`.xlsx` (Excel 2007+)
- 编码：UTF-8 兼容
- 下载模板：管理员后台「下载导入模板」得到 **product_import_template.xlsx**（英文文件名）
- 首次启动：可将模板放入 `data/product_import_template.xlsx` 自动导入，或通过管理员界面上传

## 表格结构

Excel 应包含一个表头行，列名支持**英文或中文**（以下任一种均可识别）：

### 必需列

| 英文列名 | 中文列名 | 字段名 | 说明 | 示例 |
|----------|----------|--------|------|------|
| Item Code | 物料编码 | item_code | **必填**，产品唯一编码 | SKU001 |
| Product Name | 物料名称 | name | **必填**，产品名称 | 苹果汁 |

### 可选列

| 英文列名 | 中文列名 | 字段名 | 说明 | 示例 |
|----------|----------|--------|------|------|
| Zone | 区域 / 库区 | location | 库区名称（创建计划时使用） | HQ Freezer |
| Spec | 规格 | spec | 产品规格 | 500ml |
| Pack Info | 单位 / 箱规 | pack_info | 包装信息 | 10/case |
| Book Qty Case | 账面箱数 | book_qty_case | 账面箱数 | 100 |
| Book Qty Inner | 账面包数 | book_qty_inner | 账面包数 | 50 |

## 标准模板结构（product_import_template.xlsx）

- 工作表名称：**Product List**
- 第 1 行：英文表头（Zone, Item Code, Product Name, Spec, Pack Info, Book Qty Case, Book Qty Inner）
- 第 2 行起：数据行；底部为说明行

```
| Zone       | Item Code | Product Name | Spec  | Pack Info | Book Qty Case | Book Qty Inner |
|------------|-----------|--------------|-------|-----------|---------------|----------------|
| HQ Freezer | SKU001    | Apple Juice  | 500ml | 10/case   | 100           | 50             |
| HQ Freezer | SKU002    | Orange Juice | 500ml | 12/case   | 80            | 40             |
```

## 去重规则

系统会根据以下字段组合进行去重，创建唯一的产品记录：

- `item_code` (物料编码)
- `name` (物料名称)
- `spec` (规格)
- `pack_info` (箱规)

如果多条记录具有相同的上述字段组合，只会创建一个Item记录。

## 导入流程

1. 系统扫描Excel文件，找到包含"物料编码"列的表头行
2. 读取表头行以下的所有数据行
3. 根据去重规则创建唯一的产品列表
4. 将产品插入或更新到Item表
5. 如果勾选"创建初始盘点计划"，则同时创建StocktakePlan和StocktakeLine记录

## 列名映射配置

如果您的Excel文件使用不同的列名，可以在 `utils/excel_importer.py` 中的 `COLUMN_MAPPING` 字典中添加新的列名映射。

例如，如果您的文件使用"产品编码"而不是"物料编码"，可以这样修改：

```python
COLUMN_MAPPING = {
    'item_code': ['物料编码', 'item_code', 'Item Code', '产品编码'],  # 添加新列名
    # ...
}
```

## 注意事项

1. 表头行必须包含"物料编码"列，否则导入会失败
2. 空行会被自动跳过
3. 如果物料编码为空，该行会被忽略
4. 数值列（如账面数量）如果为空，会被设置为0
5. 系统会自动创建不存在的Location记录

