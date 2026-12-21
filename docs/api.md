# 库存管理系统 JSON API（v1）

所有接口前缀为 `/api/v1`。请求与响应均为 JSON。未登录、参数错误、资源不存在、冲突分别返回 `401` / `400` / `404` / `409`，不会跳转到 HTML 登录页。

认证方式：

1. 先调用 `POST /api/v1/auth/login`，服务端写入会话 Cookie。
2. 后续请求携带该 Cookie（浏览器或脚本的 cookie jar）。
3. 已登录的 Web 会话 Cookie 也可直接调用这些接口。

出入库单接口需要经理或管理员权限。

错误响应格式：

```json
{
  "error": {
    "code": "unauthorized",
    "message": "请先登录"
  }
}
```

常见 `code`：`unauthorized`、`forbidden`、`validation_error`、`insufficient_stock`、`not_found`、`already_posted`、`doc_no_conflict`。

## 认证

### `POST /api/v1/auth/login`

```json
{ "username": "your-username", "password": "your-password" }
```

成功 `200`：

```json
{ "user": { "id": 1, "username": "your-username", "role": "manager" } }
```

失败：缺字段 `400`，账号或密码错误 `401`。

### `POST /api/v1/auth/logout`

需已登录。成功 `{ "ok": true }`。

### `GET /api/v1/auth/me`

需已登录。返回当前用户。

## 成品出入库单

状态：`draft`（草稿，不改库存）或 `posted`（已过账）。省略 `status` 创建时默认为直接过账。

### `GET /api/v1/in-out-docs`

查询参数（均可选）：`status`、`doc_type`（`in`/`out`）、`doc_no`、`date_from`、`date_to`、`location_id`、`created_by_id`、`item_id`、`page`、`per_page`。

### `GET /api/v1/in-out-docs/<id>`

返回单据头与明细。不存在则 `404`。

### `POST /api/v1/in-out-docs`

入库示例（草稿）：

```json
{
  "doc_type": "in",
  "status": "draft",
  "location_id": 1,
  "doc_date": "2026-12-21",
  "invoice_number": "INV-1001",
  "lines": [
    { "item_id": 1, "qty_case": 2, "qty_inner": 0, "notes": "" }
  ]
}
```

出库须提供 `doc_no`。`status` 为 `posted` 或省略时立即过账并更新库存；库存不足返回 `400` / `insufficient_stock`。

### `PUT /api/v1/in-out-docs/<id>`

仅草稿可改。可更新 `location_id`、`doc_date`、`invoice_number`、出库 `doc_no`、`lines`。已过账返回 `409`。

### `DELETE /api/v1/in-out-docs/<id>`

仅草稿可删。已过账返回 `409`。

### `POST /api/v1/in-out-docs/<id>/post`

将草稿过账：执行与直接提交相同的库存校验和账面更新。已过账返回 `409`，不会重复扣账/入账。

## 原材料出入库单

路径前缀：`/api/v1/raw-in-out-docs`。列表、详情、创建、更新、删除、过账语义与成品相同。

创建入库须提供 `doc_no`（Invoice Number）。出库单号由系统生成。明细字段为 `item_id`、`quantity`、`notes`。

```json
{
  "doc_type": "in",
  "status": "draft",
  "doc_no": "RM-INV-88",
  "doc_date": "2026-12-21",
  "notes": "到货待确认",
  "lines": [
    { "item_id": 1, "quantity": 12.5, "notes": "" }
  ]
}
```

列表可选过滤：`status`、`doc_type`、`doc_no`、`date_from`、`date_to`、`page`、`per_page`。
