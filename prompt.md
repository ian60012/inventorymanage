## Initial Product List (Item Master) from the Existing Stocktake Excel

Before the system is used for new stocktakes, we want to **build an initial product list (Item master) from the existing Excel stocktake sheet**.

This product list is the authoritative list of SKUs in the system.  
All future stocktake plans will select items from this Item master.

### 0. First-run behavior

- On first startup, if the `Item` table is empty:
  - Automatically look for a file like `data/盘点模板.xlsx`.
  - If the file exists:
    1. Parse the stocktake detail table.
    2. Build a **distinct product list** (unique items) from this sheet.
    3. Insert all these items into the `Item` table.
    4. Optionally also create an initial `StocktakePlan` from the same data.
  - If the file does not exist, just start with an empty Item master (Admin can import later via the UI).

- Also provide an Admin-only menu entry to manually trigger this import at any time.

### 1. Build a distinct product list (Item master) from Excel

We have an existing Chinese Excel stocktake sheet (e.g. `盘点模板.xlsx`) which contains:

- A header section (plan info, checklist)
- A detail table where each row is one SKU line used for stocktake

We need to **scan all detail rows and build a unique Item list**, by deduplicating on SKU fields such as:

- 物料编码 (item_code)
- 物料名称 (name)
- 规格 (spec)
- 单位/箱规 (pack_info)

Implementation requirements:

1. Admin-only "Initial Import from Excel" page:
   - URL example: `/admin/import_initial_stocktake`
   - Upload a `.xlsx` file in UTF-8-compatible encoding.

2. When the file is uploaded and the Admin confirms:
   - Use `openpyxl` or `pandas` to read the Excel file.
   - Handle Simplified Chinese column names (UTF-8).
   - Locate the **detail table** and read columns such as (names may vary slightly, but conceptually):
     - `"区域"` / `"库区"` → location name
     - `"物料编码"` → item_code
     - `"物料名称"` → name
     - `"规格"` → spec
     - `"单位"` / `"箱规"` → pack_info (e.g. `"10包/箱"`)
     - Book quantities columns if present (账面箱数、账面包数 etc.)

3. For each **distinct combination** of item attributes:
   - Create (or update) an `Item` record:
     - `item_code`
     - `name`
     - `spec`
     - `pack_info`
     - `base_unit` (e.g. `"pack"` as default)
   - Deduplicate so that the final Item table is a clean product list without duplicates.

4. After import, expose this as an **"Existing Product List"** page:
   - Admin and Manager can view this list (with Chinese labels such as: 物料名称, 规格, 箱规, 基础单位).
   - Admin can edit or deactivate items from this list.
   - All future stocktake plans **must choose items from this Item master** instead of creating ad-hoc SKUs.

5. Log the import:
   - Create an `AuditLog` entry:
     - `action = "import_initial_excel"`
     - `details` should include:
       - filename
       - number of unique items created/updated
       - number of raw rows scanned

### 2. Optional: create an initial StocktakePlan from the same Excel

After the Item master is built, the system may also:

- Create an initial `StocktakePlan` using header information from the Excel file:
  - `name` — e.g., "Initial stocktake imported from Excel"
  - `scope_text`, `locations_text`, `base_date`, checklist booleans
- For each detail row:
  - Map the location name to a `Location` (create if needed).
  - Map the item_code/name/spec to an existing `Item` (from the new Item master).
  - Create `StocktakeLine` records with:
    - `book_qty_case` / `book_qty_inner` from Excel (if those columns exist).
    - `counted_qty_*` initially null or equal to book quantities (depending on design).
- Set status of this plan to `"reviewing"` or `"counting"` (either is OK).
- Log this as part of the same `AuditLog` or an additional entry.

### 3. UTF-8 and Chinese column handling

- Ensure reading the Excel file correctly handles Simplified Chinese characters.
- When mapping columns, use Chinese header names where appropriate, e.g.:
  - `"区域"`, `"库区"`, `"物料编码"`, `"物料名称"`, `"规格"`, `"单位"`, `"箱规"`, `"账面数量_箱"`, `"账面数量_包"`.
- Keep the header-to-field mapping in one centralized place in the code so it is easy to adjust if the Excel format changes.
