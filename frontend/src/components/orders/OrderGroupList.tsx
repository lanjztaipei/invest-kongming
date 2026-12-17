import {
  CheckCircle2,
  Eye,
  GitBranch,
  Play,
  Send,
  XCircle,
} from "lucide-react";
import { useMemo } from "react";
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

export interface OrderGroupListProps {
  orders: OrderResponse[];
  isDemoMode: boolean;
  selectedOrderIds: ReadonlySet<string>;
  busyOrderId: string | null;
  onToggleOrder: (orderId: string) => void;
  onToggleOrders: (orderIds: string[], checked: boolean) => void;
  onMoveToReview: (orderIds: string[]) => void;
  onRequestSubmit: (orders: OrderResponse[]) => void;
  onCancelOrder: (order: OrderResponse) => void;
  onSimulateCancel: (order: OrderResponse) => void;
  onOpenDetail: (
    order: OrderResponse,
    focus?: "overview" | "reject" | "simulate_fill",
  ) => void;
}

interface OrderGroup {
  groupKey: string;
  groupId: string | null;
  symbol: string;
  items: OrderResponse[];
}

function formatOrderPriceSummary(order: OrderResponse): string {
  const parts: string[] = [];
  if (order.trigger_price) {
    parts.push(`觸 ${formatPrice(order.trigger_price)}`);
  }
  if (order.stop_price) {
    parts.push(`止 ${formatPrice(order.stop_price)}`);
  }
  if (order.limit_price) {
    parts.push(`限 ${formatPrice(order.limit_price)}`);
  }
  if (order.trail_pct) {
    parts.push(`追 ${formatPercent(order.trail_pct)}`);
  }
  return parts.length > 0 ? parts.join(" · ") : "—";
}

export function OrderGroupList({
  orders,
  isDemoMode,
  selectedOrderIds,
  busyOrderId,
  onToggleOrder,
  onToggleOrders,
  onMoveToReview,
  onRequestSubmit,
  onCancelOrder,
  onSimulateCancel,
  onOpenDetail,
}: OrderGroupListProps) {
  const groups = useMemo<OrderGroup[]>(() => {
    const map = new Map<string, OrderResponse[]>();
    for (const order of orders) {
      const key = order.order_group_id ?? `single-${order.id}`;
      const existing = map.get(key);
      if (existing) {
        existing.push(order);
      } else {
        map.set(key, [order]);
      }
    }

    const result: OrderGroup[] = [];
    map.forEach((items, key) => {
      // Place parent orders before child orders inside each group
      const sorted = [...items].sort((a, b) => {
        const aIsChild = a.parent_order_id !== null ? 1 : 0;
        const bIsChild = b.parent_order_id !== null ? 1 : 0;
        if (aIsChild !== bIsChild) {
          return aIsChild - bIsChild;
        }
        return a.created_at.localeCompare(b.created_at);
      });
      result.push({
        groupKey: key,
        groupId: sorted[0]?.order_group_id ?? null,
        symbol: sorted[0]?.symbol ?? "",
        items: sorted,
      });
    });

    return result;
  }, [orders]);

  return (
    <div className="space-y-4">
      {groups.map((group) => {
        const isBracketGroup = group.items.length > 1;
        const selectableInGroup = group.items.filter(
          (item) =>
            item.status === "draft" || item.status === "pending_review",
        );
        const allGroupSelected =
          selectableInGroup.length > 0 &&
          selectableInGroup.every((item) => selectedOrderIds.has(item.id));
        const pendingInGroup = group.items.filter(
          (item) => item.status === "pending_review",
        );

        return (
          <section
            key={group.groupKey}
            className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xs"
          >
            {/* Group Header */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50/80 px-4 py-2.5 text-xs">
              <div className="flex flex-wrap items-center gap-2.5">
                {selectableInGroup.length > 0 && (
                  <input
                    type="checkbox"
                    aria-label={`勾選群組 ${group.symbol}`}
                    checked={allGroupSelected}
                    onChange={(e) =>
                      onToggleOrders(
                        selectableInGroup.map((item) => item.id),
                        e.target.checked,
                      )
                    }
                    className="h-4 w-4 rounded border-slate-300 text-sky-600 focus:ring-sky-500"
                  />
                )}
                <span className="font-mono text-sm font-bold text-slate-900">
                  {group.symbol}
                </span>
                {isBracketGroup && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
                    <GitBranch className="h-3 w-3" />
                    <span>父子單群組 · {group.items.length} 筆</span>
                  </span>
                )}
                {group.groupId && (
                  <span className="font-mono text-[11px] text-slate-400">
                    group: {group.groupId.slice(0, 8)}
                  </span>
                )}
              </div>

              {isBracketGroup && pendingInGroup.length > 0 && (
                <button
                  type="button"
                  onClick={() => onRequestSubmit(pendingInGroup)}
                  className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-white transition-colors hover:bg-slate-800"
                >
                  <Send className="h-3 w-3 text-sky-400" />
                  <span>整組送單 ({pendingInGroup.length} 筆)</span>
                </button>
              )}
            </div>

            {/* Orders Table inside Group */}
            <div className="overflow-x-auto">
              <table className="w-full min-w-[940px] border-collapse text-left text-xs">
                <tbody className="divide-y divide-slate-100">
                  {group.items.map((order) => {
                    const isChild = order.parent_order_id !== null;
                    const selectable =
                      order.status === "draft" ||
                      order.status === "pending_review";
                    const checked = selectedOrderIds.has(order.id);
                    const statusMeta = ORDER_STATUS_META[order.status];
                    const isBusy = busyOrderId === order.id;

                    return (
                      <tr
                        key={order.id}
                        className={`transition-colors ${
                          checked
                            ? "bg-sky-50/50"
                            : isChild
                              ? "bg-slate-50/35 hover:bg-slate-50/80"
                              : "hover:bg-slate-50/70"
                        }`}
                      >
                        <td className="w-10 px-4 py-3 text-center">
                          {selectable ? (
                            <input
                              type="checkbox"
                              aria-label={`勾選委託 ${order.symbol} ${order.side}`}
                              checked={checked}
                              onChange={() => onToggleOrder(order.id)}
                              className="h-4 w-4 rounded border-slate-300 text-sky-600 focus:ring-sky-500"
                            />
                          ) : (
                            <span className="text-slate-300">·</span>
                          )}
                        </td>

                        {/* Status & Source */}
                        <td className="px-3 py-3">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {isChild && (
                              <span
                                title="附屬子單（連動母單）"
                                className="font-mono text-xs text-slate-400"
                              >
                                └─
                              </span>
                            )}
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${statusMeta.badgeClass}`}
                            >
                              {statusMeta.label}
                            </span>
                            <span
                              className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                                order.side === "BUY"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : "bg-rose-100 text-rose-800"
                              }`}
                            >
                              {order.side}
                            </span>
                            <span className="font-mono font-bold text-slate-800">
                              {order.order_type}
                            </span>
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                              {SOURCE_KIND_LABELS[order.source_kind]}
                            </span>
                            {order.grid_level !== null && (
                              <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-white">
                                L{order.grid_level}
                              </span>
                            )}
                            {order.outside_rth && (
                              <span className="rounded border border-slate-200 px-1 py-0.5 font-mono text-[10px] text-slate-500">
                                RTH+
                              </span>
                            )}
                          </div>
                          {order.rejection_reason && (
                            <p className="mt-1 text-[11px] text-rose-700">
                              退回原因：{order.rejection_reason}
                            </p>
                          )}
                        </td>

                        {/* Price Params */}
                        <td className="tabular-nums px-3 py-3 font-mono text-slate-800">
                          <div>{formatOrderPriceSummary(order)}</div>
                          {order.status === "filled" && order.filled_price && (
                            <div className="mt-0.5 text-[11px] font-semibold text-emerald-700">
                              成交 {formatPrice(order.filled_price)} ×{" "}
                              {formatShares(order.filled_shares ?? order.shares)}{" "}
                              股
                            </div>
                          )}
                        </td>

                        {/* Shares, Notional & Fee */}
                        <td className="tabular-nums px-3 py-3 text-right font-mono">
                          <div className="font-semibold text-slate-900">
                            {formatShares(order.shares)} 股
                          </div>
                          <div className="mt-0.5 text-[11px] text-slate-500">
                            {formatCurrency(order.estimated_notional)}
                          </div>
                          {(order.actual_fee !== null ||
                            order.estimated_fee !== null) && (
                            <div
                              className={`mt-0.5 text-[10px] ${
                                order.actual_fee !== null
                                  ? "font-semibold text-rose-700"
                                  : "text-slate-400"
                              }`}
                            >
                              {order.actual_fee !== null
                                ? `實付費 ${formatCurrency(order.actual_fee)}`
                                : `預估費 ${formatCurrency(order.estimated_fee)}`}
                            </div>
                          )}
                        </td>

                        {/* Audit timestamp */}
                        <td className="px-3 py-3 text-right">
                          <div className="font-mono text-[11px] text-slate-500">
                            {formatDateTime(
                              order.filled_at ??
                                order.cancelled_at ??
                                order.submitted_at ??
                                order.reviewed_at ??
                                order.created_at,
                            )}
                          </div>
                          {order.broker_order_id && (
                            <div className="mt-0.5 font-mono text-[10px] text-slate-400">
                              {order.broker_order_id}
                            </div>
                          )}
                        </td>

                        {/* Actions */}
                        <td className="px-4 py-3">
                          <div className="flex items-center justify-end gap-1.5">
                            {order.status === "draft" && (
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => onMoveToReview([order.id])}
                                className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-2.5 py-1.5 text-[11px] font-semibold text-white transition-colors hover:bg-amber-700 disabled:opacity-50"
                              >
                                <CheckCircle2 className="h-3 w-3" />
                                <span>移入待審</span>
                              </button>
                            )}

                            {order.status === "pending_review" && (
                              <>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => onRequestSubmit([order])}
                                  className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-2.5 py-1.5 text-[11px] font-semibold text-white transition-colors hover:bg-sky-700 disabled:opacity-50"
                                >
                                  <Send className="h-3 w-3" />
                                  <span>送出</span>
                                </button>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => onOpenDetail(order, "reject")}
                                  className="rounded-lg border border-rose-200 bg-white px-2 py-1.5 text-[11px] font-medium text-rose-700 transition-colors hover:bg-rose-50 disabled:opacity-50"
                                >
                                  退回
                                </button>
                              </>
                            )}

                            {order.status === "submitted" && isDemoMode && (
                              <>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() =>
                                    onOpenDetail(order, "simulate_fill")
                                  }
                                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1.5 text-[11px] font-semibold text-white transition-colors hover:bg-emerald-700 disabled:opacity-50"
                                >
                                  <Play className="h-3 w-3" />
                                  <span>模擬成交</span>
                                </button>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => onSimulateCancel(order)}
                                  className="rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-[11px] font-medium text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50"
                                >
                                  模擬撤單
                                </button>
                              </>
                            )}

                            {(order.status === "draft" ||
                              order.status === "pending_review" ||
                              (order.status === "submitted" && !isDemoMode)) && (
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => onCancelOrder(order)}
                                title="撤銷委託"
                                className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-500 transition-colors hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50"
                              >
                                <XCircle className="h-3.5 w-3.5" />
                              </button>
                            )}

                            <button
                              type="button"
                              onClick={() => onOpenDetail(order, "overview")}
                              title="檢視明細與審計紀錄"
                              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-700 transition-colors hover:bg-slate-50"
                            >
                              <Eye className="h-3.5 w-3.5 text-slate-400" />
                              <span>詳情</span>
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        );
      })}
    </div>
  );
}
