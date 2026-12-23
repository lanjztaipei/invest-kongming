import type {
  ApiErrorBody,
  BrokerHealthResponse,
  ExportTwsCsvRequest,
  ExportTwsCsvResult,
  OrderIdsRequest,
  OrderPreviewRequest,
  OrderPreviewResponse,
  OrderResponse,
  OrdersListResponse,
  OrderStatus,
  QueueOrdersRequest,
  RejectOrderRequest,
  SimulateFillRequest,
  SubmitOrdersRequest,
  SubmitOrdersResponse,
} from "../types/api";
import { ApiError, apiRequest } from "./client";

export interface ListOrdersFilters {
  symbol?: string;
  status?: OrderStatus;
}

export function fetchBrokerHealth(
  signal?: AbortSignal,
): Promise<BrokerHealthResponse> {
  return apiRequest<BrokerHealthResponse>("/api/v1/orders/broker/health", {
    signal,
  });
}

export function previewOrders(
  payload: OrderPreviewRequest,
): Promise<OrderPreviewResponse> {
  return apiRequest<OrderPreviewResponse>("/api/v1/orders/preview", {
    method: "POST",
    body: payload,
  });
}

export function queueOrders(
  payload: QueueOrdersRequest,
): Promise<OrdersListResponse> {
  return apiRequest<OrdersListResponse>("/api/v1/orders/queue", {
    method: "POST",
    body: payload,
  });
}

export function markOrdersPendingReview(
  payload: OrderIdsRequest,
): Promise<OrdersListResponse> {
  return apiRequest<OrdersListResponse>("/api/v1/orders/review", {
    method: "POST",
    body: payload,
  });
}

export function submitOrders(
  payload: SubmitOrdersRequest,
): Promise<SubmitOrdersResponse> {
  return apiRequest<SubmitOrdersResponse>("/api/v1/orders/submit", {
    method: "POST",
    body: payload,
  });
}

export function listOrders(
  filters: ListOrdersFilters = {},
  signal?: AbortSignal,
): Promise<OrdersListResponse> {
  const params = new URLSearchParams();
  if (filters.symbol) {
    params.set("symbol", filters.symbol.trim().toUpperCase());
  }
  if (filters.status) {
    params.set("status", filters.status);
  }
  const qs = params.toString();
  const url = qs ? `/api/v1/orders?${qs}` : "/api/v1/orders";
  return apiRequest<OrdersListResponse>(url, { signal });
}

export function fetchOrder(
  orderId: string,
  signal?: AbortSignal,
): Promise<OrderResponse> {
  return apiRequest<OrderResponse>(
    `/api/v1/orders/${encodeURIComponent(orderId)}`,
    { signal },
  );
}

export function cancelOrder(orderId: string): Promise<OrderResponse> {
  return apiRequest<OrderResponse>(
    `/api/v1/orders/${encodeURIComponent(orderId)}/cancel`,
    { method: "POST" },
  );
}

export function rejectOrder(
  orderId: string,
  payload: RejectOrderRequest,
): Promise<OrderResponse> {
  return apiRequest<OrderResponse>(
    `/api/v1/orders/${encodeURIComponent(orderId)}/reject`,
    {
      method: "POST",
      body: payload,
    },
  );
}

export function simulateFillOrder(
  orderId: string,
  payload?: SimulateFillRequest,
): Promise<OrderResponse> {
  return apiRequest<OrderResponse>(
    `/api/v1/orders/${encodeURIComponent(orderId)}/simulate-fill`,
    {
      method: "POST",
      body: payload ?? {},
    },
  );
}

export function simulateCancelOrder(orderId: string): Promise<OrderResponse> {
  return apiRequest<OrderResponse>(
    `/api/v1/orders/${encodeURIComponent(orderId)}/simulate-cancel`,
    { method: "POST" },
  );
}

export function parseCsvFilename(
  contentDisposition: string | null,
  fallback = "kongming-basket.csv",
): string {
  if (!contentDisposition) {
    return fallback;
  }
  const match = /filename="?([^";\r\n]+)"?/i.exec(contentDisposition);
  return match?.[1]?.trim() || fallback;
}

export async function exportTwsBasketCsv(
  payload: ExportTwsCsvRequest,
): Promise<ExportTwsCsvResult> {
  const response = await fetch("/api/v1/orders/export-tws-csv", {
    method: "POST",
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/csv, application/json",
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    let body: ApiErrorBody | null = null;
    try {
      const parsed = (await response.json()) as Partial<ApiErrorBody>;
      if (parsed && typeof parsed.message === "string") {
        body = {
          code: typeof parsed.code === "string" ? parsed.code : `HTTP_${response.status}`,
          message: parsed.message,
        };
      }
    } catch {
      body = null;
    }
    throw new ApiError(
      response.status,
      body?.code ?? `HTTP_${response.status}`,
      body?.message ?? `匯出失敗（HTTP ${response.status}）`,
    );
  }

  const csvText = await response.text();
  const filename = parseCsvFilename(
    response.headers.get("content-disposition"),
  );
  const rowCountHeader = Number(response.headers.get("x-row-count") ?? "0");
  const rowCount =
    Number.isFinite(rowCountHeader) && rowCountHeader > 0
      ? rowCountHeader
      : Math.max(0, csvText.trim().split("\n").length - 1);

  return { filename, csvText, rowCount };
}
