import type { MarketDataResponse } from "../types/api";
import { apiRequest } from "./client";

export function fetchMarketData(
  symbol: string,
  options: { signal?: AbortSignal } = {},
): Promise<MarketDataResponse> {
  const normalized = encodeURIComponent(symbol.trim().toUpperCase());
  return apiRequest<MarketDataResponse>(`/api/v1/market/${normalized}`, {
    signal: options.signal,
  });
}

export function fetchCachedMarketData(
  symbol: string,
  options: { signal?: AbortSignal } = {},
): Promise<MarketDataResponse | null> {
  const normalized = encodeURIComponent(symbol.trim().toUpperCase());
  return apiRequest<MarketDataResponse | null>(
    `/api/v1/market/${normalized}?cache_only=true`,
    {
      signal: options.signal,
    },
  );
}
