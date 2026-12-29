# Invest Kongming（孔明）GCP Cloud Run + Cloud SQL 公開 Demo 部署指引

本文件提供從零開始將 `invest-kongming` 單容器公開 Demo（`APP_MODE=demo`）部署至 **Google Cloud Run** 與 **Cloud SQL for PostgreSQL** 的完整步驟與成本控管建議。

---

## 架構總覽

- **單容器同源部署**：`Dockerfile` 以 Multi-stage Build 將 React/Vite 靜態檔打包至 `/app/static`，由同一個 FastAPI（Uvicorn）服務託管前端與 `/api/v1/*`，免除跨網域 Cookie 問題，並於啟動時自動執行 `alembic upgrade head`。
- **安全連線**：Cloud Run 透過內建 Cloud SQL Auth Proxy（Unix Domain Socket `/cloudsql/PROJECT:REGION:INSTANCE`）加密連接 PostgreSQL，資料庫不需開啟公網 IP。
- **密鑰管理**：`DATABASE_URL` 存放於 Secret Manager，透過最小權限 Service Account 在執行期注入。
- **零冷啟動展示**：`--min-instances=1`、`--memory=1Gi`、`--max-instances=2`，確保作品集隨時可即時互動；同時預設 `DB_POOL_SIZE=3`、`DB_MAX_OVERFLOW=4`（最多 `2 × 7 = 14` 條連線），避免超過 `db-f1-micro` 的連線數上限。

---

## Step 0：先設定 GCP Billing Budget Alert（強烈建議）

在建立任何雲端資源前，先到 GCP Console 設定預算告警，避免忘記關機或異常流量造成意外帳單：

1. 開啟 **GCP Console → Billing（帳單）→ Budgets & alerts（預算與快訊）→ Create Budget**。
2. 範圍選擇本專案（或整個帳單帳戶），設定每月預算金額（例如 **US$25** 或等值新台幣）。
3. 告警門檻保留預設 **50%、90%、100%**（可勾選 Actual 與 Forecasted），並勾選寄送 Email 給帳單管理員。
4. 點選 **Finish** 儲存。

> **規格與成本控管提醒**：
> - `min-instances=1` + `1Gi` RAM（Cloud Run 常駐 1 個執行個體）與 Cloud SQL `db-f1-micro`（10 GB SSD）會產生**持續性月費**（實際費率依 GCP 區域如 `asia-east1` 或 `us-central1` 與免費額度而定）。
> - 建議在「求職／展示期間」維持 `min-instances=1` 以獲得零冷啟動體驗；**展示期結束後**，可執行文末「節省成本／暫停服務」指令將 Cloud Run 改為 `--min-instances=0` 並停止 Cloud SQL 實例。

---

## Step 1：安裝與登入 `gcloud` CLI

1. 安裝 [Google Cloud CLI (`gcloud`)](https://cloud.google.com/sdk/docs/install)。
2. 登入並設定專案：

```bash
gcloud auth login
gcloud config set project YOUR_PROJECT_ID
```

> **Windows 使用者提示**：本指南的 Bash 指令可直接在 **Git Bash**、**WSL** 或瀏覽器內的 **GCP Cloud Shell** 執行。

---

## Step 2：首次環境建置（One-time Setup）

以下步驟在同一個 GCP 專案內**只需執行一次**。請先在終端機設定變數（將 `YOUR_PROJECT_ID` 與密碼替換為你的實際值）：

```bash
export PROJECT_ID="YOUR_PROJECT_ID"
export REGION="asia-east1"                  # 台灣低延遲；亦可改用 us-central1
export AR_REPO="invest-kongming"
export SERVICE_NAME="invest-kongming"
export SQL_INSTANCE_NAME="invest-kongming-pg"
export DB_NAME="invest_kongming"
export DB_USER="kongming_app"
export DATABASE_URL_SECRET="invest-kongming-database-url"
export SA_NAME="invest-kongming-runner"
export SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
```

### 2.1 啟用必要的 GCP APIs

```bash
gcloud services enable \
  run.googleapis.com \
  sqladmin.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  secretmanager.googleapis.com \
  --project "${PROJECT_ID}"
```

### 2.2 建立 Artifact Registry Docker 倉庫

```bash
gcloud artifacts repositories create "${AR_REPO}" \
  --repository-format=docker \
  --location="${REGION}" \
  --description="Invest Kongming container images" \
  --project "${PROJECT_ID}"
```

> 建議之後可在 Artifact Registry Console 為此倉庫加上 Cleanup Policy（僅保留最近 5 個映像版本），避免舊映像長期累積儲存費。

### 2.3 建立 Cloud SQL PostgreSQL 16 實例、資料庫與使用者

```bash
# 建立輕量級 PostgreSQL 16 實例（約需 3~5 分鐘）
gcloud sql instances create "${SQL_INSTANCE_NAME}" \
  --database-version=POSTGRES_16 \
  --tier=db-f1-micro \
  --edition=ENTERPRISE \
  --region="${REGION}" \
  --storage-size=10GB \
  --storage-type=SSD \
  --project "${PROJECT_ID}"

# 建立資料庫
gcloud sql databases create "${DB_NAME}" \
  --instance="${SQL_INSTANCE_NAME}" \
  --project "${PROJECT_ID}"

# 產生純英數高強度密碼（避免特殊字元造成 URL 編碼問題）
export DB_PASSWORD="$(openssl rand -hex 24)"

# 建立應用程式專用資料庫使用者
gcloud sql users create "${DB_USER}" \
  --instance="${SQL_INSTANCE_NAME}" \
  --password="${DB_PASSWORD}" \
  --project "${PROJECT_ID}"

# 取得完整 Cloud SQL Connection Name（格式：PROJECT:REGION:INSTANCE）
export CLOUD_SQL_INSTANCE="$(gcloud sql instances describe "${SQL_INSTANCE_NAME}" \
  --project "${PROJECT_ID}" \
  --format='value(connectionName)')"
echo "CLOUD_SQL_INSTANCE=${CLOUD_SQL_INSTANCE}"
```

### 2.4 將 Unix Socket 格式的 `DATABASE_URL` 存入 Secret Manager

`invest-kongming` 後端已原生支援 Cloud SQL Unix Socket 連線字串格式：
`postgresql+psycopg://USER:PASSWORD@/DB_NAME?host=/cloudsql/PROJECT:REGION:INSTANCE`

```bash
# 建立 Secret
gcloud secrets create "${DATABASE_URL_SECRET}" \
  --replication-policy="automatic" \
  --project "${PROJECT_ID}"

# 寫入第一個版本（使用 printf '%s' 避免多餘換行符號）
printf '%s' "postgresql+psycopg://${DB_USER}:${DB_PASSWORD}@/${DB_NAME}?host=/cloudsql/${CLOUD_SQL_INSTANCE}" \
  | gcloud secrets versions add "${DATABASE_URL_SECRET}" \
    --data-file=- \
    --project "${PROJECT_ID}"

# 用完立即從目前 shell 清除明文密碼
unset DB_PASSWORD
```

### 2.5 建立專用 Service Account 並授予最小權限

```bash
# 建立 Cloud Run 專用執行身分
gcloud iam service-accounts create "${SA_NAME}" \
  --display-name="Invest Kongming Cloud Run Runtime" \
  --project "${PROJECT_ID}"

# 允許連接 Cloud SQL
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/cloudsql.client"

# 僅允許讀取 DATABASE_URL 這一個 Secret
gcloud secrets add-iam-policy-binding "${DATABASE_URL_SECRET}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/secretmanager.secretAccessor" \
  --project "${PROJECT_ID}"
```

---

## Step 3：執行部署腳本與鎖定 `CORS_ORIGINS`

### 3.1 首次部署

在專案根目錄執行 [deploy/cloudrun-deploy.sh](../deploy/cloudrun-deploy.sh)：

```bash
PROJECT_ID="${PROJECT_ID}" \
REGION="${REGION}" \
AR_REPO="${AR_REPO}" \
SERVICE_NAME="${SERVICE_NAME}" \
CLOUD_SQL_INSTANCE="${CLOUD_SQL_INSTANCE}" \
DATABASE_URL_SECRET="${DATABASE_URL_SECRET}" \
SERVICE_ACCOUNT="${SA_EMAIL}" \
./deploy/cloudrun-deploy.sh
```

腳本會依序完成：
1. 透過 Cloud Build 在雲端建置 `Dockerfile` 並推送至 Artifact Registry（以 Git short SHA 標記版本）。
2. 部署至 Cloud Run（`ENV=prod`、`APP_MODE=demo`、`RUN_MIGRATIONS=true`、`FORWARDED_ALLOW_IPS=*`、`--min-instances=1`、`--max-instances=2`、`--memory=1Gi`、`--add-cloudsql-instances`、`--set-secrets="DATABASE_URL=..."`、`--allow-unauthenticated`）。
3. 印出公開 HTTPS 網址並驗證 `/health`。

### 3.2 CORS 設定說明（單容器同源預設已收緊）

在 `ENV=prod` 且未設定 `CORS_ORIGINS` 時，後端預設為**空清單（僅允許單容器同源，不開放任何跨站 CORS）**，無需額外設定即可安全對外提供服務。

僅當未來需要讓**外部獨立網域前端**跨站呼叫此 API 時，再透過以下指令顯式設定 `CORS_ORIGINS`（須為 `http(s)://host[:port]`，不可帶結尾斜線或萬用字元 `*`）：

```bash
export SERVICE_URL="$(gcloud run services describe "${SERVICE_NAME}" \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --format='value(status.url)')"

gcloud run services update "${SERVICE_NAME}" \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --update-env-vars "^@^CORS_ORIGINS=${SERVICE_URL}"
```

之後每次重新部署程式碼，只要一併帶入 `CORS_ORIGINS="${SERVICE_URL}"` 執行 `./deploy/cloudrun-deploy.sh` 即可。

---

## Step 4：上線後驗證清單

```bash
# 1. 健康檢查
curl -fsS "${SERVICE_URL}/health"

# 2. 確認執行模式為 demo（含 Demo 重置開關）
curl -fsS "${SERVICE_URL}/api/v1/meta"

# 3. 確認首次造訪自動預載 5 檔範例持股並核發 Secure + HttpOnly + SameSite=Lax Cookie
curl -i "${SERVICE_URL}/api/v1/holdings"

# 4. 確認 SPA 首頁與子路由 F5 重整皆回傳 200 HTML（不 404）
curl -I "${SERVICE_URL}/"
curl -I "${SERVICE_URL}/holdings"

# 5. 確認不存在的 API 路徑仍回傳標準 JSON 404
curl -i "${SERVICE_URL}/api/v1/unknown"
```

在瀏覽器開啟 `${SERVICE_URL}`，測試：
- 頂部模式徽章顯示 `Cloud Demo` 與「重置範例資料」按鈕。
- 檢視 5 檔預載持股（`AAPL`、`GOOGL`、`MSFT`、`NVDA`、`GLDM`）與 Recharts 網格視覺化。
- 試算 → 勾選接刀買單 → 匯出 IBKR TWS `.csv` → 切換至持股管理頁面做 CRUD → 重整頁面（F5）確認資料與路由皆正常。
- 開啟無痕視窗確認不同訪客擁有各自隔離的 Demo 資料空間。

---

## 常見排錯與維運指令

### 檢視 Cloud Run 即時日誌

```bash
gcloud run services logs read "${SERVICE_NAME}" \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --limit 100
```

### 常見問題排查

- **啟動失敗 / `alembic upgrade head` 逾時**：
  - 檢查 Service Account 是否具備 `roles/cloudsql.client` 與 `roles/secretmanager.secretAccessor`。
  - 確認 Secret 內容開頭為 `postgresql+psycopg://`、使用 `?host=/cloudsql/...` 且沒有多餘引號或未跳脫的特殊密碼字元。
- **瀏覽器沒存到 Demo Cookie**：
  - 確認透過 Cloud Run 產生的 `https://` 網址同源存取（`ENV=prod` 會啟用 `Secure` Cookie）。
- **Yahoo Finance 遭遇雲端 IP 429 限流**：
  - `APP_MODE=demo` 已內建 5 檔範例標的歷史 OHLC 快照，會自動降級回傳 `DEMO_SNAPSHOT_FALLBACK` 警示而不中斷畫面。

### 節省成本／暫停展示

展示期結束後，若想把常駐費用降至最低：

```bash
# 1. 將 Cloud Run 改為無流量時縮減至 0（允許冷啟動）
gcloud run services update "${SERVICE_NAME}" \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --min-instances=0

# 2. 暫停 Cloud SQL 實例（停止運算計費，僅保留極低儲存費）
gcloud sql instances patch "${SQL_INSTANCE_NAME}" \
  --activation-policy=NEVER \
  --project "${PROJECT_ID}"
```

需要重新展示時，將 `--activation-policy=ALWAYS` 與 `--min-instances=1` 改回即可。
