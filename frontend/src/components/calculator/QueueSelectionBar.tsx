import {
  ArrowRight,
  CheckSquare,
  ClipboardPlus,
  Download,
  Loader2,
  Square,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { getErrorMessage, previewOrders, queueOrders } from "../../api";
import type {
  CalculatorComputeResponse,
  DecimalString,
  OrderPreviewResponse,
  QueueInitialStatus,
} from "../../types/api";
import {
  formatCurrency,
  formatPercent,
  formatPrice,
  formatShares,
} from "../../utils/format";
import {
  buildOrderCandidates,
  collectSelectedDrafts,
  SOURCE_KIND_LABELS,
} from "../../utils/orderMapper";
import { TwsExportModal } from "../orders/TwsExportModal";

export interface QueueSelectionBarProps {
  result: CalculatorComputeResponse;
  currentPrice?: DecimalString | null;
  selectedKeys: ReadonlySet<string>;
  onSelectAll: (keys: string[]) => void;
  onClearSelection: () => void;
  onQueued: (count: number) => void;
  onExportedCsv?: (filename: string, rowCount: number) => void;
}

export function QueueSelectionBar({
  result,
  currentPrice,
  selectedKeys,
  onSelectAll,
  onClearSelection,
  onQueued,
  onExportedCsv,
}: QueueSelectionBarProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const [initialStatus, setInitialStatus] =
    useState<QueueInitialStatus>("pending_review");
  const [preview, setPreview] = useState<OrderPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [queueing, setQueueing] = useState(false);

  const allCandidates = useMemo(() => buildOrderCandidates(result), [result]);
  const allKeys = useMemo(
    () => allCandidates.map((item) => item.key),
    [allCandidates],
  );

  const selectedDrafts = useMemo(
    () => collectSelectedDrafts(result, selectedKeys),
    [result, selectedKeys],
  );

  const allSelected =
    allKeys.length > 0 && allKeys.every((key) => selectedKeys.has(key));

  useEffect(() => {
    if (!modalOpen || selectedDrafts.length === 0) {
      return;
    }
    let cancelled = false;
    setPreviewLoading(true);
    setPreviewError(null);

    previewOrders({ orders: selectedDrafts })
      .then((res) => {
        if (!cancelled) {
          setPreview(res);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setPreview(null);
          setPreviewError(getErrorMessage(err, "委託預檢失敗"));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setPreviewLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [modalOpen, selectedDrafts]);

  useEffect(() => {
    if (!modalOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !queueing) {
        setModalOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [modalOpen, queueing]);

  if (allCandidates.length === 0) {
    return null;
  }

  const handleConfirmQueue = async () => {
    if (selectedDrafts.length === 0) return;
    setQueueing(true);
    setPreviewError(null);
    try {
      const res = await queueOrders({
        orders: selectedDrafts,
        initial_status: initialStatus,
      });
      setModalOpen(false);
      onClearSelection();
      onQueued(res.orders.length);
    } catch (err) {
      setPreviewError(getErrorMessage(err, "加入待審佇列失敗"));
    } finally {
      setQueueing(false);
    }
  };

  return (
    <>
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-sky-200/80 bg-sky-50/70 px-4 py-3 shadow-2xs sm:px-5">
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <span className="font-bold text-slate-900">
            獨立買單勾選（正規交易時段 RTH）
          </span>
          <span className="text-slate-600">
            已勾選{" "}
            <strong className="tabular-nums font-mono text-sky-800">
              {selectedDrafts.length}
            </strong>{" "}
            筆獨立買單
          </span>
          <button
            type="button"
            onClick={() =>
              allSelected ? onClearSelection() : onSelectAll(allKeys)
            }
            className="inline-flex items-center gap-1 rounded-md border border-sky-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 transition-colors hover:bg-sky-50"
          >
            {allSelected ? (
              <>
                <Square className="h-3.5 w-3.5 text-slate-400" />
                <span>取消全選</span>
              </>
            ) : (
              <>
                <CheckSquare className="h-3.5 w-3.5 text-sky-600" />
                <span>全選可掛買單 ({allKeys.length} 筆)</span>
              </>
            )}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={selectedDrafts.length === 0}
            onClick={() => setExportModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white shadow-2xs transition-colors hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Download className="h-4 w-4" />
            <span>匯出 TWS .csv</span>
          </button>

          <button
            type="button"
            disabled={selectedDrafts.length === 0}
            onClick={() => setModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white shadow-2xs transition-colors hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <ClipboardPlus className="h-4 w-4 text-sky-400" />
            <span>預檢並送入待審佇列</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </section>

      <TwsExportModal
        open={exportModalOpen}
        drafts={selectedDrafts}
        referencePrice={currentPrice || result.dashboard.anchor_price}
        orderCount={selectedDrafts.length}
        onExported={(filename, rowCount) => {
          onExportedCsv?.(filename, rowCount);
        }}
        onClose={() => setExportModalOpen(false)}
      />

      {/* Order Preview & Queue Modal */}
      {modalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="order-preview-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]"
          onClick={() => {
            if (!queueing) setModalOpen(false);
          }}
        >
          <div
            className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-6 py-4">
              <div>
                <h2
                  id="order-preview-title"
                  className="text-base font-bold text-slate-900"
                >
                  買單預檢與加入審查佇列（Order Preview）
                </h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  所有委託皆對齊美股正規交易時段（Rth=TRUE）；此步驟僅寫入待審佇列，<strong>尚不會</strong>實際送出
                </p>
              </div>
              <button
                type="button"
                disabled={queueing}
                onClick={() => setModalOpen(false)}
                aria-label="關閉預檢視窗"
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Options Strip */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 bg-slate-50/80 px-6 py-3 text-xs">
              <div className="flex flex-wrap items-center gap-4">
                <span className="rounded-md border border-slate-200 bg-white px-2.5 py-1 font-mono text-[11px] font-semibold text-slate-700">
                  正規交易時段 · Rth=TRUE
                </span>

                <div className="flex items-center gap-2">
                  <span className="text-slate-500">入列初始狀態：</span>
                  <select
                    value={initialStatus}
                    onChange={(e) =>
                      setInitialStatus(e.target.value as QueueInitialStatus)
                    }
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-800 focus:border-sky-500 focus:outline-none"
                  >
                    <option value="pending_review">
                      待審查（pending_review）
                    </option>
                    <option value="draft">草稿（draft）</option>
                  </select>
                </div>
              </div>

              {preview && (
                <div className="flex flex-wrap items-center gap-4 text-right">
                  <div>
                    <span className="text-slate-500">預估總名目金額：</span>
                    <strong className="tabular-nums font-mono text-sm font-bold text-slate-900">
                      {formatCurrency(preview.total_estimated_notional)}
                    </strong>
                  </div>
                  <div>
                    <span className="text-slate-500">預估總手續費：</span>
                    <strong className="tabular-nums font-mono text-sm font-bold text-rose-700">
                      {formatCurrency(preview.total_estimated_fee)}
                    </strong>
                  </div>
                </div>
              )}
            </div>

            {/* Body */}
            <div className="flex-1 overflow-y-auto px-6 py-4">
              {previewLoading ? (
                <div className="flex min-h-[180px] flex-col items-center justify-center text-slate-500">
                  <Loader2 className="h-6 w-6 animate-spin text-sky-600" />
                  <p className="mt-2 text-xs">正在預檢獨立買單…</p>
                </div>
              ) : previewError ? (
                <div
                  role="alert"
                  className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-900"
                >
                  {previewError}
                </div>
              ) : preview ? (
                <div className="overflow-x-auto rounded-xl border border-slate-200">
                  <table className="w-full min-w-[700px] border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold text-slate-500">
                        <th className="px-3.5 py-2.5">標的 / 來源</th>
                        <th className="px-3 py-2.5">方向 / 單別</th>
                        <th className="px-3 py-2.5 text-right">股數</th>
                        <th className="px-3 py-2.5 text-right">
                          觸發 / 止損 / 限價
                        </th>
                        <th className="px-3 py-2.5 text-right">追蹤緩衝</th>
                        <th className="px-3 py-2.5 text-right">預估金額</th>
                        <th className="px-3.5 py-2.5 text-right">
                          預估手續費
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {preview.previews.map((item, idx) => (
                        <tr
                          key={`${item.symbol}-${item.source_kind}-${item.grid_level ?? idx}`}
                          className="bg-white"
                        >
                          <td className="px-3.5 py-2.5">
                            <div className="flex items-center gap-1.5">
                              <span className="font-mono font-bold text-slate-900">
                                {item.symbol}
                              </span>
                              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                                {SOURCE_KIND_LABELS[item.source_kind]}
                              </span>
                              {item.grid_level !== null && (
                                <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-white">
                                  L{item.grid_level}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-3 py-2.5">
                            <div className="flex items-center gap-1.5">
                              <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-800">
                                {item.side}
                              </span>
                              <span className="font-mono font-semibold text-slate-700">
                                {item.order_type}
                              </span>
                            </div>
                          </td>
                          <td className="tabular-nums px-3 py-2.5 text-right font-mono font-semibold text-slate-900">
                            {formatShares(item.shares)}
                          </td>
                          <td className="tabular-nums px-3 py-2.5 text-right font-mono text-slate-700">
                            {[
                              item.trigger_price
                                ? `觸 ${formatPrice(item.trigger_price)}`
                                : null,
                              item.stop_price
                                ? `止 ${formatPrice(item.stop_price)}`
                                : null,
                              item.limit_price
                                ? `限 ${formatPrice(item.limit_price)}`
                                : null,
                            ]
                              .filter(Boolean)
                              .join(" / ")}
                          </td>
                          <td className="tabular-nums px-3 py-2.5 text-right font-mono text-slate-500">
                            {item.trail_pct
                              ? formatPercent(item.trail_pct)
                              : "—"}
                          </td>
                          <td className="tabular-nums px-3 py-2.5 text-right font-mono font-semibold text-slate-900">
                            {formatCurrency(item.estimated_notional)}
                          </td>
                          <td className="tabular-nums px-3.5 py-2.5 text-right font-mono text-rose-700">
                            {formatCurrency(item.estimated_fee)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </div>

            <div className="flex items-center justify-between gap-3 border-t border-slate-100 bg-white px-6 py-4">
              <span className="text-xs text-slate-500">
                共 {selectedDrafts.length} 筆獨立買單將加入人工審查佇列
              </span>
              <div className="flex items-center gap-2.5">
                <button
                  type="button"
                  disabled={queueing}
                  onClick={() => setModalOpen(false)}
                  className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={queueing || previewLoading || !preview}
                  onClick={() => void handleConfirmQueue()}
                  className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white shadow-2xs transition-colors hover:bg-sky-700 disabled:opacity-50"
                >
                  {queueing ? "寫入佇列中…" : "確認加入下單審查佇列"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
