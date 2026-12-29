import type {
  CalculatorComputeRequest,
  CalculatorComputeResponse,
  ExportTwsCsvRequest,
  ExportTwsCsvResult,
} from "../types/api";
import { apiFetch, apiRequest } from "./client";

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
  const response = await apiFetch(
    "/api/v1/calculator/export-tws-csv",
    {
      method: "POST",
      body: payload,
      accept: "text/csv, application/json",
    },
    "匯出失敗",
  );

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
