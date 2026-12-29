import type { AppMetaResponse, DemoResetResponse } from "../types/api";
import { apiRequest } from "./client";

export function fetchAppMeta(signal?: AbortSignal): Promise<AppMetaResponse> {
  return apiRequest<AppMetaResponse>("/api/v1/meta", { signal });
}

export function resetDemoSession(): Promise<DemoResetResponse> {
  return apiRequest<DemoResetResponse>("/api/v1/demo/reset", {
    method: "POST",
  });
}
