# Invest Kongming（孔明）

> *The tactician against the odds. A modular decision-support engine for systematic active trading. (For the strategist on the side of time, see [`invest-zhongda`](https://github.com/lanjztaipei/invest-zhongda))*

每日一次頻率的「交易掛單決策支援系統」（建議於美股盤後結束後的全市場維護休市 1 小時視窗 **20:00–21:00 ET**，即台灣冬令 **09:00–10:00** / 夏令 **08:00–09:00** 進行補登成交與重掛新買單），核心策略為 **純買入分批接刀百分比網格（Buy-Only Percentage Grid，ATR 退居唯讀參考）**。

### Why "Kongming"?

Like Kongming marching north again and again against insurmountable odds, active trading is an uphill campaign—one where fees, slippage, and market efficiency quietly tilt the math against you.

Yet the human urge to challenge the market endures. If we choose to take the field anyway, let it be with systematic discipline rather than blind guesswork.

*For the strategist who prefers to stand on the side of time and win by outlasting everyone, see [`invest-zhongda`](https://github.com/lanjztaipei/invest-zhongda).*

## 規格與文件

- **現行後端規格（Living Spec）**：[docs/backend-spec.md](docs/backend-spec.md)（完整策略公式、捨入規則、API 契約與設計決策紀錄，隨程式碼同步維護）
- **雲端部署指引（GCP Cloud Run + Cloud SQL）**：[docs/cloud-run-deploy.md](docs/cloud-run-deploy.md)（首次建置、Secret Manager、Unix Socket 連線與 Billing Budget Alert 成本控管）

## 專案架構

```text
docs/
├── backend-spec.md      # 現行後端規格與設計決策紀錄（Single Source of Truth）
└── cloud-run-deploy.md  # GCP Cloud Run + Cloud SQL 公開 Demo 部署與成本控管指引
deploy/
└── cloudrun-deploy.sh   # 參數化 Cloud Build + Cloud Run 單容器部署腳本
Dockerfile               # Multi-stage 單容器映像（Node 22 編譯前端 + Python 3.12 執行 FastAPI）
.dockerignore            # Docker build context 排除清單
backend/
├── alembic/             # Alembic 資料庫版本化遷移（0001～0004，純接刀百分比策略與獨立買單模型）
├── app/
│   ├── core/            # 純函式策略核心（Decimal prec=40、XNYS 日曆、Wilder ATR 參考、買入手續費、複利對數網格與 TWS BasketTrader CSV 匯出）
│   ├── db/              # SQLAlchemy 2.0 Typed ORM（PostgreSQL NUMERIC）與連線池
│   ├── providers/       # 行情介面、yfinance 抓取器與 Demo 歷史 OHLC 降級快照（選用唯讀參考）
│   ├── storage/         # PostgreSQL 持股管理、全域 ATR 快取與 Demo Session 隔離／TTL 清理
│   ├── brokers/         # 全 async BrokerAdapter Protocol 與 MockBrokerAdapter（獨立買單、預估／實填手續費與冪等送單）
│   ├── schemas/         # FastAPI Pydantic 請求/回應模型（Decimal 一律字串輸出）
│   ├── routers/         # /api/v1/meta、/demo/reset、/market、/calculator、/holdings、/orders
│   ├── config.py        # pydantic-settings 環境設定（ENV、APP_MODE、DATABASE_URL、STATIC_DIR 等）
│   ├── dependencies.py  # FastAPI Request-scoped 依賴注入（session_id 隔離）
│   └── main.py          # FastAPI 應用工廠、lifespan、CORS、靜態 SPA 託管與統一錯誤處理
├── tests/               # pytest 測試（PostgreSQL 實測 + 行情全 mock，涵蓋策略公式、買入手續費、API 守衛與 SPA 託管）
├── entrypoint.sh        # 容器啟動腳本（alembic upgrade head + exec uvicorn PID 1）
├── .python-version      # 鎖定 Python 版本（3.12）
├── pyproject.toml       # 專案依賴、dev 依賴與 pytest 設定（單一真相來源）
└── uv.lock              # 精確套件版本鎖定檔
frontend/
├── src/
│   ├── api/             # 同源 API Client 與各端點封裝（統一錯誤解析與 credentials: same-origin）
│   ├── components/      # 導覽列、百分比策略參數表單、Recharts 接刀階梯視覺化、持股、獨立買單審查與 TWS CSV 匯出視窗元件
│   ├── context/         # AppContext（模式徽章、Demo Session 重置、標的與待審徽章狀態）
│   ├── pages/           # 三大核心畫面：CalculatorPage、HoldingsPage、OrdersPage
│   ├── types/           # 嚴格對齊 docs/backend-spec.md 之 snake_case API 型別契約
│   └── utils/           # Decimal 格式化、買入手續費估算、ATR 一鍵建議值轉換與獨立買單映射純函式
├── vite.config.ts       # Vite 設定與 /api、/health 同源開發代理（轉發至 127.0.0.1:8000）
├── tsconfig.json        # TypeScript strict mode 設定
└── package.json         # React 19 + Vite + Tailwind CSS + Recharts + Vitest 依賴與指令
```

## 快速開始（使用 `uv`）

先確認已安裝 [uv](https://docs.astral.sh/uv/)（Windows PowerShell 安裝方式：`irm https://astral.sh/uv/install.ps1 | iex`）。

### 1. 同步虛擬環境與相依套件

```powershell
cd backend
uv sync --frozen
```

> 若在正式部署環境不需要測試工具，可改用 `uv sync --frozen --no-dev`。

#### 啟用本機 Git `pre-commit` 防護（首次設定一次即可）

```powershell
# 在專案根目錄執行
uv run --project backend pre-commit install
```

之後每次 `git commit` 都會在 1～2 秒內自動執行 `ruff` 檢查排版與基本檔案防呆（YAML/TOML/JSON 語法、誤提交私鑰或大檔等）。

### 2. 啟動本機 PostgreSQL 與執行 Alembic 遷移

```powershell
# 啟動本機開發用 PostgreSQL 16 容器
docker run -d --name invest-kongming-pg-dev `
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=invest_kongming `
  -p 127.0.0.1:5432:5432 postgres:16-alpine

# 執行版本化 Schema Migration
cd backend
uv run alembic upgrade head
```

### 3. 啟動後端服務（Uvicorn）

```powershell
cd backend
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

啟動後可開啟互動式 API 文件：`http://127.0.0.1:8000/docs`

#### 環境變數（選填）

可將專案根目錄的 `.env.example` 複製為 `.env` 進行本機設定（系統環境變數優先於 `.env`）：

```powershell
Copy-Item .env.example .env
```

或直接在終端機指定環境變數啟動：

```powershell
$env:ENV = "dev"
$env:APP_MODE = "demo"   # 或 self_hosted
$env:LOG_LEVEL = "INFO"
$env:DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/invest_kongming"
$env:CORS_ORIGINS = "http://localhost:3000,http://localhost:5173"
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 4. 啟動前端網頁（React + Vite + Tailwind CSS + Recharts）

確認已安裝 Node.js（建議 v22+）與 npm，並在另一終端機執行：

```powershell
cd frontend
npm ci
npm run dev
```

開啟 `http://127.0.0.1:5173` 即可使用完整全端介面（Vite 開發伺服器已內建 `/api` 與 `/health` 同源代理轉發至 `http://127.0.0.1:8000`，確保 `demo` 模式 `HttpOnly Cookie` 無縫運作）。

### 5. 執行前後端測試與品質檢查

#### 後端品質門禁（與 GitHub Actions CI 相同）

```powershell
cd backend
uv run ruff check app tests alembic
uv run ruff format --check app tests alembic
uv run mypy app tests
uv run alembic upgrade head
uv run alembic downgrade base
uv run alembic upgrade head
uv run alembic check
uv run pytest --cov=app -v
uv run pip-audit --strict
```

#### 前端品質門禁

```powershell
cd frontend
npm run typecheck
npm run lint
npm run test
npm run build
npm audit
```

## 單容器 Docker 本機試跑與雲端部署

### 本機單容器試跑（FastAPI 同源託管前端 SPA）

確認本機 PostgreSQL 容器 `invest-kongming-pg-dev` 已啟動後，在專案根目錄執行：

```powershell
# 1. 建置 Multi-stage 單容器映像
docker build -t invest-kongming:local .

# 2. 以 Demo 模式啟動（自動執行 alembic upgrade head 並託管前端靜態檔）
docker run -d --name invest-kongming-local `
  -p 127.0.0.1:8080:8080 `
  -e ENV=dev `
  -e APP_MODE=demo `
  -e PORT=8080 `
  -e DATABASE_URL="postgresql+psycopg://postgres:postgres@host.docker.internal:5432/invest_kongming" `
  -e CORS_ORIGINS="http://localhost:8080,http://127.0.0.1:8080" `
  invest-kongming:local
```

開啟 `http://127.0.0.1:8080` 即可使用單容器完整全端介面；驗證完畢可執行 `docker stop invest-kongming-local; docker rm invest-kongming-local` 清理容器。

### GCP Cloud Run + Cloud SQL 公開 Demo 部署

完整首次建置、Secret Manager、Unix Domain Socket 連線、Billing Budget Alert 成本控管與 [deploy/cloudrun-deploy.sh](deploy/cloudrun-deploy.sh) 使用方式，請見 [docs/cloud-run-deploy.md](docs/cloud-run-deploy.md)。

## API 端點總覽（前綴 `/api/v1`）

| Method | Path | 說明 |
| --- | --- | --- |
| `GET` | `/api/v1/meta` | 取得目前執行模式（`demo \| self_hosted`）與券商狀態 |
| `POST` | `/api/v1/demo/reset` | `demo` 模式專用：一鍵重置當前訪客範例持股與訂單 |
| `GET` | `/api/v1/market/{symbol}?cache_only=false` | 取得最新已收盤交易日收盤價與選用參考 `ATR14%` / `ATR50%`（`cache_only=true` 僅查共享快取，未命中回傳 `null`） |
| `POST` | `/api/v1/calculator/compute` | 無狀態試算直接百分比策略、買入手續費、儀表板、既有持股與未來分批接刀買單表 |
| `GET` | `/api/v1/holdings` | 列出當前 Session 所有已儲存的股票代號 |
| `GET` | `/api/v1/holdings/{symbol}` | 取得單一代號的直接百分比策略參數、買入費率設定與持股明細 |
| `PUT` | `/api/v1/holdings/{symbol}` | 建立或更新直接百分比策略參數與買入費率（無持股時依 `initial_base_shares` 自動建立含預估 `buy_fee` 底倉） |
| `DELETE` | `/api/v1/holdings/{symbol}` | 刪除該代號所有設定與持股 |
| `POST` | `/api/v1/holdings/{symbol}/lots` | 新增單筆持股（含 `buy_fee`，重複 `base` 回 `409 BASE_LOT_EXISTS`） |
| `PUT` | `/api/v1/holdings/{symbol}/lots/{lot_id}` | 修改單筆持股（含 `buy_fee`） |
| `DELETE` | `/api/v1/holdings/{symbol}/lots/{lot_id}` | 刪除單筆持股 |
| `GET` | `/api/v1/orders/broker/health` | 查詢券商適配器健康與模式狀態 |
| `POST` | `/api/v1/orders/preview` | 預檢獨立買單清單、預估金額與預估買入手續費（不寫庫） |
| `POST` | `/api/v1/orders/queue` | 建立待審獨立買單佇列（固定正規交易時段 `Rth=TRUE`） |
| `POST` | `/api/v1/orders/review` | 將 `draft` 訂單移入 `pending_review` 待審清單 |
| `POST` | `/api/v1/orders/submit` | 人工確認送單（含 `idempotency_key` 防重複送單） |
| `GET` | `/api/v1/orders` | 查詢當前 Session 訂單列表（可篩選 `symbol`、`status`） |
| `GET` | `/api/v1/orders/{order_id}` | 查詢單筆訂單明細、手續費與審計時間戳 |
| `POST` | `/api/v1/orders/{order_id}/cancel` | 撤銷訂單 |
| `POST` | `/api/v1/orders/{order_id}/reject` | 人工退回或拒單 |
| `POST` | `/api/v1/orders/{order_id}/simulate-fill` | `demo` 模式專用：模擬訂單成交（支援覆寫 `actual_fee`） |
| `POST` | `/api/v1/orders/{order_id}/simulate-cancel` | `demo` 模式專用：模擬已送出訂單撤單 |
| `POST` | `/api/v1/orders/export-tws-csv` | 產出 IBKR TWS BasketTrader 可調整止損追蹤買單 `.csv`（支援試算草稿或佇列 `order_ids`） |

## IBKR TWS BasketTrader 匯入操作指引

本系統的策略試算頁（`CalculatorPage`）與人工審查訂單佇列（`OrdersPage`）皆提供一鍵匯出 **IBKR TWS BasketTrader `.csv`** 功能（預設檔名 `kongming-basket-{SYMBOL}-{YYYYMMDD}.csv` 或多標的 `MULTI`）：

1. **挑選欲掛出的接刀買單**：
   - **路線 A（直接由試算匯出）**：在策略試算頁完成參數設定後，勾選欲掛出的底倉或未來接刀買單，點擊底部工具列「**匯出 TWS .csv**」。
   - **路線 B（由待審佇列匯出）**：先將候選買單送入「訂單審查」頁逐筆確認，勾選欲匯出的待審買單後點擊「**匯出 TWS .csv (N)**」。
2. **設定匯出選項並下載**：
   - 在彈出視窗選擇有效期 `TimeInForce`（預設 `GTC`，亦可選 `DAY`），多帳戶環境可選填 IBKR 帳號代碼 `Account`（留空則省略該欄由 TWS 自動帶入預設帳號）。
   - 點擊「**下載 TWS .csv**」取得 UTF-8 無 BOM、純逗號分隔的標準籃子檔案。
3. **於本機 IBKR TWS 匯入並逐筆核對（不會自動送出）**：
   - 登入本機 **Interactive Brokers Trader Workstation (TWS)**（建議於每日盤後全市場維護視窗 **20:00–21:00 ET** 操作）。
   - 於選單開啟 **Trading Tools → BasketTrader**，點擊 **Browse** 載入剛剛下載的 `.csv`。
   - **送單前人工核對清單**：
     - 確認標的（`Symbol` + `Exchange=SMART` + `Currency=USD`）正確解析。
     - 確認每筆可調整止損買單的 **5 個調整欄位**完整還原：`AdjOrderType=TRAIL LIMIT`、`TriggerPrice`（觸發價）、`AdjStopPrice`（最高買入價／止損價）、`AdjStopLmtPrice`（止損限價）、`AdjTrailingAmt` + `AdjustableTrailingUnit=%`。
     - 確認正規交易時段旗標 `Rth=TRUE`，且原始虛設母單 `AuxPrice`/`StopPrice`（自動設為參考價與各買價最大值之 **+50%**、`LmtPrice` 再 **+1%**）遠高於現行市價且落在 TWS 預設 +100% 價格防呆上限內。
   - 核對無誤後，由使用者本人於 TWS 介面手動點擊 **Transmit**（建議首次先於 Paper Trading 紙上帳戶或僅匯入不傳遞演練一次）。

## 為何採用離線 CSV 匯出而非自動化 API 下單（安全邊界設計）

本專案刻意不引入 `ib_async`、不連接 TWS Socket API，也不提供雲端自動真錢下單，原因如下：

- **貼合真實操作節奏**：本策略屬於每日一次盤後維護的低頻掛單流程，無毫秒級延遲需求；透過離線 `.csv` 匯入 TWS BasketTrader 即可於數十秒內完成多檔、多層接刀買單批次建立。
- **最小化攻擊面與零憑證風險**：系統不需開啟本機 TWS Socket 通訊埠（`7496/7497`）、不儲存或經手任何券商 API 金鑰／帳號憑證，即使 Web 服務公開部署於公有雲，也完全不存在「遭入侵後觸發真實資金下單」的風險。
- **強制 Human-in-the-Loop 最終確認**：每一張進入市場的真實委託，都必須由使用者在本機 TWS 畫面肉眼檢視價位、股數與調整條件後親自按下 Transmit，將「決策試算」與「資金執行」明確切開。
- **雲端與本機一致體驗**：無論是在公開展示的 Cloud Demo 模式或本機 Self-Hosted 模式，訪客與使用者皆可無縫體驗並驗證同一套 TWS `.csv` 匯出流程。
