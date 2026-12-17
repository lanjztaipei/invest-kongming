import Decimal from "decimal.js";
import { KeyRound, ShieldAlert, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { getErrorMessage, submitOrders } from "../../api";
import type { OrderResponse, SubmitOrdersResponse } from "../../types/api";
import {
  formatCurrency,
  formatPrice,
  formatShares,
} from "../../utils/format";
import { SOURCE_KIND_LABELS } from "../../utils/orderMapper";

export interface SubmitConfirmModalProps {
  open: boolean;
  orders: OrderResponse[];
  brokerLabel: string;
  onSubmitted: (response: SubmitOrdersResponse) => void;
  onClose: () => void;
}

function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `zf-${crypto.randomUUID()}`;
  }
  return `zf-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function SubmitConfirmModal({
  open,
  orders,
  brokerLabel,
  onSubmitted,
  onClose,
}: SubmitConfirmModalProps) {
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const orderIdsSignature = useMemo(
    () =>
      orders
        .map((item) => item.id)
        .sort()
        .join(","),
    [orders],
  );

  // Lock a fresh idempotency_key per unique confirmation batch
  useEffect(() => {
    if (open && orders.length > 0) {
      setIdempotencyKey(generateIdempotencyKey());
      setError(null);
    }
  }, [open, orderIdsSignature, orders.length]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !submitting) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, submitting, onClose]);

  const totalEstimatedNotional = useMemo(() => {
    let total = new Decimal(0);
    for (const order of orders) {
      if (order.estimated_notional) {
        total = total.plus(order.estimated_notional);
      }
    }
    return total.toFixed(2);
  }, [orders]);

  const totalEstimatedFee = useMemo(() => {
    let total = new Decimal(0);
    for (const order of orders) {
      if (order.estimated_fee) {
        total = total.plus(order.estimated_fee);
      }
    }
    return total.toFixed(2);
  }, [orders]);

  if (!open || orders.length === 0) {
    return null;
  }

  const handleConfirmSubmit = async () => {
    setSubmitting(true);
    setError(null);
    try {
      const response = await submitOrders({
        order_ids: orders.map((item) => item.id),
        idempotency_key: idempotencyKey,
      });
      onSubmitted(response);
    } catch (err) {
      setError(getErrorMessage(err, "送出委託失敗"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="submit-confirm-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]"
      onClick={() => {
        if (!submitting) onClose();
      }}
    >
      <div
        className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-50 text-sky-600">
              <ShieldAlert className="h-5 w-5" />
            </div>
            <div>
              <h2
                id="submit-confirm-title"
                className="text-base font-bold text-slate-900"
              >
                人工最終覆核與送出委託（Human-in-the-Loop Submit）
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                即將透過 <strong className="font-mono text-slate-700">{brokerLabel}</strong>{" "}
                送出以下 {orders.length} 筆委託，請逐筆核對方向、價位與股數。
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            aria-label="關閉視窗"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-6 py-4">
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="w-full min-w-[600px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold text-slate-500">
                  <th className="px-3.5 py-2.5">標的 / 來源</th>
                  <th className="px-3 py-2.5">方向 / 單別</th>
                  <th className="px-3 py-2.5 text-right">股數</th>
                  <th className="px-3 py-2.5 text-right">觸發 / 止損 / 限價</th>
                  <th className="px-3 py-2.5 text-right">預估金額</th>
                  <th className="px-3.5 py-2.5 text-right">預估手續費</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {orders.map((order) => (
                  <tr key={order.id}>
                    <td className="px-3.5 py-2.5">
                      <span className="font-mono font-bold text-slate-900">
                        {order.symbol}
                      </span>
                      <span className="ml-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
                        {SOURCE_KIND_LABELS[order.source_kind]}
                      </span>
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                          order.side === "BUY"
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-rose-100 text-rose-800"
                        }`}
                      >
                        {order.side}
                      </span>
                      <span className="ml-1.5 font-mono font-semibold text-slate-700">
                        {order.order_type}
                      </span>
                    </td>
                    <td className="tabular-nums px-3 py-2.5 text-right font-mono font-semibold text-slate-900">
                      {formatShares(order.shares)}
                    </td>
                    <td className="tabular-nums px-3 py-2.5 text-right font-mono text-slate-700">
                      {[
                        order.trigger_price
                          ? `觸 ${formatPrice(order.trigger_price)}`
                          : null,
                        order.stop_price
                          ? `止 ${formatPrice(order.stop_price)}`
                          : null,
                        order.limit_price
                          ? `限 ${formatPrice(order.limit_price)}`
                          : null,
                      ]
                        .filter(Boolean)
                        .join(" / ")}
                    </td>
                    <td className="tabular-nums px-3 py-2.5 text-right font-mono font-semibold text-slate-900">
                      {formatCurrency(order.estimated_notional)}
                    </td>
                    <td className="tabular-nums px-3.5 py-2.5 text-right font-mono text-rose-700">
                      {order.estimated_fee !== null
                        ? formatCurrency(order.estimated_fee)
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/80 bg-slate-50 px-4 py-3 text-xs">
            <div className="flex items-center gap-2 text-slate-600">
              <KeyRound className="h-4 w-4 text-slate-400" />
              <span>防重複送單冪等鍵：</span>
              <code className="rounded bg-white px-2 py-0.5 font-mono text-[11px] text-slate-800 ring-1 ring-slate-200">
                {idempotencyKey}
              </code>
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <div>
                <span className="text-slate-500">總預估名目金額：</span>
                <strong className="tabular-nums font-mono text-sm font-bold text-slate-900">
                  {formatCurrency(totalEstimatedNotional)}
                </strong>
              </div>
              <div>
                <span className="text-slate-500">總預估手續費：</span>
                <strong className="tabular-nums font-mono text-sm font-bold text-rose-700">
                  {formatCurrency(totalEstimatedFee)}
                </strong>
              </div>
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-900"
            >
              {error}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2.5 border-t border-slate-100 bg-white px-6 py-4">
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            返回修改
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={() => void handleConfirmSubmit()}
            className="rounded-lg bg-sky-600 px-5 py-2 text-sm font-semibold text-white shadow-2xs transition-colors hover:bg-sky-700 disabled:opacity-50"
          >
            {submitting
              ? "送單處理中…"
              : `確認送出 ${orders.length} 筆委託`}
          </button>
        </div>
      </div>
    </div>
  );
}
