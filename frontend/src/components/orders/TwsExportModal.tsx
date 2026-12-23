import { Download, FileSpreadsheet, Loader2, ShieldCheck, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { exportTwsBasketCsv, getErrorMessage } from "../../api";
import type {
  DecimalString,
  OrderDraftRequest,
  TimeInForce,
} from "../../types/api";
import { triggerCsvDownload } from "../../utils/download";

export interface TwsExportModalProps {
  open: boolean;
  /** Either direct drafts (from Calculator) or persisted order IDs (from Order Queue) */
  drafts?: OrderDraftRequest[];
  orderIds?: string[];
  referencePrice?: DecimalString | null;
  orderCount: number;
  onExported: (filename: string, rowCount: number) => void;
  onClose: () => void;
}

export function TwsExportModal({
  open,
  drafts,
  orderIds,
  referencePrice,
  orderCount,
  onExported,
  onClose,
}: TwsExportModalProps) {
  const [timeInForce, setTimeInForce] = useState<TimeInForce>("GTC");
  const [account, setAccount] = useState("");
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setError(null);
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !exporting) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, exporting, onClose]);

  if (!open || orderCount === 0) {
    return null;
  }

  const handleDownload = async (event: FormEvent) => {
    event.preventDefault();
    setExporting(true);
    setError(null);
    try {
      const cleanedAccount = account.trim().toUpperCase();
      const res = await exportTwsBasketCsv({
        ...(drafts && drafts.length > 0 ? { orders: drafts } : {}),
        ...(orderIds && orderIds.length > 0 ? { order_ids: orderIds } : {}),
        reference_price: referencePrice || null,
        time_in_force: timeInForce,
        account: cleanedAccount || null,
      });
      triggerCsvDownload(res.filename, res.csvText);
      onExported(res.filename, res.rowCount);
      onClose();
    } catch (err) {
      setError(getErrorMessage(err, "匯出 TWS Basket CSV 失敗"));
    } finally {
      setExporting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="tws-export-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]"
      onClick={() => {
        if (!exporting) onClose();
      }}
    >
      <div
        className="w-full max-w-lg overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
              <FileSpreadsheet className="h-5 w-5" />
            </div>
            <div>
              <h2
                id="tws-export-title"
                className="text-base font-bold text-slate-900"
              >
                匯出 IBKR TWS BasketTrader (.csv)
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                即將匯出 {orderCount} 筆獨立買單（UTF-8 無 BOM · 正規時段 Rth=TRUE）
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={exporting}
            onClick={onClose}
            aria-label="關閉匯出視窗"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={(e) => void handleDownload(e)} className="space-y-4 px-6 py-5">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="tws-tif"
                className="block text-xs font-medium text-slate-700"
              >
                委託有效期限{" "}
                <span className="font-mono text-[10px] text-slate-400">
                  TimeInForce
                </span>
              </label>
              <select
                id="tws-tif"
                value={timeInForce}
                onChange={(e) => setTimeInForce(e.target.value as TimeInForce)}
                className="mt-1.5 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs font-semibold text-slate-900 focus:border-emerald-500 focus:bg-white focus:outline-none"
              >
                <option value="GTC">GTC（撤銷前有效，建議）</option>
                <option value="DAY">DAY（當日有效）</option>
              </select>
            </div>

            <div>
              <label
                htmlFor="tws-account"
                className="block text-xs font-medium text-slate-700"
              >
                IBKR 帳號（選填）{" "}
                <span className="font-mono text-[10px] text-slate-400">
                  Account
                </span>
              </label>
              <input
                id="tws-account"
                type="text"
                maxLength={24}
                value={account}
                onChange={(e) => setAccount(e.target.value.toUpperCase())}
                placeholder="留空則省略該欄"
                className="mt-1.5 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-900 uppercase placeholder:font-sans placeholder:text-slate-400 placeholder:normal-case focus:border-emerald-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/70 p-3.5 text-xs text-emerald-950">
            <div className="flex items-center gap-1.5 font-semibold">
              <ShieldCheck className="h-4 w-4 text-emerald-600" />
              <span>離線安全邊界提醒</span>
            </div>
            <ul className="mt-1.5 list-disc space-y-1 pl-5 text-[11px] text-emerald-900">
              <li>
                可調整止損追蹤買單（<code className="font-mono">STP LMT → TRAIL LIMIT</code>）已自動設定 +50% 虛設母單止損價（落於 TWS 預設 +100% 防呆上限內），避免觸發前誤成交。
              </li>
              <li>
                匯入 TWS BasketTrader 後請<strong>逐筆肉眼核對</strong>標的、股數、觸發價、止損價、限價與追蹤百分比，確認無誤再手動點擊傳遞（Transmit）。
              </li>
            </ul>
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-900"
            >
              {error}
            </div>
          )}

          <div className="flex items-center justify-end gap-2.5 border-t border-slate-100 pt-4">
            <button
              type="button"
              disabled={exporting}
              onClick={onClose}
              className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={exporting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-2xs transition-colors hover:bg-emerald-700 disabled:opacity-50"
            >
              {exporting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Download className="h-4 w-4" />
              )}
              <span>{exporting ? "產生 CSV 中…" : "下載 TWS Basket .csv"}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
