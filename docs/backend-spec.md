# Quant Zifang（張良）後端現行規格（VAG Grid）

> *The strategist in the command tent. A modular decision-support system for daily order planning. (For fully automated execution, see `quant-hanxin`)*
>
> **文件定位**：本文件為 `quant-zifang` 後端系統的**現行活規格（Single Source of Truth）**，隨策略公式與 API 變更同步維護。

---

## 1. 系統架構與全域規則

- **純函式核心**：`backend/app/core/` 僅含純函式與領域模型，不依賴 FastAPI、yfinance 或檔案 I/O；行情來源（`MarketDataFetcher`）、持久化（`HoldingsRepository`）與現在時間（`Clock`）皆透過 Protocol 介面注入。
- **百分比表示**：系統內部與 API 的比例／百分比一律以小數表示（例如 `0.25%` 表示為 `0.0025`）。
- **數值運算**：一律使用 `Decimal`（`getcontext().prec = 40`、`DefaultContext.prec = 40`），禁止以 `float` 進行金融計算；外部浮點數（如 yfinance K 棒）皆透過 `Decimal(str(val))` 轉換並驗證為有限數值。
- **捨入規則**：一律採用銀行家捨入（`ROUND_HALF_EVEN`），僅在公式明確標示捨入處與 API 輸出時捨入，其餘中間計算保留 40 位全精度：
  - **價格與金額（`round_price`）**：小數第 2 位（`0.01`）。
  - **追蹤緩衝 `trail_buffer_pct`（`round_trail_pct`）**：百分比小數第 2 位，即小數第 4 位（`0.0001`，因券商追蹤掛單僅能輸入至百分比兩位小數）；**計算後立即捨入，後續所有用到 `trail_buffer_pct` 的公式均使用捨入後的值**；API 輸出仍以 6 位小數字串格式呈現（如 `"0.008500"`）以與其他比例欄位一致。
  - **其餘比例（`round_ratio`）**：小數第 6 位（`0.000001`）。
- **股數取整（`floor_int`）**：所有無條件捨去（含 `⌊max_depth_atr_mult / grid_step_atr_mult⌋`、`initial_base_shares`、`buy_shares`、`retain_shares`）皆先以 `ROUND_HALF_EVEN` 量化至小數第 10 位（`0.0000000001`），再向下取整（`ROUND_FLOOR`）。
- **API 數值格式**：所有 `Decimal` 欄位一律輸出為字串，避免 JSON 浮點誤差。
- **統一錯誤格式**：HTTP 錯誤回應皆為 `{"code": "...", "message": "..."}`：
  - `422`：`VALIDATION_ERROR`
  - `404`：`NOT_FOUND`
  - `403`：`FORBIDDEN` / `DEMO_MODE_ONLY`（限 `demo` 模式的端點於 `self_hosted` 下呼叫時）
  - `409`：`BASE_LOT_EXISTS` / `INVALID_ORDER_STATE` / `IDEMPOTENCY_CONFLICT`
  - `503`：`MARKET_DATA_UNAVAILABLE`（上游行情抓取失敗且無降級快照可用時）
- **策略警示格式**：`warnings: [{"code": "...", "message": "..."}]`（繁體中文）；同時命中多項時全數回傳，固定順序為 `NO_POSITION`、`BUDGET_EXHAUSTED`、`GRID_FULL`。
- **持久化、雙執行模式與環境設定**：
  - 使用 `pydantic-settings`（`BaseSettings`）自動載入環境變數與 `.env`（系統環境變數優先，專案根目錄附 `.env.example` 範本）；支援 `ENV`（`dev | prod`，預設 `dev`）、`APP_MODE`（`self_hosted | demo`，預設 `self_hosted`）、`LOG_LEVEL`（預設 `INFO`）、`DATABASE_URL`（PostgreSQL 連線字串，支援 `postgresql://`、`postgres://`、`postgresql+psycopg://` 與 Cloud SQL Unix Socket）、連線池參數（`DB_POOL_SIZE`、`DB_MAX_OVERFLOW`、`DB_POOL_TIMEOUT`、`DB_ECHO`）、Demo Session 參數（`DEMO_SESSION_TTL_HOURS`、`DEMO_COOKIE_NAME`）與 `CORS_ORIGINS`（逗號分隔 `http(s)://host[:port]`，禁止萬用字元 `*` 或結尾斜線），並相容 `ZIFANG_*` 前綴別名。
  - **純 PostgreSQL + SQLAlchemy 2.0 + Alembic**：持股設定（`holdings`）、持股明細（`holding_lots`）、全域行情快取（`atr_cache`）、Demo 訪客工作階段（`demo_sessions`）、人工審查委託（`orders`）與送單冪等鍵（`order_submissions`）皆以 SQLAlchemy 2.0 Typed ORM 搭配 PostgreSQL 原生 `NUMERIC` 儲存（零 `FLOAT`），結構演進一律由 `backend/alembic/` 版本化管理（`alembic upgrade head`）。
  - **Session 資料隔離與免登入 Demo**：`self_hosted` 模式固定使用 `session_id = "default"`；`demo` 模式透過同源 `HttpOnly Cookie`（`SameSite=Lax`、`prod` 啟用 `Secure`）為每位訪客建立獨立隔離空間（含 TTL 過期自動清理），首次造訪、Cookie 過期或資料庫查無時皆透明自動建立並預載 5 檔美股／ETF 範例持股（`AAPL`、`GOOGL`、`MSFT`、`NVDA`、`GLDM`），絕不回 `404`。
  - 應用啟動元件初始化（日誌層級、Windows 非 ASCII `CURL_CA_BUNDLE` 檢查、SQLAlchemy 連線池、`MarketDataProvider`、`SqlAlchemyDemoSessionManager` 與時鐘注入）與優雅關閉（`engine.dispose()`）統一透過 FastAPI `lifespan` 管理；`HoldingsRepository` 與 `BrokerAdapter` 皆為 Request-scoped `Depends` 依賴注入，不讓 ORM Model 或 SQL 洩漏至 Router 層。

---

## 2. 行情與 ATR 引擎（`MarketDataProvider`）

1. **最新已收盤交易日（`get_latest_closed_session(now)`）與每日維護作業視窗**：
   - 使用 `exchange_calendars`（`XNYS`）以美東時間（`America/New_York`）判斷，要求傳入 timezone-aware `datetime`。
   - 須滿足「現在時間 ≥ 該交易日正規收盤時間 + 4 小時（盤後交易結束）」才視為該交易日已完全收盤，否則回推至上一個已收盤交易日：
     - **一般交易日（16:00 ET 收盤）**：切點為 **20:00 ET**，對齊全市場每日維護休市 1 小時視窗（**20:00–21:00 ET**，台灣冬令 **09:00–10:00** / 夏令 **08:00–09:00**），建議將每日固定作業（結算 `/settle`、補登成交、重掛新單）安排於此時段。
     - **提前收盤日（如感恩節隔天 13:00 ET 收盤）**：切點為 **17:00 ET**（對齊提前收盤日盤後結束時間）。
2. **快取（PostgreSQL `atr_cache` 資料表，全域共享）**：
   - 鍵為 `SYMBOL_YYYY-MM-DD`（代號轉大寫），值含 `symbol`、`trading_date`、`close`（`NUMERIC(20,2)`）、`atr_14_pct`（`NUMERIC(12,6)`）、`atr_50_pct`（`NUMERIC(12,6)`）、`fetched_at`。
   - 命中即回傳（`cache_hit = true`）；支援 `cache_only = true` 唯讀共享快取查詢（命中回傳快取資料，未命中回傳 `200` `null` 且不觸發上游抓取或 Demo 快照降級），供前端載入／切換標的時自動帶入已快取之最新收盤與 ATR。
3. **行情抓取、過濾與 Demo 降級保底（`YFinanceFetcher` + `DemoSnapshotFetcher` + `filter_closed_bars`）**：
   - 透過 `yfinance.Ticker(symbol).history(period="2y", auto_adjust=True)` 抓取近 2 年日線，禁止使用 `.info`。
   - **尾端日線 `NaN` 補救**：若 Yahoo Finance 盤後結算延遲導致最新交易日 K 棒的 `Close`（或受 `auto_adjust=True` 連帶影響的 `High`/`Low`/`Close`）暫為 `NaN`，且同一次 `history()` 回應內建的 `ticker.history_metadata`（零額外 HTTP 請求）已有該日期的合法 `regularMarketPrice`、`regularMarketDayHigh`、`regularMarketDayLow`，會自動補齊該筆尾端 K 棒（絕不覆蓋已完整的歷史 K 棒，並由後續 `filter_closed_bars` 統一濾除尚未收盤的盤中日期）。
   - `filter_closed_bars(bars, latest_session)` 僅保留日期 ≤ 最新已收盤交易日的 K 棒（剔除盤中未收盤 K 棒）。
   - 查無資料回 `404 NOT_FOUND`；上游抓取發生連線／限流異常且無降級可用時回 `503 MARKET_DATA_UNAVAILABLE`；過濾後 K 棒少於 `51` 根回 `422 VALIDATION_ERROR`。
   - 若最後一根 K 棒日期落後於預期的最新已收盤交易日（資料延遲或停牌），仍照常回傳實際資料日期並附上 `STALE_MARKET_DATA` 警示，且**不寫入快取**。
   - **雲端 Demo 降級保底（`APP_MODE=demo`）與全站上游冷卻（`MARKET_UPSTREAM_COOLDOWN_SECONDS`，預設 `180` 秒）**：為 5 檔範例標的（`AAPL`、`GOOGL`、`MSFT`、`NVDA`、`GLDM`）內建真實歷史已收盤 OHLC 快照（`backend/app/providers/demo_ohlc_snapshots.json`）；若 `yfinance` 發生異常／429 限流，會立即啟動全站冷卻（冷卻期內不重打上游、直接回傳快照降級或 `503 MARKET_DATA_UNAVAILABLE`，且不影響已命中 `atr_cache` 的標的與不扣除單 IP 行情配額），降級結果附上 `DEMO_SNAPSHOT_FALLBACK` 且不寫入正式 `atr_cache`。
   - **快取未命中專屬限流**：單 IP 行情限流（`RATE_LIMIT_MARKET_PER_WINDOW` 預設 `10` 次／分鐘、`RATE_LIMIT_MARKET_PER_DAY` 預設 `20` 次／日）僅於 `atr_cache` 未命中且即將實際請求上游時原子扣次；快取命中、`cache_only=true` 與全站冷卻短路均不扣次。
4. **Wilder ATR 計算（`compute_wilder_atr(bars, period)`）**：
   - 接收至少 `period + 1` 根已收盤 K 棒，分別計算 `period = 14` 與 `period = 50` 的 Wilder ATR 與 ATR%。
   - `true_range = max(high − low, |high − previous_close|, |low − previous_close|)`（自第 2 根起共 `len(bars) − 1` 筆）。
   - 首值（第 `period + 1` 根）為前 `period` 個 `true_range` 之簡單平均；後續 `ATR_t = (ATR_{t−1} × (period − 1) + true_range_t) / period`。
   - `ATR% = 最新 ATR / 最新收盤價`（API 輸出與快取儲存以 `ROUND_HALF_EVEN` 取至小數第 6 位）。

---

## 3. 策略核心（VAG Grid `StrategyEngine`）

### 3.1 輸入與驗證

- **輸入欄位**：
  - `symbol`：股票代號
  - `budget`：基礎投入總預算
  - `initial_price`：初始建倉基準價（同時作為固定網格錨點 `anchor_price`）
  - `base_ratio`（預設 `0.30`）：底倉比例（新建倉用於計算初始底倉預算占比；實戰模式作為網格停利獲利撥入底倉獲利池的比例）
  - `grid_step_atr_mult`（預設 `0.6`）：單層網格間距 ATR 倍數
  - `trail_buffer_atr_mult`（預設 `0.15`）：追蹤緩衝 ATR 倍數
  - `stop_limit_slippage_atr_mult`（預設 `0.05`）：止損限價滑點緩衝 ATR 倍數
  - `take_profit_atr_mult`（預設 `0.5`）：單層停利間距 ATR 倍數
  - `max_depth_atr_mult`（預設 `6`）：最大覆蓋深度 ATR 倍數
  - `realized_profit`（預設 `0`）：累計已實現獲利
  - `base_profit_pool`（預設 `0`）：底倉獲利池餘額
  - `atr_14_pct`、`atr_50_pct`：14 日與 50 日 ATR 百分比
  - `holdings`（預設空）：已成交持股明細
  - `current_price`（選填）：目前市價
- `initial_price` 與 `base_ratio` 皆為必填；`initial_price` 在新建倉與實戰模式下皆作為所有網格線的固定錨點基準價（`anchor_price`）。
- **驗證條件（不通過回 `422 VALIDATION_ERROR`）**：
  - `symbol` 轉大寫後須符合 `^[A-Z0-9.\-]{1,10}$`
  - `budget > 0`、`initial_price > 0`、`0 < base_ratio ≤ 1`
  - `grid_step_atr_mult > 0`、`trail_buffer_atr_mult ≥ 0`、`stop_limit_slippage_atr_mult ≥ 0`、`take_profit_atr_mult > 0`、`max_depth_atr_mult > 0`
  - `realized_profit ≥ 0`、`base_profit_pool ≥ 0`
  - `0 < atr_14_pct < 1`、`0 < atr_50_pct < 1`、`grid_step_pct < 1`、`⌊max_depth_atr_mult / grid_step_atr_mult⌋ ≤ 100`
  - `current_price` 若提供必須 `> 0`
  - 每筆 lot：`type` 僅能為 `base`（最多 1 筆）或 `grid`、`price > 0`、`shares` 為 `≥ 1` 的整數

### 3.2 核心衍生參數（`params_summary`）

- `effective_budget = budget + realized_profit`
- `effective_atr_pct = max(atr_50_pct, atr_14_pct)`
- `grid_step_pct = grid_step_atr_mult × effective_atr_pct`（單層網格間距比例）
- `trail_buffer_pct = round_trail_pct(trail_buffer_atr_mult × atr_14_pct)`（追蹤緩衝比例，取至小數第 4 位即百分比第 2 位；後續所有公式皆使用此捨入值）
- `stop_limit_slippage_pct = stop_limit_slippage_atr_mult × atr_14_pct`（止損限價滑點緩衝比例；API 輸出以 `round_ratio` 取至小數第 6 位）
- `take_profit_pct = take_profit_atr_mult × atr_14_pct`（單層停利間距比例）
- `total_grid_levels = max(1, ⌊max_depth_atr_mult / grid_step_atr_mult⌋)`（總網格層數）
- `remaining_grid_levels = total_grid_levels − filled_grid_count`（剩餘可用網格層數）
- `max_safe_drop_pct = round_ratio(1 − (1 − grid_step_pct)^total_grid_levels)`（滿倉最大安全覆蓋跌幅比例）

### 3.3 模式與錨點

- **固定錨點原則**：只要存在持股部位，所有網格線永遠以初始建倉基準價 `initial_price` 為固定錨點（`anchor_price = initial_price`），建立時間不變的固定價格座標系，不隨已成交價格、停利結算或留股加權成本而移動。
- **新建倉模式（`mode = "new"`，`holdings` 為空）**：
  - `initial_base_shares = ⌊effective_budget × base_ratio / initial_price⌋`
  - `invested_capital = initial_base_shares × initial_price`
  - `anchor_price = initial_price`（`initial_base_shares = 0` 時為 `null`）
  - `filled_grid_count = 0`
  - `initial_base_shares > 0` 時，回傳一筆建議底倉（`type = "base"`、`id = null`、`price = initial_price`、`shares = initial_base_shares`）；`initial_base_shares = 0` 時 `holdings = []`。
- **實戰模式（`mode = "rebalance"`，`holdings` 不為空）**：
  - `invested_capital = Σ(price × shares)`
  - `anchor_price = initial_price`
  - `filled_grid_count = type 為 "grid" 的筆數`
- **儀表板指標（`dashboard`）**：
  - `total_shares`、`base_shares`、`grid_shares`、`average_cost = round_price(invested_capital / total_shares)`（無持股時為 `null`）
  - `budget`、`realized_profit`、`effective_budget`、`base_profit_pool`、`invested_capital`、`remaining_cash = round_price(effective_budget − invested_capital)`
  - `utilization_pct = round_ratio(invested_capital / effective_budget)`
  - `remaining_coverage_pct = round_ratio(1 − (1 − grid_step_pct)^remaining_grid_levels)`（`remaining_grid_levels ≤ 0` 時為 `"0.000000"`）
  - `anchor_price`、`warnings`

### 3.4 已成交持股明細與停利子母單（`holdings`）

- **`type = "base"`（底倉不掛停利單）**：
  - `take_profit_price = null`、`take_profit_trail_pct = null`、`take_profit_reached = null`、`expected_profit = null`、`projected_base_pool = null`、`retain_shares = 0`、`sell_shares = 0`、`reverse_buy = null`。
- **`type = "grid"`（依 `take_profit_price` 由低到高遞進累計底倉獲利池）**：
  - 內部先對所有 `grid` 持股計算 `take_profit_price = round_price(price × (1 + take_profit_pct))`，並依 `(take_profit_price, 原輸入索引)` 升冪排序逐層試算（低價網格先賣出、獲利依序進入底倉獲利池；API 回傳的 `holdings` 列表仍**保留原輸入順序**）。
  - 初始 `running_pool = base_profit_pool`，逐筆計算：
    1. `take_profit_trail_pct = round_ratio(trail_buffer_pct)`、`take_profit_reached = (current_price ≥ take_profit_price)`（未提供 `current_price` 時為 `null`）。
    2. 保守估算賣價（期望中值）：`estimated_exit_price = take_profit_price × (1 − 0.5 × trail_buffer_pct)`（保留全精度）。
    3. 預估獲利：`expected_profit = shares × (estimated_exit_price − price)`；可用底倉池：`available_base_pool = running_pool + expected_profit × base_ratio`。
    4. 留股與賣股：`retain_shares = min(shares, max(0, ⌊available_base_pool / estimated_exit_price⌋))`（`estimated_exit_price > 0` 時）、`sell_shares = shares − retain_shares`。
    5. 留股後結餘池：`running_pool = available_base_pool − retain_shares × estimated_exit_price`（傳遞給下一筆較高 `take_profit_price` 的 `grid` lot）。
    6. API 輸出：`expected_profit = round_price(expected_profit)`、`projected_base_pool = round_price(running_pool)`（**留股後結餘池**）。
  - 反向回補買入子單 `reverse_buy`：
    - `buy_trigger_price = round_price(take_profit_price × (1 − grid_step_pct))`
    - `buy_trail_pct = round_ratio(trail_buffer_pct)`
    - `buy_max_price = round_price(buy_trigger_price × (1 + trail_buffer_pct))`（最高買入價／止損價）
    - `buy_stop_limit_price = round_price(buy_max_price × (1 + stop_limit_slippage_pct))`（止損限價）
    - `shares = sell_shares`

### 3.5 邊界條件與未來加碼網格（`future_grid`，固定刻度 `level = filled_grid_count + 1…total_grid_levels`）

- `remaining_grid_levels = total_grid_levels − filled_grid_count`，依序檢查以下條件並加入警示：
  1. `invested_capital ≤ 0` → `NO_POSITION`
  2. `invested_capital ≥ effective_budget` → `BUDGET_EXHAUSTED`
  3. `remaining_grid_levels ≤ 0` → `GRID_FULL`
- 任一警示成立時，`future_grid` 回傳 `[]`；否則依序產生剩餘 `step = 1…remaining_grid_levels` 步，對應固定座標系的絕對網格層數 `level = filled_grid_count + step`（即第 `filled_grid_count + 1` 層至第 `total_grid_levels` 層；新建倉 `filled_grid_count = 0` 時為 `1…total_grid_levels`）。不針對跳空低開、滑價或部分停利額外過濾價位或防範重複／密集掛單，盤中雜訊交由追蹤限價單（Trail Limit）處理：
  1. `capital_growth_rate = (effective_budget / invested_capital)^(1 / remaining_grid_levels) − 1`
  2. `buy_trigger_price = round_price(anchor_price × (1 − grid_step_pct)^level)`（後續計算一律採用捨入後的 `buy_trigger_price`）
  3. `buy_trail_pct = round_ratio(trail_buffer_pct)`、`buy_max_price = round_price(buy_trigger_price × (1 + trail_buffer_pct))`（最高買入價／止損價）、`buy_stop_limit_price = round_price(buy_max_price × (1 + stop_limit_slippage_pct))`（止損限價）
  4. `target_cumulative_capital = invested_capital × (1 + capital_growth_rate)^step`；最後一層（`step = remaining_grid_levels`，即 `level = total_grid_levels`）直接設為 `effective_budget`
  5. `level_budget = target_cumulative_capital − (invested_capital + cumulative_expected_cost)`，其中每層預估投入成本為 `level_expected_cost = buy_shares × buy_trigger_price × (1 + 0.5 × trail_buffer_pct)`
  6. `buy_shares = max(0, ⌊level_budget / (buy_trigger_price × (1 + trail_buffer_pct))⌋)`（`buy_shares = 0` 的層照常輸出）
  7. `cumulative_investment = round_price(invested_capital + cumulative_expected_cost)`（累加至本層）
  8. `take_profit_price = round_price(buy_trigger_price × (1 + take_profit_pct))`、`breached = (current_price ≤ buy_trigger_price)`（未提供 `current_price` 時為 `null`）
  9. `reverse_sell`（**各層維持以當下 `base_profit_pool` 獨立試算，不跨層累計**）：
     - `sell_trigger_price = take_profit_price`、`sell_trail_pct = round_ratio(trail_buffer_pct)`
     - 保守估算賣價：`estimated_exit_price = take_profit_price × (1 − 0.5 × trail_buffer_pct)`
     - `level_expected_profit = buy_shares × (estimated_exit_price − buy_trigger_price)`、`available_base_pool = base_profit_pool + level_expected_profit × base_ratio`
     - `retain_shares = min(buy_shares, max(0, ⌊available_base_pool / estimated_exit_price⌋))`、`sell_shares = buy_shares − retain_shares`
     - API 輸出：`expected_profit = round_price(level_expected_profit)`、`projected_base_pool = round_price(available_base_pool − retain_shares × estimated_exit_price)`（**留股後結餘池**）

### 3.6 停利結算運算（`compute_settlement`）

對已成交的 `grid` lot 以實際出場價 `exit_price` 結算（非 `grid` lot 或 `exit_price ≤ lot.price` 回 `422`）：
1. `realized_gain = lot_shares × (exit_price − lot.price)`、`available_base_pool = base_profit_pool + realized_gain × base_ratio`。
2. `retain_shares` 若未提供，自動取 `min(lot_shares, max(0, ⌊available_base_pool / exit_price⌋))`；若手動提供，須滿足整數 `0 ≤ retain_shares ≤ lot_shares` 且 `retain_shares × exit_price ≤ available_base_pool`，否則回 `422`。
3. `sell_shares = lot_shares − retain_shares`。
4. `new_realized_profit = round_price(realized_profit + realized_gain)`。
5. `new_base_profit_pool = round_price(available_base_pool − retain_shares × exit_price)`。
6. 若 `retain_shares > 0`：已有 `base` lot 時以 `exit_price` 併入並更新為加權平均價 `round_price((existing_base_shares × existing_base_price + retain_shares × exit_price) / (existing_base_shares + retain_shares))`；無 `base` lot 時新增一筆 `type = "base"`、`shares = retain_shares`、`price = round_price(exit_price)`。

---

## 4. 券商抽象層與人工審查下單流（`BrokerAdapter` + `MockBrokerAdapter`）

- **全 `async` Protocol（`backend/app/brokers/base.py`）**：定義 `BrokerAdapter`（含 `health_check`、`preview_orders`、`queue_orders`、`mark_pending_review`、`submit_orders`、`list_orders`、`get_order`、`cancel_order`、`reject_order`、`simulate_fill`、`simulate_cancel`），便於 Milestone 4 無痛接入 `ib_async`。
- **對齊 VAG Grid 父子單模型（`orders` 資料表）**：
  - 支援父子單關聯（`order_group_id`、`parent_order_id`，批次建立時可透過 `client_ref` / `parent_client_ref` 自動綁定共享群組）、5 種掛單來源（`initial_base`、`future_grid_buy`、`holding_take_profit`、`reverse_buy`、`reverse_sell`）與對應 `source_lot_id` / `grid_level`。
  - 支援 4 種單別（`LMT`、`STP_LMT`、`TRAIL`、`TRAIL_LMT`）與 `trigger_price`、`stop_price`（對齊 `buy_max_price`）、`limit_price`（對齊 `buy_stop_limit_price`）、`trail_pct`、`outside_rth`（預設 `true`），所有價金與比率維持 `Decimal` 與 PostgreSQL `NUMERIC`。
- **Human-in-the-Loop 狀態機與冪等防重送**：
  - 狀態轉換：`draft` → `pending_review` → `submitted` → `filled` / `cancelled` / `rejected`（`draft` 與 `pending_review` 亦可直接 `cancel` 或 `reject`）；非法轉換回 `409 INVALID_ORDER_STATE`。
  - 送單須附 `idempotency_key`，透過 `order_submissions` 複合主鍵 `(session_id, idempotency_key)` 與 `SELECT ... FOR UPDATE` 確保原子防重複送單：相同訂單集合重送回傳 `idempotent_replay = true` 與原結果，不同訂單集合誤用同 key 回 `409 IDEMPOTENCY_CONFLICT`。
  - 完整紀錄 `created_at`、`reviewed_at`、`submitted_at`、`filled_at`、`cancelled_at`、`updated_at` 稽核時間戳；`simulate-fill` 與 `simulate-cancel` 僅限 `demo` 模式啟用。

---

## 5. FastAPI 路由總覽

| Method | Path | 說明 |
| --- | --- | --- |
| `GET` | `/health` | 健康檢查，回傳 `{"status": "ok"}` |
| `GET` | `/api/v1/meta` | 回傳執行模式 `app_mode`（`demo \| self_hosted`）、`broker` 與 `demo_reset_enabled` |
| `POST` | `/api/v1/demo/reset` | `demo` 模式專用：清空當前訪客持股與訂單並重建 5 檔範例資料 |
| `GET` | `/api/v1/market/{symbol}?cache_only=false` | 取得最新已收盤交易日、收盤價、`atr_14_pct`、`atr_50_pct`、`cache_hit`、`warnings`（`cache_only=true` 僅查全域快取，未命中回 `null`；`demo` 模式正常查詢支援快照降級） |
| `POST` | `/api/v1/calculator/compute` | 無狀態試算（不寫庫），回傳 `params_summary`、`dashboard`、`holdings`、`future_grid` |
| `GET` | `/api/v1/holdings` | 列出當前 Session 所有已儲存股票代號（依字母排序） |
| `GET` | `/api/v1/holdings/{symbol}` | 取得單一代號的策略參數、ATR 設定與持股列表 |
| `PUT` | `/api/v1/holdings/{symbol}` | 建立或更新策略參數（`realized_profit`、`base_profit_pool`、配對的 `atr_14_pct`/`atr_50_pct`、`atr_source`、`atr_date` 更新時省略則保留既有值；無任何 lot 時依 `initial_base_shares` 自動建立 `base` lot，已有 lot 時不異動既有 lot） |
| `DELETE` | `/api/v1/holdings/{symbol}` | 刪除該代號所有設定與持股 |
| `POST` | `/api/v1/holdings/{symbol}/lots` | 新增單筆持股（已有 `base` lot 再新增回 `409 BASE_LOT_EXISTS`） |
| `PUT` | `/api/v1/holdings/{symbol}/lots/{lot_id}` | 修改單筆持股（改為 `base` 且已有其他 `base` lot 回 `409 BASE_LOT_EXISTS`） |
| `DELETE` | `/api/v1/holdings/{symbol}/lots/{lot_id}` | 刪除單筆持股 |
| `POST` | `/api/v1/holdings/{symbol}/lots/{lot_id}/settle` | 執行 `grid` lot 停利結算、更新已實現獲利與底倉獲利池、併入留股並刪除已結算 lot |
| `GET` | `/api/v1/orders/broker/health` | 查詢當前 `BrokerAdapter` 連線與模式狀態 |
| `POST` | `/api/v1/orders/preview` | 預檢候選下單清單（含父子單關聯、價位驗證、預估金額與警示，不寫庫） |
| `POST` | `/api/v1/orders/queue` | 建立待審訂單佇列（`draft` 或 `pending_review`，支援父子單批次綁定） |
| `POST` | `/api/v1/orders/review` | 將 `draft` 訂單移入 `pending_review` 待審清單 |
| `POST` | `/api/v1/orders/submit` | 人工確認送單（帶 `idempotency_key` 防重送，`pending_review` → `submitted`） |
| `GET` | `/api/v1/orders` | 查詢當前 Session 訂單列表（支援 `symbol`、`status`、`order_group_id` 篩選） |
| `GET` | `/api/v1/orders/{order_id}` | 查詢單筆訂單明細與稽核時間戳 |
| `POST` | `/api/v1/orders/{order_id}/cancel` | 撤銷訂單（`draft` / `pending_review` / `submitted` → `cancelled`） |
| `POST` | `/api/v1/orders/{order_id}/reject` | 人工退回或拒單並記錄 `rejection_reason` |
| `POST` | `/api/v1/orders/{order_id}/simulate-fill` | `demo` 模式專用：模擬已送出訂單成交（`submitted` → `filled`） |
| `POST` | `/api/v1/orders/{order_id}/simulate-cancel` | `demo` 模式專用：模擬已送出訂單撤單（`submitted` → `cancelled`） |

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
- **測試範圍**：涵蓋黃金案例（`GC-01～04`、`GC-05A/B/C/G`、`GC-06`）、`API_Guards`（`GC-05D～N`）、Wilder ATR（`ATR_A_Basic`、`ATR_B_60bars`）、XNYS 日曆（盤後結束 20:00 ET / 提前收盤 17:00 ET 切點與台灣維護作業視窗）、PostgreSQL `NUMERIC` 精度／約束／交易原子性、Demo Session 隔離／TTL 清理／重置、行情快取與 `DEMO_SNAPSHOT_FALLBACK` 降級保底、Holdings CRUD 與結算，以及 `BrokerAdapter` / `MockBrokerAdapter` 父子單狀態機與冪等送單。

---

## 7. 設計決策與變更紀錄（Design Decisions）

- **2026-11-23（PR #7）追蹤緩衝 `trail_buffer_pct` 限制至百分比小數第 2 位**：
  - **背景**：券商追蹤停損／買入掛單僅能輸入至百分比小數點後兩位（如 `0.85%`）。
  - **決定**：計算 `trail_buffer_pct = trail_buffer_atr_mult × atr_14_pct` 後立即以 `ROUND_HALF_EVEN` 量化至 `0.0001`（`round_trail_pct`），後續所有公式均採用此值，API 仍維持 6 位小數字串格式以相容其他比例欄位。
- **2026-11-23（PR #8）已成交網格由低到高遞進累計底倉獲利池與保守賣價估算**：
  - **背景**：開盤前一次預掛多筆已成交網格停利單時，各層獨立試算會在獲利池接近 1 股時重複預支同一筆池金（超留），或遺漏連續停利累積出的留股；且追蹤停利回檔可能使實際賣價略低於觸發價 `take_profit_price`。
  - **決定**：
    1. 停利估算賣價改採保守期望中值 `take_profit_price × (1 − 0.5 × trail_buffer_pct)`（對稱於買入端 `buy_trigger_price × (1 + 0.5 × trail_buffer_pct)`）。
    2. 已成交 `grid` 持股依 `take_profit_price` 由低到高遞進累計底倉獲利池，每層留股後立即扣除 `retain_shares × estimated_exit_price` 再傳給下一層。
    3. `future_grid` 的 `reverse_sell` 維持以當下 `base_profit_pool` 獨立試算（因開盤前無法預知當日回檔深度）。
    4. `projected_base_pool` 統一輸出「留股後結餘池」。
- **2026-12-09 實戰模式未來加碼網格改採固定錨點與絕對層數刻度**：
  - **背景**：先前實戰模式以既有持股最低成交價 `min(price)` 作為浮動錨點，會因盤中滑價、跳空低開、部分停利或少賣留股併入底倉導致加權成本變動，使整個未來網格座標系漂移。
  - **決定**：
    1. **固定錨點**：所有網格線永遠以初始建倉基準價 `initial_price` 為錨點（`anchor_price = initial_price`），建立時間不變的固定價格座標系，不隨成交價、停利結算或留股加權成本移動。
    2. **嚴格依序固定刻度**：實戰模式已持有 `filled_grid_count` 筆網格時，未來剩餘 `remaining_grid_levels = total_grid_levels − filled_grid_count` 層直接對應絕對層數 `level = filled_grid_count + 1…total_grid_levels`，以 `buy_trigger_price = round_price(initial_price × (1 − grid_step_pct)^level)` 計算，並以剩餘步序 `step = 1…remaining_grid_levels` 幾何分配剩餘預算。
    3. **不防範重複或密集掛單**：不針對跳空低開、滑價或部分停利額外過濾價位或避免與既有成交價重疊／高於既有成交價，盤中雜訊交由追蹤限價單（Trail Limit）處理。
- **2026-12-10 交易日收盤切點改對齊盤後結束與 20:00–21:00 ET 維護休市視窗**：
  - **背景**：美股進入 23/5 交易時段且券商端（如 IBKR `STP LMT` + `Outside RTH`）啟用盤前盤後成交後，原本以正規盤收盤 + 15 分鐘（16:15 ET）作為切點時，盤後交易（16:00–20:00 ET）仍在進行，若於 16:15–20:00 ET 進行每日結算與重掛，容易與盤後成交產生競態、導致帳本與實際部位不同步。
  - **決定**：
    1. `get_latest_closed_session(now)` 改以 `session_close + 4 小時`（`AFTER_HOURS_DURATION`）判定該交易日已完全收盤：一般交易日為 **20:00 ET**，提前收盤日（13:00 ET）為 **17:00 ET**。
    2. 每日固定作業（結算 `/settle`、補登成交、重掛新單）統一安排於 **20:00–21:00 ET** 全市場維護休市 1 小時（台灣冬令 **09:00–10:00** / 夏令 **08:00–09:00**），此時 16:00 ET 正規盤收盤價與 ATR 已穩定且盤後交易完全結束。
- **2026-12-10 買入單新增止損限價欄位（`buy_stop_limit_price`）**：
  - **背景**：實務上於 IBKR 掛止損限價買單（`STP LMT`）時，除觸發價與最高買入價（止損價）外，亦須填入止損限價以保留成交緩衝。
  - **決定**：
    1. `FutureGridLevel` 與 `ReverseBuyOrder` 皆具備 `buy_stop_limit_price = round_price(buy_max_price × (1 + trail_buffer_pct))`。
    2. 以捨入後的最高買入價（止損價）再乘以 `1 + trail_buffer_pct` 並以銀行家捨入取至小數第 2 位，與系統既有由上游捨入掛單價推導下游價格的規則一致；不影響原有股數配置 `buy_shares` 與累計投入估算。
- **2026-12-10 全面重構變數與 API 欄位命名並移除舊啟動歸檔文件**：
  - **背景**：既有程式碼、API Schema、JSON 儲存格式與規格書大量沿用單字母數學代號（如 `B`、`P0`、`a`、`b`、`c`、`K`、`x`、`y`、`z`、`N`、`P_j`、`Q_j`）與不一致縮寫，降低可讀性與維護性；且早期 `docs/archive/backend_prompt.md` 已不再需要保留。
  - **決定**：
    1. 程式碼內部變數、領域模型、FastAPI 請求／回應 Schema、`holdings.json` 儲存鍵名與本規格書全面統一為具完整語意的 `snake_case` 命名（不保留舊鍵相容）；所有百分比／比例欄位統一以 `_pct` 結尾，四個 ATR 倍數參數統一以 `_atr_mult` 結尾，`FutureGridLevel` 與 `ReverseBuyOrder` 的買入價欄位命名完全對齊（`buy_trigger_price`、`buy_max_price`、`buy_stop_limit_price`）。
    2. 自專案中移除 `docs/archive/backend_prompt.md`，以本文件作為唯一規格來源。
- **2026-12-11（Milestone 1）後端全面升級至純 PostgreSQL + Demo Session 隔離 + 行情降級保底 + Async `BrokerAdapter`**：
  - **背景**：為支援公開展示作品集（Cloud Run + Cloud SQL PostgreSQL）與自架半自動下單系統，本地 JSON 檔與 `filelock` 無法提供多訪客併發隔離、交易原子性與未來券商訂單持久化能力。
  - **決定**：
    1. 全面改用 SQLAlchemy 2.0 Typed ORM + PostgreSQL 原生 `NUMERIC` + Alembic 版本化遷移，移除 `filelock` 與 JSON 儲存模式，並將 ATR 快取遷移至全域共享資料表 `atr_cache`。
    2. 導入 `APP_MODE=demo|self_hosted` 與同源 `HttpOnly Cookie` 訪客工作階段隔離（含 TTL 清理、透明自動預載 5 檔範例標的與 `POST /api/v1/demo/reset`），以及 `yfinance` 失敗時之 5 檔歷史 OHLC 快照保底（`DEMO_SNAPSHOT_FALLBACK`）。
    3. 新增全 `async` `BrokerAdapter` Protocol、`MockBrokerAdapter` 與 `/api/v1/orders/*` 人工審查佇列，提前對齊 VAG Grid 父子單結構與 `idempotency_key` 防重複送單機制，為 Milestone 2 前端與 Milestone 4 `IBKRBrokerAdapter` 奠定穩定介面。
- **2026-12-11 調高追蹤／止損緩衝預設倍數並拆分止損限價滑點參數（`stop_limit_slippage_atr_mult`）**：
  - **背景**：盤中急拉時 `0.1 ATR` 的追蹤回彈與止損價緩衝偏緊；同時止損限價與止損價共用同一係數會使限價過寬，實務上需要將「止損價緩衝」與「止損限價滑點」分開調控。
  - **決定**：
    1. 將 `trail_buffer_atr_mult` 預設值由 `0.1` 調高為 `0.15`（連同買賣追蹤緩衝、`buy_max_price` 與保守期望中值一併對齊）。
    2. 新增獨立可調參數 `stop_limit_slippage_atr_mult`（預設 `0.05`，驗證條件 `≥ 0`，同步新增 PostgreSQL `holdings.stop_limit_slippage_atr_mult` 欄位與 Alembic migration `0002_add_stop_limit_slippage`）。
    3. 買入端止損限價公式改為 `buy_stop_limit_price = round_price(buy_max_price × (1 + stop_limit_slippage_atr_mult × atr_14_pct))`，並於 `params_summary` 輸出衍生比例 `stop_limit_slippage_pct`。
