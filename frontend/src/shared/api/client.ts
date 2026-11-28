import createClient from "openapi-fetch";
import { env } from "@/shared/config";
import type { components, paths } from "./schema";

export const apiClient = createClient<paths>({ baseUrl: env.apiBaseUrl });

type ErrorBody = components["schemas"]["ErrorResponse"];

export class ApiError extends Error {
  /** HTTP status; 0 when the server could not be reached at all. */
  readonly status: number;
  /** Stable machine-readable code from the API, e.g. "simulation_not_found". */
  readonly code: string;
  readonly details: unknown;
  /** Echo of the X-Request-ID header, for support. */
  readonly requestId: string | null;

  constructor(status: number, code: string, message: string, details?: unknown, requestId: string | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }
}

function isErrorBody(value: unknown): value is ErrorBody {
  return typeof value === "object" && value !== null && "error" in value;
}

type ApiResult<T> =
  | { data: T; error?: never; response: Response }
  | { data?: never; error: unknown; response: Response };

/** Returns `data` or throws `ApiError`, so TanStack Query sees failures as errors. */
export async function unwrap<T>(request: Promise<ApiResult<T>>): Promise<T> {
  let result: ApiResult<T>;
  try {
    result = await request;
  } catch (cause) {
    // fetch itself failed: offline, DNS, CORS, the server or proxy is down.
    const message = cause instanceof Error ? cause.message : "Network request failed";
    throw new ApiError(0, navigator.onLine === false ? "offline" : "network_error", message);
  }
  const { data, error, response } = result;
  if (data !== undefined) return data;

  const requestId = response.headers.get("X-Request-ID");
  if (isErrorBody(error)) {
    const { code, message, details } = error.error;
    throw new ApiError(response.status, code, message, details, requestId);
  }
  // Not our error shape: usually a proxy or gateway answering for a server that is down.
  throw new ApiError(response.status, `http_${response.status}`, response.statusText || "Request failed", null, requestId);
}

/**
 * `unwrap`, typed as a contract schema. openapi-fetch's response typing widens
 * tuples (GeoJSON coordinates) to plain arrays; the payload itself is unchanged.
 */
export async function unwrapAs<T>(request: Promise<ApiResult<unknown>>): Promise<T> {
  return (await unwrap(request)) as T;
}
