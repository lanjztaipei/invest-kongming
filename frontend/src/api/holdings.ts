import type {
  AddLotResponse,
  DeleteHoldingResponse,
  HoldingResponse,
  HoldingsListResponse,
  LotMutationRequest,
  UpsertHoldingRequest,
} from "../types/api";
import { apiRequest } from "./client";

function encodeSymbol(symbol: string): string {
  return encodeURIComponent(symbol.trim().toUpperCase());
}

export function listHoldingSymbols(
  signal?: AbortSignal,
): Promise<HoldingsListResponse> {
  return apiRequest<HoldingsListResponse>("/api/v1/holdings", { signal });
}

export function fetchHolding(
  symbol: string,
  signal?: AbortSignal,
): Promise<HoldingResponse> {
  return apiRequest<HoldingResponse>(`/api/v1/holdings/${encodeSymbol(symbol)}`, {
    signal,
  });
}

export function upsertHolding(
  symbol: string,
  payload: UpsertHoldingRequest,
): Promise<HoldingResponse> {
  return apiRequest<HoldingResponse>(`/api/v1/holdings/${encodeSymbol(symbol)}`, {
    method: "PUT",
    body: payload,
  });
}

export function deleteHolding(symbol: string): Promise<DeleteHoldingResponse> {
  return apiRequest<DeleteHoldingResponse>(
    `/api/v1/holdings/${encodeSymbol(symbol)}`,
    { method: "DELETE" },
  );
}

export function addHoldingLot(
  symbol: string,
  payload: LotMutationRequest,
): Promise<AddLotResponse> {
  return apiRequest<AddLotResponse>(
    `/api/v1/holdings/${encodeSymbol(symbol)}/lots`,
    {
      method: "POST",
      body: payload,
    },
  );
}

export function updateHoldingLot(
  symbol: string,
  lotId: string,
  payload: LotMutationRequest,
): Promise<HoldingResponse> {
  return apiRequest<HoldingResponse>(
    `/api/v1/holdings/${encodeSymbol(symbol)}/lots/${encodeURIComponent(lotId)}`,
    {
      method: "PUT",
      body: payload,
    },
  );
}

export function deleteHoldingLot(
  symbol: string,
  lotId: string,
): Promise<HoldingResponse> {
  return apiRequest<HoldingResponse>(
    `/api/v1/holdings/${encodeSymbol(symbol)}/lots/${encodeURIComponent(lotId)}`,
    { method: "DELETE" },
  );
}
