import {
  CheckCircle2,
  Clock,
  Loader2,
  Play,
  X,
  XCircle,
} from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import {
  cancelOrder,
  fetchOrder,
  getErrorMessage,
  markOrdersPendingReview,
  rejectOrder,
  simulateCancelOrder,
  simulateFillOrder,
} from "../../api";
import type { OrderResponse } from "../../types/api";
import {
  formatCurrency,
  formatDateTime,
  formatPercent,
  formatPrice,
  formatShares,
} from "../../utils/format";
import {
  ORDER_STATUS_META,
  SOURCE_KIND_LABELS,
} from "../../utils/orderMapper";

export interface OrderDetailDrawerProps {
  orderId: string | null;
  initialFocus: "overview" | "reject" | "simulate_fill";
  isDemoMode: boolean;
  onOrderUpdated: (order: OrderResponse, actionLabel: string) => void;
  onClose: () => void;
}

export function OrderDetailDrawer({
  orderId,
  initialFocus,
  isDemoMode,
  onOrderUpdated,
  onClose,
}: OrderDetailDrawerProps) {
  const [order, setOrder] = useState<OrderResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionBusy, setActionBusy] = useState(false);

  const [rejectReason, setRejectReason] = useState("");
  const [fillPrice, setFillPrice] = useState("");
  const [fillShares, setFillShares] = useState("");
  const [fillActualFee, setFillActualFee] = useState("");

  useEffect(() => {
    if (!orderId) {
      setOrder(null);
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setRejectReason("");

    fetchOrder(orderId, controller.signal)
      .then((res) => {
        if (cancelled) return;
        setOrder(res);
        setFillPrice(
          res.limit_price ?? res.stop_price ?? res.trigger_price ?? "",
        );
        setFillShares(String(res.shares));
        setFillActualFee(res.estimated_fee ?? "");
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (!cancelled) {
          setError(getErrorMessage(err, "無法載入委託明細"));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [orderId]);

  useEffect(() => {
    if (!orderId) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !actionBusy) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [orderId, actionBusy, onClose]);

  if (!orderId) {
    return null;
  }

  const handleReject = async (event: FormEvent) => {
    event.preventDefault();
    if (!order) return;
    const reason = rejectReason.trim();
    if (!reason) {
      setError("請輸入退回或拒單原因");
      return;
    }
    setActionBusy(true);
    setError(null);
    try {
      const updated = await rejectOrder(order.id, { reason });
      setOrder(updated);
      onOrderUpdated(updated, "已退回委託");
    } catch (err) {
      setError(getErrorMessage(err, "退回委託失敗"));
    } finally {
      setActionBusy(false);
    }
  };

  const handleSimulateFill = async (event: FormEvent) => {
    event.preventDefault();
    if (!order) return;
    setActionBusy(true);
    setError(null);
    try {
      const trimmedPrice = fillPrice.trim();
      const trimmedShares = fillShares.trim();
      const trimmedFee = fillActualFee.trim();
      const updated = await simulateFillOrder(order.id, {
        filled_price: trimmedPrice || null,
        filled_shares: trimmedShares ? Number(trimmedShares) : null,
        actual_fee: trimmedFee || null,
      });
      setOrder(updated);
      onOrderUpdated(updated, "已模擬成交");
    } catch (err) {
      setError(getErrorMessage(err, "模擬成交失敗"));
    } finally {
      setActionBusy(false);
    }
  };

  const handleSimpleAction = async (
    action: "review" | "cancel" | "simulate_cancel",
  ) => {
    if (!order) return;
    setActionBusy(true);
    setError(null);
    try {
      if (action === "review") {
        const res = await markOrdersPendingReview({ order_ids: [order.id] });
        const updated = res.orders[0];
        if (updated) {
          setOrder(updated);
          onOrderUpdated(updated, "已移入待審清單");
        }
      } else if (action === "cancel") {
        const updated = await cancelOrder(order.id);
        setOrder(updated);
        onOrderUpdated(updated, "已撤銷委託");
      } else {
        const updated = await simulateCancelOrder(order.id);
        setOrder(updated);
        onOrderUpdated(updated, "已模擬撤單");
      }
    } catch (err) {
      setError(getErrorMessage(err, "更新委託狀態失敗"));
    } finally {
      setActionBusy(false);
    }
  };

  const statusMeta = order ? ORDER_STATUS_META[order.status] : null;
  const canCancelOrReject =
    order !== null &&
    (order.status === "draft" ||
      order.status === "pending_review" ||
      order.status === "submitted");

  const auditSteps = order
    ? [
        { label: "建立草稿 / 入列（created_at）", time: order.created_at },
        { label: "完成人工覆核（reviewed_at）", time: order.reviewed_at },
        { label: "人工確認送單（submitted_at）", time: order.submitted_at },
        { label: "成交確認（filled_at）", time: order.filled_at },
        { label: "撤銷紀錄（cancelled_at）", time: order.cancelled_at },
        { label: "最後更新（updated_at）", time: order.updated_at },
      ]
    : [];

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="委託明細與審計紀錄"
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/35 backdrop-blur-[2px]"
      onClick={() => {
        if (!actionBusy) onClose();
      }}
    >
      <div
        className="flex h-full w-full max-w-lg flex-col border-l border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
          <div>
            <h2 className="text-base font-bold text-slate-900">
              委託明細與審計紀錄（Order Audit）
            </h2>
            {order && (
              <p className="mt-0.5 font-mono text-[11px] text-slate-400">
                ID: {order.id}
              </p>
            )}
          </div>
          <button
            type="button"
            disabled={actionBusy}
            onClick={onClose}
            aria-label="關閉側欄"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {loading ? (
            <div className="flex min-h-[200px] items-center justify-center text-slate-500">
              <Loader2 className="h-6 w-6 animate-spin text-sky-600" />
            </div>
          ) : order && statusMeta ? (
            <>
              {/* Header badges */}
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xl font-bold text-slate-900">
                  {order.symbol}
                </span>
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${statusMeta.badgeClass}`}
                >
                  {statusMeta.label} ({statusMeta.en})
                </span>
                <span
                  className={`rounded px-2 py-0.5 font-mono text-xs font-bold ${
                    order.side === "BUY"
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-rose-100 text-rose-800"
                  }`}
                >
                  {order.side} {order.order_type}
                </span>
              </div>

              {error && (
                <div
                  role="alert"
                  className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-900"
                >
                  {error}
                </div>
              )}

              {/* Order Specs */}
              <dl className="grid grid-cols-2 gap-3 rounded-2xl border border-slate-200/80 bg-slate-50/70 p-4 text-xs">
                <div>
                  <dt className="text-slate-500">掛單來源</dt>
                  <dd className="mt-0.5 font-semibold text-slate-900">
                    {SOURCE_KIND_LABELS[order.source_kind]}
                    {order.grid_level !== null ? ` (L${order.grid_level})` : ""}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">委託股數 / 預估金額</dt>
                  <dd className="tabular-nums mt-0.5 font-mono font-semibold text-slate-900">
                    {formatShares(order.shares)} 股 ·{" "}
                    {formatCurrency(order.estimated_notional)}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">觸發價 trigger_price</dt>
                  <dd className="tabular-nums mt-0.5 font-mono text-slate-900">
                    {formatPrice(order.trigger_price)}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">止損價 / 限價</dt>
                  <dd className="tabular-nums mt-0.5 font-mono text-slate-900">
                    {formatPrice(order.stop_price)} /{" "}
                    {formatPrice(order.limit_price)}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">追蹤緩衝 trail_pct</dt>
                  <dd className="tabular-nums mt-0.5 font-mono text-slate-900">
                    {formatPercent(order.trail_pct)}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">盤前盤後 outside_rth</dt>
                  <dd className="mt-0.5 font-mono text-slate-900">
                    {order.outside_rth ? "true（啟用）" : "false（僅正規盤）"}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">券商 / Broker Order ID</dt>
                  <dd className="mt-0.5 font-mono text-slate-800">
                    {order.broker_name} / {order.broker_order_id ?? "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">實際成交</dt>
                  <dd className="tabular-nums mt-0.5 font-mono font-semibold text-emerald-700">
                    {order.filled_price
                      ? `${formatPrice(order.filled_price)} × ${formatShares(order.filled_shares)} 股`
                      : "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">預估手續費 estimated_fee</dt>
                  <dd className="tabular-nums mt-0.5 font-mono text-slate-900">
                    {order.estimated_fee !== null
                      ? formatCurrency(order.estimated_fee)
                      : "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">實際手續費 actual_fee</dt>
                  <dd className="tabular-nums mt-0.5 font-mono font-semibold text-rose-700">
                    {order.actual_fee !== null
                      ? formatCurrency(order.actual_fee)
                      : "—"}
                  </dd>
                </div>
                {order.order_group_id && (
                  <div className="col-span-2">
                    <dt className="text-slate-500">父子單群組 ID</dt>
                    <dd className="mt-0.5 font-mono text-[11px] break-all text-slate-700">
                      {order.order_group_id}
                      {order.parent_order_id && (
                        <span className="block text-slate-400">
                          parent_order_id: {order.parent_order_id}
                        </span>
                      )}
                    </dd>
                  </div>
                )}
                {order.idempotency_key && (
                  <div className="col-span-2">
                    <dt className="text-slate-500">冪等鍵 idempotency_key</dt>
                    <dd className="mt-0.5 font-mono text-[11px] break-all text-slate-700">
                      {order.idempotency_key}
                    </dd>
                  </div>
                )}
                {order.rejection_reason && (
                  <div className="col-span-2 rounded-lg bg-rose-50 p-2.5 text-rose-900">
                    <dt className="font-semibold">退回／拒單原因</dt>
                    <dd className="mt-0.5">{order.rejection_reason}</dd>
                  </div>
                )}
              </dl>

              {/* Demo Mode Simulate Fill / Cancel */}
              {isDemoMode && order.status === "submitted" && (
                <section
                  className={`rounded-2xl border p-4 ${
                    initialFocus === "simulate_fill"
                      ? "border-emerald-400 bg-emerald-50/70 ring-2 ring-emerald-200"
                      : "border-emerald-200 bg-emerald-50/40"
                  }`}
                >
                  <h3 className="flex items-center gap-1.5 text-xs font-bold text-emerald-900">
                    <Play className="h-3.5 w-3.5 text-emerald-600" />
                    <span>Demo 模式：模擬券商成交 / 撤單</span>
                  </h3>
                  <form
                    onSubmit={(e) => void handleSimulateFill(e)}
                    className="mt-3 space-y-3"
                  >
                    <div className="grid grid-cols-3 gap-2.5">
                      <div>
                        <label
                          htmlFor="sim-fill-price"
                          className="block text-[11px] font-medium text-slate-700"
                        >
                          成交價（選填）
                        </label>
                        <input
                          id="sim-fill-price"
                          type="number"
                          step="0.01"
                          value={fillPrice}
                          onChange={(e) => setFillPrice(e.target.value)}
                          className="tabular-nums mt-1 w-full rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="sim-fill-shares"
                          className="block text-[11px] font-medium text-slate-700"
                        >
                          成交股數（選填）
                        </label>
                        <input
                          id="sim-fill-shares"
                          type="number"
                          step="1"
                          min="1"
                          max={order.shares}
                          value={fillShares}
                          onChange={(e) => setFillShares(e.target.value)}
                          className="tabular-nums mt-1 w-full rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="sim-fill-fee"
                          className="block text-[11px] font-medium text-slate-700"
                        >
                          實際手續費 ($)
                        </label>
                        <input
                          id="sim-fill-fee"
                          type="number"
                          step="0.01"
                          min="0"
                          placeholder={order.estimated_fee ?? "0.00"}
                          value={fillActualFee}
                          onChange={(e) => setFillActualFee(e.target.value)}
                          className="tabular-nums mt-1 w-full rounded-lg border border-emerald-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 focus:border-emerald-500 focus:outline-none"
                        />
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="submit"
                        disabled={actionBusy}
                        className="flex-1 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                      >
                        確認模擬成交（filled）
                      </button>
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() =>
                          void handleSimpleAction("simulate_cancel")
                        }
                        className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                      >
                        模擬撤單
                      </button>
                    </div>
                  </form>
                </section>
              )}

              {/* Draft -> Pending Review or Cancel / Reject */}
              {canCancelOrReject && (
                <section
                  className={`space-y-3 rounded-2xl border p-4 ${
                    initialFocus === "reject"
                      ? "border-rose-300 bg-rose-50/60 ring-2 ring-rose-100"
                      : "border-slate-200 bg-white"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-800">
                      人工審查操作
                    </span>
                    <div className="flex items-center gap-2">
                      {order.status === "draft" && (
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={() => void handleSimpleAction("review")}
                          className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          <span>移入待審</span>
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() => void handleSimpleAction("cancel")}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                      >
                        <XCircle className="h-3.5 w-3.5 text-slate-500" />
                        <span>撤銷委託</span>
                      </button>
                    </div>
                  </div>

                  <form
                    onSubmit={(e) => void handleReject(e)}
                    className="flex items-center gap-2 border-t border-slate-100 pt-3"
                  >
                    <input
                      type="text"
                      value={rejectReason}
                      onChange={(e) => setRejectReason(e.target.value)}
                      placeholder="輸入退回／拒單原因（例如：今日重大財報暫緩）"
                      className="flex-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 focus:border-rose-400 focus:bg-white focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={actionBusy || !rejectReason.trim()}
                      className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                    >
                      退回
                    </button>
                  </form>
                </section>
              )}

              {/* Audit Timeline */}
              <section>
                <h3 className="flex items-center gap-1.5 text-xs font-bold text-slate-800">
                  <Clock className="h-3.5 w-3.5 text-slate-400" />
                  <span>稽核時間軸（Audit Timestamps）</span>
                </h3>
                <ol className="mt-3 space-y-2.5 border-l-2 border-slate-200 pl-4">
                  {auditSteps.map((step) => (
                    <li key={step.label} className="relative text-xs">
                      <span
                        className={`absolute top-1 -left-[21px] h-2.5 w-2.5 rounded-full border-2 border-white ${
                          step.time ? "bg-sky-600" : "bg-slate-300"
                        }`}
                      />
                      <div className="font-medium text-slate-700">
                        {step.label}
                      </div>
                      <div className="font-mono text-[11px] text-slate-500">
                        {step.time ? formatDateTime(step.time) : "—"}
                      </div>
                    </li>
                  ))}
                </ol>
              </section>
            </>
          ) : (
            <p className="text-xs text-rose-700">{error ?? "找不到此筆委託"}</p>
          )}
        </div>
      </div>
    </div>
  );
}
