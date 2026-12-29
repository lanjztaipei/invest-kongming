import type { ApiErrorBody } from "../types/api";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  accept?: string;
}

function isApiErrorBody(value: unknown): value is ApiErrorBody {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate["code"] === "string" &&
    typeof candidate["message"] === "string"
  );
}

export async function apiFetch(
  path: string,
  options: RequestOptions = {},
  errorFallbackPrefix = "請求失敗",
): Promise<Response> {
  const { method = "GET", body, signal, accept = "application/json" } = options;

  const headers: Record<string, string> = {
    Accept: accept,
  };
  let serializedBody: string | undefined;

  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    serializedBody = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: serializedBody,
      credentials: "same-origin",
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiError(0, "NETWORK_ERROR", "無法連線至後端 API，請確認服務是否啟動");
  }

  if (!response.ok) {
    const contentType = response.headers.get("content-type") ?? "";
    let parsed: unknown = null;
    if (contentType.includes("application/json")) {
      try {
        parsed = await response.json();
      } catch {
        parsed = null;
      }
    }
    if (isApiErrorBody(parsed)) {
      throw new ApiError(response.status, parsed.code, parsed.message);
    }
    throw new ApiError(
      response.status,
      `HTTP_${response.status}`,
      `${errorFallbackPrefix}（HTTP ${response.status}）`,
    );
  }

  return response;
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const response = await apiFetch(path, options);
  const contentType = response.headers.get("content-type") ?? "";
  let parsed: unknown = null;

  if (contentType.includes("application/json")) {
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    }
  }

  return parsed as T;
}

export function getErrorMessage(error: unknown, fallback = "操作失敗，請稍後再試"): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  if (error instanceof Error && error.message.trim().length > 0) {
    return error.message;
  }
  return fallback;
}
