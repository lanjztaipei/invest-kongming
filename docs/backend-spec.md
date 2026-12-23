# Invest Kongming（孔明）後端現行規格（Buy-Only Percentage Grid）

> *The tactician against the odds. A modular decision-support engine for systematic active trading. (For the strategist on the side of time, see `invest-zhongda`)*
>
> **文件定位**：本文件為 `invest-kongming` 後端系統的**現行活規格（Single Source of Truth）**，隨策略公式與 API 變更同步維護。

---

## 1. 系統架構與全域規則

- **純函式核心**：`backend/app/core/` 僅含純函式與領域模型，不依賴 FastAPI、yfinance 或檔案 I/O；行情來源（`MarketDataFetcher`）、持久化（`HoldingsRepository`）與現在時間（`Clock`）皆透過 Protocol 介面注入。
- **百分比表示**：系統內部與 API 的比例／百分比一律以小數表示（例如 `2%` 表示為 `0.02`、`0.25%` 表示為 `0.0025`）。
- **數值運算**：一律使用 `Decimal`（`getcontext().prec = 40`、`DefaultContext.prec = 40`），禁止以 `float` 進行金融計算；外部浮點數（如 yfinance K 棒）皆透過 `Decimal(str(val))` 轉換並驗證為有限數值。
- **捨入規則**：一律採用銀行家捨入（`ROUND_HALF_EVEN`），僅在公式明確標示捨入處與 API 輸出時捨入，其餘中間計算保留 40 位全精度：
  - **價格與金額（`round_price`）**：小數第 2 位（`0.01`）。
  - **追蹤反彈緩衝 `trail_buffer_pct`（`round_trail_pct`）**：百分比小數第 2 位，即小數第 4 位（`0.0001`，因 IBKR 追蹤掛單僅能輸入至百分比兩位小數）；**讀入後立即捨入，後續所有用到 `trail_buffer_pct` 的公式均使用捨入後的值**；API 輸出仍以 6 位小數字串格式呈現（如 `"0.005000"`）以與其他比例欄位一致。
  - **其餘比例（`round_ratio`）**：小數第 6 位（`0.000001`）。
- **股數與層數取整（`floor_int`）**：所有無條件捨去（含 `⌊ln(1 − max_depth_pct) / ln(1 − grid_step_pct)⌋`、`initial_base_shares`、`buy_shares`）皆先以 `ROUND_HALF_EVEN` 量化至小數第 10 位（`0.0000000001`），再向下取整（`ROUND_FLOOR`）。
- **API 數值格式**：所有 `Decimal` 欄位一律輸出為字串，避免 JSON 浮點誤差。
- **統一錯誤格式**：HTTP 錯誤回應皆為 `{"code": "...", "message": "..."}`：
  - `422`：`VALIDATION_ERROR`
  - `404`：`NOT_FOUND`
  - `403`：`FORBIDDEN` / `DEMO_MODE_ONLY` / `DEMO_QUOTA_EXCEEDED`
  - `409`：`BASE_LOT_EXISTS` / `INVALID_ORDER_STATE` / `IDEMPOTENCY_CONFLICT`
  - `429`：`RATE_LIMITED`
  - `503`：`MARKET_DATA_UNAVAILABLE`（上游行情抓取失敗且無降級快照可用時）
- **策略警示格式**：`warnings: [{"code": "...", "message": "..."}]`（繁體中文）；同時命中多項時全數回傳，固定順序為 `NO_POSITION`、`BUDGET_EXHAUSTED`、`GRID_FULL`（任一命中時 `future_grid = []`）。
- **持久化、雙執行模式與環境設定**：
  - 使用 `pydantic-settings`（`BaseSettings`）自動載入環境變數與 `.env`（系統環境變數優先，專案根目錄附 `.env.example` 範本）；支援 `ENV`（`dev | prod`，預設 `dev`）、`APP_MODE`（`self_hosted | demo`，預設 `self_hosted`）、`LOG_LEVEL`（預設 `INFO`）、`DATABASE_URL`（PostgreSQL 連線字串，支援 `postgresql://`、`postgres://`、`postgresql+psycopg://` 與 Cloud SQL Unix Socket）、連線池參數（`DB_POOL_SIZE`、`DB_MAX_OVERFLOW`、`DB_POOL_TIMEOUT`、`DB_ECHO`）、Demo Session 與容量護欄參數、限流參數、`STATIC_DIR` 與 `CORS_ORIGINS`（`ENV=prod` 預設空清單不開跨站），並相容 `KONGMING_*` 前綴別名。
  - **純 PostgreSQL + SQLAlchemy 2.0 + Alembic**：標的策略設定與費率（`holdings`）、已成交持股明細與買入手續費（`holding_lots`）、全域參考行情快取（`atr_cache`）、Demo 訪客工作階段（`demo_sessions`）、人工審查獨立買單佇列（`orders`）與送單冪等鍵（`order_submissions`）皆以 SQLAlchemy 2.0 Typed ORM 搭配 PostgreSQL 原生 `NUMERIC` 儲存（零 `FLOAT`），結構演進一律由 `backend/alembic/` 版本化管理（`0001`～`0004`，`alembic upgrade head`）。
  - **Session 資料隔離與免登入 Demo**：`self_hosted` 模式固定使用 `session_id = "default"`；`demo` 模式透過同源 `HttpOnly Cookie`（`SameSite=Lax`、`prod` 啟用 `Secure`）為每位訪客建立獨立隔離空間（含 TTL 過期自動清理），首次造訪、Cookie 過期或資料庫查無時皆透明自動建立並預載 5 檔美股／ETF 範例持股（`AAPL`、`GOOGL`、`MSFT`、`NVDA`、`GLDM`，含直接百分比參數、預設券商費率與買入手續費），絕不回 `404`。
  - 應用啟動元件初始化（日誌層級、Windows 非 ASCII `CURL_CA_BUNDLE` 檢查、SQLAlchemy 連線池、`MarketDataProvider`、`SqlAlchemyDemoSessionManager` 與時鐘注入）與優雅關閉（`engine.dispose()`）統一透過 FastAPI `lifespan` 管理；`HoldingsRepository` 與 `BrokerAdapter` 皆為 Request-scoped `Depends` 依賴注入，不讓 ORM Model 或 SQL 洩漏至 Router 層。

---

## 2. 選用參考行情與 ATR 引擎（`MarketDataProvider`）

> 行情查詢與 `ATR14%` / `ATR50%` 僅作為**選用的唯讀參考資訊**（供前端檢視收盤價與參考波動率，並提供「依 ATR 一鍵帶入建議值」），與核心策略試算完全解耦；不呼叫行情端點亦可直接以手輸百分比完成完整試算。

1. **最新已收盤交易日（`get_latest_closed_session(now)`）**：
   - 使用 `exchange_calendars`（`XNYS`）以美東時間（`America/New_York`）判斷，要求傳入 timezone-aware `datetime`。
   - 維持 `session_close + 4 小時` 作為切點（一般交易日 **20:00 ET**，提前收盤日 **17:00 ET**），避免 Yahoo Finance 尾端收盤資料尚未穩定。
2. **快取（PostgreSQL `atr_cache` 資料表，全域共享）**：
   - 鍵為 `SYMBOL_YYYY-MM-DD`（代號轉大寫），值含 `symbol`、`trading_date`、`close`（`NUMERIC(20,2)`）、`atr_14_pct`（`NUMERIC(12,6)`）、`atr_50_pct`（`NUMERIC(12,6)`）、`fetched_at`。
   - 命中即回傳（`cache_hit = true`）；支援 `cache_only = true` 唯讀共享快取查詢（命中回傳快取資料，未命中回傳 `200` `null` 且不觸發上游抓取或 Demo 快照降級）。
3. **行情抓取、過濾與 Demo 降級保底（`YFinanceFetcher` + `DemoSnapshotFetcher` + `filter_closed_bars`）**：
   - 透過 `yfinance.Ticker(symbol).history(period="2y", auto_adjust=True)` 抓取近 2 年日線，禁止使用 `.info`；具備尾端日線 `NaN` 補救與 `filter_closed_bars`。
   - 查無資料回 `404 NOT_FOUND`；上游抓取失敗且無降級可用時回 `503 MARKET_DATA_UNAVAILABLE`；過濾後 K 棒少於 `51` 根回 `422 VALIDATION_ERROR`；資料延遲時附加 `STALE_MARKET_DATA` 且不寫入快取。
   - `APP_MODE=demo` 內建 5 檔範例標的歷史已收盤 OHLC 快照（`backend/app/providers/demo_ohlc_snapshots.json`），上游限流時自動降級並附加 `DEMO_SNAPSHOT_FALLBACK`，搭配全站上游冷卻（`MARKET_UPSTREAM_COOLDOWN_SECONDS`，預設 `180` 秒）與快取未命中專屬限流。
4. **Wilder ATR 計算（`compute_wilder_atr(bars, period)`）**：
   - 分別計算 `period = 14` 與 `period = 50` 的 Wilder ATR 與 `ATR% = 最新 ATR / 最新收盤價`（小數第 6 位 `ROUND_HALF_EVEN`）。

---

## 3. 策略核心（純接刀買入百分比網格 `StrategyEngine`）

### 3.1 輸入與驗證

- **輸入欄位**：
  - `symbol`：股票代號
  - `budget`：投入總預算
  - `initial_price`：初始建倉基準價（同時作為固定網格錨點 `anchor_price`）
  - `base_ratio`（預設 `0.30`）：初始底倉預算占比
  - `grid_step_pct`（預設 `0.02`）：單層接刀間隔百分比
  - `trail_buffer_pct`（預設 `0.005`）：追蹤反彈緩衝百分比（計算前先以 `round_trail_pct` 量化至 `0.0001`）
  - `stop_limit_slippage_pct`（預設 `0.002`）：止損限價滑點緩衝百分比
  - `max_depth_pct`（預設 `0.20`）：最大接刀深度上限百分比
  - `fee_preset`（預設 `"zero"`）：買入手續費範本（`zero | ibkr_tiered | ibkr_fixed | percentage | custom`）
  - `fee_per_share`、`fee_rate_pct`、`fee_min`、`fee_max_pct`（皆選填，省略時依 `fee_preset` 預設值帶入；顯式傳入 `fee_max_pct = null` 可清除上限）
  - `holdings`（預設空）：已成交持股明細（每筆 lot 含選填 `buy_fee`，預設 `0`）
  - `current_price`（選填）：目前市價（用於判斷各層 `breached`）
- **驗證條件（不通過回 `422 VALIDATION_ERROR`）**：
  - `symbol` 轉大寫後須符合 `^[A-Z0-9.\-]{1,10}$`
  - `budget > 0`、`initial_price > 0`、`0 < base_ratio ≤ 1`
  - `0 < grid_step_pct < 1`、`0 ≤ trail_buffer_pct < 1`、`0 ≤ stop_limit_slippage_pct < 1`、`0 < max_depth_pct < 1`
  - 總網格層數 `raw_grid_levels = ⌊ln(1 − max_depth_pct) / ln(1 − grid_step_pct)⌋` 須滿足 `raw_grid_levels ≤ 100`
  - 手續費參數：`fee_preset` 須為 5 種合法值之一、`fee_per_share ≥ 0`、`0 ≤ fee_rate_pct < 1`、`fee_min ≥ 0`、`fee_max_pct` 若非 `null` 須滿足 `0 < fee_max_pct ≤ 1`；且 `fee_preset = "zero"` 時 `fee_per_share`、`fee_rate_pct`、`fee_min` 皆須為 `0`
  - `current_price` 若提供必須 `> 0`
  - 每筆 lot：`type` 僅能為 `base`（最多 1 筆）或 `grid`、`price > 0`、`shares` 為 `≥ 1` 的整數、`buy_fee ≥ 0`

### 3.2 買入手續費預估引擎（`backend/app/core/fees.py`）與核心衍生參數（`params_summary`）

- **5 種內建手續費範本（`FEE_PRESET_DEFAULTS`）**：
  - `zero`（免手續費）：`per_share = 0`、`rate_pct = 0`、`min_fee = 0`、`max_pct = null`
  - `ibkr_tiered`（IBKR 階梯式）：`per_share = 0.0035`、`rate_pct = 0`、`min_fee = 0.35`、`max_pct = 0.01`（1%）
  - `ibkr_fixed`（IBKR 固定式）：`per_share = 0.005`、`rate_pct = 0`、`min_fee = 1.00`、`max_pct = 0.01`（1%）
  - `percentage`（百分比／複委託）：預設 `per_share = 0`、`rate_pct = 0.0015`（0.15%）、`min_fee = 15.00`、`max_pct = null`
  - `custom`（自訂）：預設全零，自由組合 `per_share`、`rate_pct`、`min_fee`、`max_pct`
- **單邊買入手續費估算（`estimate_order_fee(shares, price, schedule)`）**：
  - 若 `shares = 0`、`price ≤ 0` 或 `schedule.is_zero`，回傳 `"0.00"`。
  - 否則計算 `notional = shares × price`、`raw_fee = shares × per_share + notional × rate_pct`；先套用低消 `fee = max(raw_fee, min_fee)`，再於 `max_pct` 非空時套用上限 `fee = min(fee, notional × max_pct)`，最後以 `round_price` 捨入至小數第 2 位。
- **有效總預算（扣除買入手續費）**：
  - `open_buy_fees = Σ(lot.buy_fee)`（新建倉模式為建議底倉之預估買入費）
  - `effective_budget = budget − open_buy_fees`
- **複利對數取整層數與參數摘要（`params_summary`）**：
  - `trail_buffer_pct = round_trail_pct(trail_buffer_pct)`（小數第 4 位，即百分比 2 位小數）
  - `total_grid_levels = max(1, ⌊ln(1 − max_depth_pct) / ln(1 − grid_step_pct)⌋)`（確保實際複利覆蓋跌幅緊貼 `max_depth_pct` 且不超過上限）
  - `remaining_grid_levels = total_grid_levels − filled_grid_count`
  - `max_safe_drop_pct = round_ratio(1 − (1 − grid_step_pct)^total_grid_levels)`

### 3.3 模式、錨點與儀表板

- **固定錨點原則**：只要存在持股部位，所有網格線永遠以初始建倉基準價 `initial_price` 為固定錨點（`anchor_price = initial_price`），建立時間不變的固定價格座標系。
- **新建倉模式（`mode = "new"`，`holdings` 為空）**：
  - `initial_base_shares = max(0, ⌊budget × base_ratio / initial_price⌋)`，非零費率時若 `shares × initial_price + est_fee > budget` 則逐股遞減至符合預算約束。
  - `open_buy_fees = estimate_order_fee(initial_base_shares, initial_price, fee_schedule)`（`initial_base_shares = 0` 時為 `"0.00"`）。
  - `invested_capital = initial_base_shares × initial_price`、`anchor_price = initial_price`（無持股時為 `null`）、`filled_grid_count = 0`。
- **實戰模式（`mode = "rebalance"`，`holdings` 不為空）**：
  - `open_buy_fees = Σ(lot.buy_fee)`、`invested_capital = Σ(price × shares)`、`anchor_price = initial_price`、`filled_grid_count = type 為 "grid" 的筆數`。
  - `holdings` 僅輸出純部位資訊（`id`、`type`、`price`、`shares`、`buy_fee`、`filled_at`、`note`），不自動產生停利單或反向回補單。
- **儀表板指標（`dashboard`）**：
  - `total_shares`、`base_shares`、`grid_shares`、`average_cost = round_price(invested_capital / total_shares)`（無持股時為 `null`）
  - `budget`、`open_buy_fees`、`effective_budget`、`invested_capital`、`remaining_cash = round_price(effective_budget − invested_capital)`
  - `utilization_pct = round_ratio(invested_capital / effective_budget)`（若 `effective_budget ≤ 0`，有投入時為 `"1.000000"`、無投入時為 `"0.000000"`）
  - `remaining_coverage_pct = round_ratio(1 − (1 − grid_step_pct)^remaining_grid_levels)`（`remaining_grid_levels ≤ 0` 時為 `"0.000000"`）
  - `anchor_price`、`warnings`

### 3.4 邊界條件與未來接刀買入網格（`future_grid`，固定刻度 `level = filled_grid_count + 1…total_grid_levels`）

- 依序檢查阻斷條件並加入警示：`NO_POSITION`（`invested_capital ≤ 0`）、`BUDGET_EXHAUSTED`（`effective_budget ≤ 0` 或 `invested_capital ≥ effective_budget`）、`GRID_FULL`（`remaining_grid_levels ≤ 0`）。
- 任一警示成立時 `future_grid = []`；否則針對 `step = 1…remaining_grid_levels`（對應絕對層數 `level = filled_grid_count + step`）：
  1. `capital_growth_rate = (effective_budget / invested_capital)^(1 / remaining_grid_levels) − 1`
  2. `buy_trigger_price = round_price(anchor_price × (1 − grid_step_pct)^level)`（後續計算一律採用捨入後的 `buy_trigger_price`）
  3. `buy_trail_pct = round_ratio(trail_buffer_pct)`、`buy_max_price = round_price(buy_trigger_price × (1 + trail_buffer_pct))`（最高買入價／止損價）、`buy_stop_limit_price = round_price(buy_max_price × (1 + stop_limit_slippage_pct))`（止損限價）
  4. `target_cumulative_capital = invested_capital × (1 + capital_growth_rate)^step`（最後一層直接設為 `effective_budget`）
  5. `level_budget = target_cumulative_capital − (invested_capital + cumulative_expected_cost)`
  6. `buy_shares = max(0, ⌊level_budget / (buy_trigger_price × (1 + trail_buffer_pct))⌋)`；估算本層買入費 `estimated_buy_fee = estimate_order_fee(buy_shares, buy_trigger_price, fee_schedule)`，非零費率時若 `buy_shares × max_unit_cost + estimated_buy_fee > level_budget` 則逐股遞減並重估手續費
  7. `level_expected_cost = buy_shares × buy_trigger_price × (1 + 0.5 × trail_buffer_pct) + estimated_buy_fee`；`cumulative_investment = round_price(invested_capital + cumulative_expected_cost)`
  8. `breached = (current_price ≤ buy_trigger_price)`（未提供 `current_price` 時為 `null`）

---

## 4. 獨立買單人工審查佇列（`BrokerAdapter` + `MockBrokerAdapter`）

- **純獨立買單、統一正規交易時段（`Rth=TRUE`）**：
  - 委託方向僅支援 `BUY`；單別僅支援 `LMT`（`initial_base`）與 `STP_LMT`（`future_grid_buy`，保留 `trigger_price`、`stop_price`、`limit_price`、`trail_pct` 對應 Phase 4.2 IBKR TWS 可調整止損追蹤買單匯出）。
  - 移除父子單關聯（`order_group_id`、`parent_order_id`、`source_lot_id`）與 `outside_rth` 選項。
- **手續費估算與實填**：`preview_orders` 與 `queue_orders` 若未顯式傳入 `estimated_fee`，自動依標的儲存費率以 `reference_price` 估算；`simulate_fill` 支援覆寫 `actual_fee`。
- **Human-in-the-Loop 狀態機與冪等防重送**：
  - 狀態轉換：`draft` → `pending_review` → `submitted` → `filled` / `cancelled` / `rejected`（`draft` 與 `pending_review` 亦可直接 `cancel` 或 `reject`）；非法轉換回 `409 INVALID_ORDER_STATE`。
  - 送單須附 `idempotency_key`，透過 `order_submissions` 複合主鍵 `(session_id, idempotency_key)` 確保原子防重複送單；相同訂單集合重送回傳 `idempotent_replay = true`，不同組合誤用回 `409 IDEMPOTENCY_CONFLICT`。
  - `simulate-fill` 與 `simulate-cancel` 僅限 `demo` 模式啟用。

### 4.1 IBKR TWS BasketTrader `.csv` 離線匯出（`backend/app/core/tws_basket_csv.py`）

- **端點與輸入來源（`POST /api/v1/orders/export-tws-csv`）**：
  - 接受二選一輸入（互斥且不得同時為空）：無狀態候選買單陣列 `orders`（可直接由前端試算頁匯出，無須寫入資料庫）或當前 Session 已儲存之待審訂單清單 `order_ids`（跨 Session 查無一律回 `404 NOT_FOUND`）。
  - 選填參數：`time_in_force`（`GTC | DAY`，預設 `GTC`）、`account`（IBKR 帳號代碼，符合 `^[A-Za-z0-9._-]{1,32}$`；未填或空白時省略 `Account` 欄位）、`reference_price`（參考市價，供計算虛設母單安全價位；省略時自動取該筆訂單相關價位最大值）。
- **固定欄位與順序（18 欄，指定 `account` 時附加第 19 欄 `Account`）**：
  `Action,Quantity,Symbol,SecType,Exchange,Currency,TimeInForce,OrderType,LmtPrice,AuxPrice,StopPrice,AdjOrderType,AdjStopPrice,AdjStopLmtPrice,TriggerPrice,AdjTrailingAmt,AdjustableTrailingUnit,Rth[,Account]`
- **單別轉譯與虛設母單價位規則**：
  - `LMT`（底倉限價單，`initial_base`）：`OrderType=LMT`、`LmtPrice=<limit_price>`，其餘止損／調整欄位留空，`Rth=TRUE`。
  - 純 `STP LMT`（`trail_pct` 為空或 `0`）：`OrderType=STP LMT`、`LmtPrice=<limit_price>`、`AuxPrice=<stop_price>`、`StopPrice=<stop_price>`，調整欄位留空，`Rth=TRUE`。
  - **可調整止損追蹤買單（`future_grid_buy`，`order_type=STP_LMT` 且 `trail_pct > 0`）**：
    - `OrderType=STP LMT`、`AdjOrderType=TRAIL LIMIT`、`AdjStopPrice=<stop_price>`（對齊 `buy_max_price`）、`AdjStopLmtPrice=<limit_price>`（對齊 `buy_stop_limit_price`）、`TriggerPrice=<trigger_price>`（對齊 `buy_trigger_price`）、`AdjTrailingAmt=<trail_pct × 100>`（百分比數值，例如 `0.0075` 輸出為 `0.75`）、`AdjustableTrailingUnit=%`、`Rth=TRUE`。
    - **動態虛設母單價位**：取 `base_price = max(reference_price, trigger_price, stop_price, limit_price)`，設定 `dummy_stop = round_price(base_price × 1.50)`（`AuxPrice` 與 `StopPrice`）、`dummy_limit = round_price(dummy_stop × 1.01)`（`LmtPrice`，若捨入後未大於 `dummy_stop` 則補 `+0.01`）；確保未觸發前遠高於現行市價不誤成交，同時落在 TWS 預設 +100% 價格防呆上限內。
- **格式與安全防護**：
  - 編碼為 **UTF-8 無 BOM**、純逗號分隔無多餘空白、固定 LF（`\n`）換行；所有 `Decimal` 價格與百分比以 `format(normalized, "f")` 輸出（嚴禁科學記號）。
  - 內建 **CSV Formula Injection 防護**：所有文字儲存格於寫出前檢查是否以 `=`、`+`、`-`、`@` 開頭或含 `\t`、`\r`、`\n`、`\x00`，違規一律拒絕並回傳 `422 VALIDATION_ERROR`。
  - 回應標頭包含 `Content-Type: text/csv; charset=utf-8`、`Content-Disposition: attachment; filename="kongming-basket-{SYMBOL|MULTI}-{YYYYMMDD}.csv"`（非 `[A-Z0-9-]` 字元轉為 `_`）與 `X-Row-Count`，並於 CORS `expose_headers` 顯式開放供前端讀取。

---

## 5. FastAPI 路由總覽

| Method | Path | 說明 |
| --- | --- | --- |
| `GET` | `/health` | 健康檢查，回傳 `{"status": "ok"}` |
| `GET` | `/api/v1/meta` | 回傳執行模式 `app_mode`（`demo \| self_hosted`）、`broker` 與 `demo_reset_enabled` |
| `POST` | `/api/v1/demo/reset` | `demo` 模式專用：清空當前訪客持股與訂單並重建 5 檔範例資料 |
| `GET` | `/api/v1/market/{symbol}?cache_only=false` | 取得最新已收盤交易日收盤價與參考 `atr_14_pct`、`atr_50_pct`（`cache_only=true` 僅查全域快取，未命中回 `null`；`demo` 模式支援快照降級） |
| `POST` | `/api/v1/calculator/compute` | 無狀態試算（不寫庫），回傳 `fee_schedule`、`params_summary`、`dashboard`、`holdings`、`future_grid` |
| `GET` | `/api/v1/holdings` | 列出當前 Session 所有已儲存股票代號（依字母排序） |
| `GET` | `/api/v1/holdings/{symbol}` | 取得單一代號的直接百分比策略參數、買入費率設定與持股明細 |
| `PUT` | `/api/v1/holdings/{symbol}` | 建立或更新直接百分比策略參數與買入費率（無任何 lot 時依 `initial_base_shares` 自動建立含預估 `buy_fee` 之 `base` lot） |
| `DELETE` | `/api/v1/holdings/{symbol}` | 刪除該代號所有設定與持股 |
| `POST` | `/api/v1/holdings/{symbol}/lots` | 新增單筆持股（含選填 `buy_fee`，已有 `base` lot 再新增回 `409 BASE_LOT_EXISTS`） |
| `PUT` | `/api/v1/holdings/{symbol}/lots/{lot_id}` | 修改單筆持股（含 `buy_fee`，改為 `base` 且已有其他 `base` lot 回 `409 BASE_LOT_EXISTS`） |
| `DELETE` | `/api/v1/holdings/{symbol}/lots/{lot_id}` | 刪除單筆持股 |
| `GET` | `/api/v1/orders/broker/health` | 查詢當前 `BrokerAdapter` 狀態 |
| `POST` | `/api/v1/orders/preview` | 預檢候選獨立買單清單、預估金額與預估買入手續費（不寫庫） |
| `POST` | `/api/v1/orders/queue` | 建立待審獨立買單佇列（`draft` 或 `pending_review`） |
| `POST` | `/api/v1/orders/review` | 將 `draft` 訂單移入 `pending_review` 待審清單 |
| `POST` | `/api/v1/orders/submit` | 人工確認送單（帶 `idempotency_key` 防重送，`pending_review` → `submitted`） |
| `GET` | `/api/v1/orders` | 查詢當前 Session 訂單列表（支援 `symbol`、`status` 篩選） |
| `GET` | `/api/v1/orders/{order_id}` | 查詢單筆訂單明細、手續費與稽核時間戳 |
| `POST` | `/api/v1/orders/{order_id}/cancel` | 撤銷訂單（`draft` / `pending_review` / `submitted` → `cancelled`） |
| `POST` | `/api/v1/orders/{order_id}/reject` | 人工退回或拒單並記錄 `rejection_reason` |
| `POST` | `/api/v1/orders/{order_id}/simulate-fill` | `demo` 模式專用：模擬已送出買單成交（支援選填 `actual_fee`） |
| `POST` | `/api/v1/orders/{order_id}/simulate-cancel` | `demo` 模式專用：模擬已送出買單撤單 |
| `POST` | `/api/v1/orders/export-tws-csv` | 離線產出 IBKR TWS BasketTrader `.csv`（支援無狀態 `orders` 草稿或當前 Session `order_ids`） |

---

## 6. 測試與品質門檻（CI Quality Gates）

- **套件管理**：`backend/` 使用 `uv` + `pyproject.toml` + `uv.lock`（鎖定 Python 3.12）。
- **自動化檢查（與 GitHub Actions CI 一致，測試 Job 掛載 `postgres:16-alpine` Service Container）**：
  - `uv run ruff check app tests alembic`
  - `uv run ruff format --check app tests alembic`
  - `uv run mypy app tests`
  - `uv run alembic upgrade head` → `alembic downgrade base` → `alembic upgrade head` → `alembic check`
  - `uv run pytest --cov=app -v`（PostgreSQL 實測 + 行情全 mock 不連網，branch coverage 門檻 `≥ 85%`）
  - `uv run pip-audit --strict`

---

## 7. 設計決策與變更紀錄（Design Decisions）

- **2026-11-23（PR #7）追蹤緩衝 `trail_buffer_pct` 限制至百分比小數第 2 位**：採用 `round_trail_pct` 量化至 `0.0001`（0.01%），對齊券商追蹤掛單精度限制。
- **2026-12-09 實戰模式未來加碼網格改採固定錨點與絕對層數刻度**：所有網格線永遠以 `initial_price` 為固定錨點，已持有 `filled_grid_count` 筆網格時展開絕對層數 `level = filled_grid_count + 1…total_grid_levels`。
- **2026-12-10 交易日收盤切點對齊盤後結束（20:00 ET / 提前收盤 17:00 ET）**：確保 Yahoo Finance 尾端收盤資料與 ATR 穩定。
- **2026-12-10 買入單新增止損限價欄位（`buy_stop_limit_price`）**：與最高買入價（止損價）分離，提供成交緩衝。
- **2026-12-11（Milestone 1）升級純 PostgreSQL + SQLAlchemy 2.0 + Alembic + Demo Session 隔離 + 行情降級保底 + Async `BrokerAdapter`**。
- **2026-12-11 拆分止損限價滑點參數**：獨立調控止損價緩衝與止損限價滑點。
- **2026-12-23（Milestone 4 — Phase 4.1）策略簡化（做法 B）與聚焦純粹分批接刀買入**：
  - **背景**：專案取消直接串接本機 IBKR TWS Socket API（改於 Phase 4.2 採純離線匯出 TWS BasketTrader `.csv`），實務上每日掛單僅需針對「可調整止損追蹤買單（`STP LMT → TRAIL LIMIT`、`Rth=TRUE`）」進行直覺的百分比規劃，母子單關聯、盤前盤後與既有持股停利／結算帳本反而增加系統與操作複雜度。
  - **決定**：
    1. **手輸百分比為主、ATR 退居參考（做法 B）**：`StrategyInput`、`CalculatorComputeRequest` 與 PostgreSQL `holdings`（Alembic `0004_simplify_buy_only_strategy`）改為直接輸入與儲存 `grid_step_pct`、`trail_buffer_pct`、`stop_limit_slippage_pct`、`max_depth_pct`；總網格層數採**複利對數取整** `max(1, ⌊ln(1 − max_depth_pct) / ln(1 − grid_step_pct)⌋)` 使實際複利覆蓋跌幅緊貼 `max_depth_pct`；`/api/v1/market/{symbol}` 退居選用唯讀參考，前端提供「依 ATR 一鍵帶入建議值」。
    2. **統一正規交易時段（`Rth=TRUE`）**：移除 `outside_rth` 欄位、警告與 UI 開關，對齊 IBKR 可調整止損追蹤單之真實執行規則；`calendar.py` 維持 20:00 ET 收盤切點以確保行情資料穩定。
    3. **聚焦純粹接刀買入**：保留買入手續費方案（`fee_preset`、`buy_fee`、`estimated_buy_fee`、`effective_budget = budget − open_buy_fees`）與持股 Lots CRUD；移除父子單關聯（`order_group_id`、`parent_order_id`、`reverse_buy`、`reverse_sell`）、停利試算、`realized_profit` / `realized_fees` / `base_profit_pool`、費損警示、`settlement_records` 資料表與 `/settlements` / `/settle` 路由；訂單模型精簡為純 `BUY` 獨立委託（`LMT` / `STP_LMT`、`initial_base` / `future_grid_buy`）。
- **2026-12-23（Milestone 4 — Phase 4.2）改採純離線 IBKR TWS BasketTrader `.csv` 匯出取代 Socket API 下單**：
  - **背景**：每日盤後一次的掛單頻率無需常駐連通本機 TWS Socket API；直接由系統產出標準 TWS BasketTrader `.csv` 並由使用者手動匯入與傳遞，可徹底消除 `ib_async` 依賴、本機 Socket 暴露與憑證管理風險，且雲端 Demo 與自架版共用同一套流程。
  - **決定**：新增純函式模組 `backend/app/core/tws_basket_csv.py` 與端點 `POST /api/v1/orders/export-tws-csv`，支援無狀態試算草稿與 Session 隔離佇列 `order_ids` 兩種匯出路徑；可調整止損追蹤買單自動以 `+50% / +1%` 規則計算虛設母單 `STP LMT` 價位（安全低於 TWS +100% 價格上限）並完整填入 5 個調整欄位與 `Rth=TRUE`，強制 UTF-8 無 BOM、無科學記號與 CSV Formula Injection 防護。
