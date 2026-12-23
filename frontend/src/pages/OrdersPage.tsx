import {
  Activity,
  Calculator,
  CheckCircle2,
  ClipboardCheck,
  Download,
  Filter,
  Loader2,
  RefreshCw,
  Send,
  ShieldCheck,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  cancelOrder,
  fetchBrokerHealth,
  getErrorMessage,
  listOrders,
  markOrdersPendingReview,
  simulateCancelOrder,
} from "../api";
import { OrderDetailDrawer } from "../components/orders/OrderDetailDrawer";
import { OrderGroupList } from "../components/orders/OrderGroupList";
import { SubmitConfirmModal } from "../components/orders/SubmitConfirmModal";
import { TwsExportModal } from "../components/orders/TwsExportModal";
import { useApp } from "../context/useApp";
import type {
  BrokerHealthResponse,
  OrderResponse,
  SubmitOrdersResponse,
} from "../types/api";

type StatusFilter =
  | "all"
  | "pending_review"
  | "draft"
  | "submitted"
  | "filled"
  | "closed";

export function OrdersPage() {
  const {
    meta,
    brokerHealth: contextBrokerHealth,
    symbols,
    sessionVersion,
    setActiveTab,
    refreshOrderBadge,
    notify,
  } = useApp();

  const [orders, setOrders] = useState<OrderResponse[]>([]);
  const [brokerHealth, setBrokerHealth] = useState<BrokerHealthResponse | null>(
    contextBrokerHealth,
  );
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [symbolFilter, setSymbolFilter] = useState<string>("ALL");

  const [selectedOrderIds, setSelectedOrderIds] = useState<Set<string>>(
    () => new Set(),
  );
  const [busyOrderId, setBusyOrderId] = useState<string | null>(null);
  const [batchBusy, setBatchBusy] = useState(false);

  const [submitModalOrders, setSubmitModalOrders] = useState<OrderResponse[]>(
    [],
  );
  const [exportOrderIds, setExportOrderIds] = useState<string[]>([]);
  const [detailState, setDetailState] = useState<{
    orderId: string | null;
    focus: "overview" | "reject" | "simulate_fill";
  }>({ orderId: null, focus: "overview" });

  const isDemoMode = meta?.app_mode === "demo";

  const loadOrdersAndHealth = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const [ordersRes, healthRes] = await Promise.all([
        listOrders({}, signal),
        fetchBrokerHealth(signal),
      ]);
      if (signal?.aborted) return;
      setOrders(ordersRes.orders);
      setBrokerHealth(healthRes);
      setSelectedOrderIds((prev) => {
        if (prev.size === 0) return prev;
        const actionable = new Set(
          ordersRes.orders
            .filter(
              (o) => o.status === "draft" || o.status === "pending_review",
            )
            .map((o) => o.id),
        );
        const pruned = new Set<string>();
        prev.forEach((id) => {
          if (actionable.has(id)) pruned.add(id);
        });
        return pruned;
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      if (!signal?.aborted) {
        setError(getErrorMessage(err, "無法載入訂單佇列"));
      }
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadOrdersAndHealth(controller.signal);
    return () => controller.abort();
  }, [loadOrdersAndHealth, sessionVersion]);

  const statusCounts = useMemo(() => {
    const counts = {
      all: orders.length,
      pending_review: 0,
      draft: 0,
      submitted: 0,
      filled: 0,
      closed: 0,
    };
    for (const order of orders) {
      if (order.status === "pending_review") counts.pending_review += 1;
      else if (order.status === "draft") counts.draft += 1;
      else if (order.status === "submitted") counts.submitted += 1;
      else if (order.status === "filled") counts.filled += 1;
      else counts.closed += 1;
    }
    return counts;
  }, [orders]);

  const filterSymbolOptions = useMemo(() => {
    const set = new Set<string>(symbols);
    for (const order of orders) {
      set.add(order.symbol);
    }
    return Array.from(set).sort();
  }, [symbols, orders]);

  const filteredOrders = useMemo(() => {
    return orders.filter((order) => {
      if (symbolFilter !== "ALL" && order.symbol !== symbolFilter) {
        return false;
      }
      if (statusFilter === "all") return true;
      if (statusFilter === "closed") {
        return order.status === "cancelled" || order.status === "rejected";
      }
      return order.status === statusFilter;
    });
  }, [orders, statusFilter, symbolFilter]);

  const selectedDraftIds = useMemo(
    () =>
      orders
        .filter((o) => selectedOrderIds.has(o.id) && o.status === "draft")
        .map((o) => o.id),
    [orders, selectedOrderIds],
  );

  const selectedPendingOrders = useMemo(
    () =>
      orders.filter(
        (o) => selectedOrderIds.has(o.id) && o.status === "pending_review",
      ),
    [orders, selectedOrderIds],
  );

  const handleToggleOrder = useCallback((orderId: string) => {
    setSelectedOrderIds((prev) => {
      const next = new Set(prev);
      if (next.has(orderId)) next.delete(orderId);
      else next.add(orderId);
      return next;
    });
  }, []);

  const handleToggleOrders = useCallback(
    (orderIds: string[], checked: boolean) => {
      setSelectedOrderIds((prev) => {
        const next = new Set(prev);
        for (const id of orderIds) {
          if (checked) next.add(id);
          else next.delete(id);
        }
        return next;
      });
    },
    [],
  );

  const refreshAll = useCallback(async () => {
    await Promise.all([loadOrdersAndHealth(), refreshOrderBadge()]);
  }, [loadOrdersAndHealth, refreshOrderBadge]);

  const handleMoveToReview = useCallback(
    async (orderIds: string[]) => {
      if (orderIds.length === 0) return;
      setBatchBusy(true);
      try {
        await markOrdersPendingReview({ order_ids: orderIds });
        notify(
          "success",
          `已將 ${orderIds.length} 筆草稿移入待審清單`,
          "請逐筆核對後再按下確認送單。",
        );
        await refreshAll();
      } catch (err) {
        notify("error", "移入待審失敗", getErrorMessage(err));
      } finally {
        setBatchBusy(false);
      }
    },
    [notify, refreshAll],
  );

  const handleCancelOrder = useCallback(
    async (order: OrderResponse) => {
      setBusyOrderId(order.id);
      try {
        await cancelOrder(order.id);
        notify("info", `已撤銷 ${order.symbol} ${order.side} 委託`);
        await refreshAll();
      } catch (err) {
        notify("error", "撤銷委託失敗", getErrorMessage(err));
      } finally {
        setBusyOrderId(null);
      }
    },
    [notify, refreshAll],
  );

  const handleSimulateCancel = useCallback(
    async (order: OrderResponse) => {
      setBusyOrderId(order.id);
      try {
        await simulateCancelOrder(order.id);
        notify("info", `已模擬撤單（${order.symbol} ${order.side}）`);
        await refreshAll();
      } catch (err) {
        notify("error", "模擬撤單失敗", getErrorMessage(err));
      } finally {
        setBusyOrderId(null);
      }
    },
    [notify, refreshAll],
  );

  const handleSubmitted = async (response: SubmitOrdersResponse) => {
    setSubmitModalOrders([]);
    setSelectedOrderIds(new Set());
    notify(
      response.idempotent_replay ? "info" : "success",
      response.idempotent_replay
        ? `偵測到重複送單，已回傳既有結果（${response.orders.length} 筆）`
        : `已成功送出 ${response.orders.length} 筆委託`,
      isDemoMode
        ? "可在列表中點擊「模擬成交」或「模擬撤單」體驗完整閉環。"
        : `冪等鍵：${response.idempotency_key}`,
    );
    await refreshAll();
  };

  const handleDrawerUpdated = async (
    updated: OrderResponse,
    actionLabel: string,
  ) => {
    notify(
      "success",
      `${updated.symbol} ${actionLabel}`,
      `最新狀態：${updated.status}`,
    );
    await refreshAll();
  };

  const statusTabs: Array<{ id: StatusFilter; label: string; count: number }> =
    [
      { id: "all", label: "全部委託", count: statusCounts.all },
      { id: "pending_review", label: "待審查", count: statusCounts.pending_review },
      { id: "draft", label: "草稿", count: statusCounts.draft },
      { id: "submitted", label: "已送出", count: statusCounts.submitted },
      { id: "filled", label: "已成交", count: statusCounts.filled },
      { id: "closed", label: "撤銷 / 退回", count: statusCounts.closed },
    ];

  return (
    <div className="space-y-5">
      {/* Broker Health & Header Bar */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="flex items-center gap-2 text-lg font-bold text-slate-900">
              <ClipboardCheck className="h-5 w-5 text-sky-600" />
              <span>人工審查下單佇列（Order Review Queue）</span>
            </h1>
            <p className="mt-0.5 text-xs text-slate-500">
              Human-in-the-Loop 半自動執行防線：所有策略試算委託皆須人工覆核並附帶冪等鍵（idempotency_key）方可送出
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {brokerHealth && (
              <div className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs">
                <Activity
                  className={`h-3.5 w-3.5 ${
                    brokerHealth.connected
                      ? "text-emerald-600"
                      : "text-amber-600"
                  }`}
                />
                <span className="font-mono font-semibold text-slate-800">
                  {brokerHealth.broker.toUpperCase()} ({brokerHealth.mode})
                </span>
                {brokerHealth.stage_only && (
                  <span className="inline-flex items-center gap-1 rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-800">
                    <ShieldCheck className="h-3 w-3" />
                    Stage Only
                  </span>
                )}
              </div>
            )}

            <button
              type="button"
              disabled={loading}
              onClick={() => void refreshAll()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              />
              <span>重新整理</span>
            </button>
          </div>
        </div>

        {/* Status Filter Pills + Symbol Dropdown */}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
          <div className="flex flex-wrap items-center gap-1.5">
            {statusTabs.map((tab) => {
              const active = statusFilter === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setStatusFilter(tab.id)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                    active
                      ? "bg-slate-900 text-white shadow-2xs"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200/70 hover:text-slate-900"
                  }`}
                >
                  <span>{tab.label}</span>
                  <span
                    className={`tabular-nums rounded-full px-1.5 py-0.5 font-mono text-[10px] ${
                      active
                        ? "bg-white/20 text-white"
                        : "bg-white text-slate-600"
                    }`}
                  >
                    {tab.count}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-2 text-xs">
            <Filter className="h-3.5 w-3.5 text-slate-400" />
            <select
              aria-label="依標的篩選"
              value={symbolFilter}
              onChange={(e) => setSymbolFilter(e.target.value)}
              className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 font-mono text-xs font-semibold text-slate-800 focus:border-sky-500 focus:bg-white focus:outline-none"
            >
              <option value="ALL">全部標的</option>
              {filterSymbolOptions.map((sym) => (
                <option key={sym} value={sym}>
                  {sym}
                </option>
              ))}
            </select>
          </div>
        </div>
      </section>

      {/* Batch Review & Submit Toolbar */}
      {(statusCounts.pending_review > 0 || statusCounts.draft > 0) && (
        <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200/80 bg-amber-50/70 px-5 py-3 text-xs">
          <div className="flex flex-wrap items-center gap-3">
            <span className="font-semibold text-amber-950">
              批次審查操作：已選取{" "}
              <strong className="tabular-nums font-mono">
                {selectedOrderIds.size}
              </strong>{" "}
              筆（草稿 {selectedDraftIds.length} / 待審{" "}
              {selectedPendingOrders.length}）
            </span>
            {statusCounts.pending_review > 0 && (
              <button
                type="button"
                onClick={() => {
                  const pendingIds = filteredOrders
                    .filter((o) => o.status === "pending_review")
                    .map((o) => o.id);
                  setSelectedOrderIds(new Set(pendingIds));
                }}
                className="rounded-md border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-medium text-amber-900 hover:bg-amber-50"
              >
                全選本頁待審委託
              </button>
            )}
            {selectedOrderIds.size > 0 && (
              <button
                type="button"
                onClick={() => setSelectedOrderIds(new Set())}
                className="text-[11px] font-medium text-slate-600 hover:underline"
              >
                清除勾選
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={selectedOrderIds.size === 0}
              onClick={() => setExportOrderIds(Array.from(selectedOrderIds))}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-2xs transition-colors hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Download className="h-3.5 w-3.5" />
              <span>匯出 TWS .csv ({selectedOrderIds.size})</span>
            </button>

            {selectedDraftIds.length > 0 && (
              <button
                type="button"
                disabled={batchBusy}
                onClick={() => void handleMoveToReview(selectedDraftIds)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-2xs hover:bg-amber-700 disabled:opacity-50"
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                <span>移入待審 ({selectedDraftIds.length})</span>
              </button>
            )}

            <button
              type="button"
              disabled={selectedPendingOrders.length === 0}
              onClick={() => setSubmitModalOrders(selectedPendingOrders)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-1.5 text-xs font-semibold text-white shadow-2xs transition-colors hover:bg-sky-700 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Send className="h-3.5 w-3.5" />
              <span>
                人工確認送出委託 ({selectedPendingOrders.length})
              </span>
            </button>
          </div>
        </section>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
        >
          {error}
        </div>
      )}

      {/* Orders List / Empty State */}
      {loading ? (
        <div className="flex min-h-[260px] flex-col items-center justify-center rounded-2xl border border-slate-200 bg-white p-8 shadow-2xs">
          <Loader2 className="h-6 w-6 animate-spin text-sky-600" />
          <p className="mt-2.5 text-sm text-slate-500">載入訂單佇列中…</p>
        </div>
      ) : filteredOrders.length === 0 ? (
        <div className="flex min-h-[260px] flex-col items-center justify-center rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-2xs">
          <ClipboardCheck className="h-9 w-9 text-slate-300" />
          <p className="mt-3 text-sm font-semibold text-slate-700">
            {orders.length === 0
              ? "目前下單審查佇列為空"
              : "目前篩選條件下沒有符合的委託紀錄"}
          </p>
          <p className="mt-1 max-w-md text-xs text-slate-500">
            {orders.length === 0
              ? "請至「策略試算」勾選欲執行的分批接刀獨立買單，預檢後送入本佇列進行人工覆核。"
              : "可切換上方狀態分頁或改選「全部標的」檢視其餘委託。"}
          </p>
          {orders.length === 0 && (
            <button
              type="button"
              onClick={() => setActiveTab("calculator")}
              className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
            >
              <Calculator className="h-4 w-4 text-sky-400" />
              <span>前往策略試算勾選買單</span>
            </button>
          )}
        </div>
      ) : (
        <OrderGroupList
          orders={filteredOrders}
          isDemoMode={isDemoMode}
          selectedOrderIds={selectedOrderIds}
          busyOrderId={busyOrderId}
          onToggleOrder={handleToggleOrder}
          onToggleOrders={handleToggleOrders}
          onMoveToReview={(ids) => {
            void handleMoveToReview(ids);
          }}
          onRequestSubmit={(targetOrders) => setSubmitModalOrders(targetOrders)}
          onCancelOrder={(order) => {
            void handleCancelOrder(order);
          }}
          onSimulateCancel={(order) => {
            void handleSimulateCancel(order);
          }}
          onOpenDetail={(order, focus = "overview") =>
            setDetailState({ orderId: order.id, focus })
          }
        />
      )}

      {/* TWS Basket CSV Export Modal */}
      <TwsExportModal
        open={exportOrderIds.length > 0}
        orderIds={exportOrderIds}
        orderCount={exportOrderIds.length}
        onExported={(filename, rowCount) => {
          notify(
            "success",
            `已下載 ${filename}`,
            `共匯出 ${rowCount} 筆買單，請於 IBKR TWS BasketTrader 匯入並逐筆核對後再手動傳遞。`,
          );
        }}
        onClose={() => setExportOrderIds([])}
      />

      {/* Submit Confirm Modal */}
      <SubmitConfirmModal
        open={submitModalOrders.length > 0}
        orders={submitModalOrders}
        brokerLabel={
          brokerHealth
            ? `${brokerHealth.broker.toUpperCase()} (${brokerHealth.mode})`
            : "MOCK"
        }
        onSubmitted={(res) => {
          void handleSubmitted(res);
        }}
        onClose={() => setSubmitModalOrders([])}
      />

      {/* Order Detail & Audit Drawer */}
      <OrderDetailDrawer
        orderId={detailState.orderId}
        initialFocus={detailState.focus}
        isDemoMode={isDemoMode}
        onOrderUpdated={(updated, label) => {
          void handleDrawerUpdated(updated, label);
        }}
        onClose={() => setDetailState({ orderId: null, focus: "overview" })}
      />
    </div>
  );
}
