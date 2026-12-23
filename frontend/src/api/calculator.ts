import type {
  ApiErrorBody,
  CalculatorComputeRequest,
  CalculatorComputeResponse,
  ExportTwsCsvRequest,
  ExportTwsCsvResult,
} from "../types/api";
import { ApiError, apiRequest } from "./client";

export function computeStrategy(
  payload: CalculatorComputeRequest,
  signal?: AbortSignal,
): Promise<CalculatorComputeResponse> {
  return apiRequest<CalculatorComputeResponse>("/api/v1/calculator/compute", {
    method: "POST",
    body: payload,
    signal,
  });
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
  const response = await fetch("/api/v1/calculator/export-tws-csv", {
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
          code:
            typeof parsed.code === "string"
              ? parsed.code
              : `HTTP_${response.status}`,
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
