export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public retryAfter = 0,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export async function request(path: string, options: RequestInit = {}): Promise<Response> {
  const response = await fetch(path, { credentials: "same-origin", ...options });
  if (response.ok) return response;

  const payload = await response.json().catch(() => null);
  const detail = typeof payload?.detail === "string" ? payload.detail : "请求失败，请稍后重试";
  if (response.status === 401 && path !== "/api/auth/login") {
    window.dispatchEvent(new Event("session-expired"));
  }
  const retryAfter = Number(response.headers.get("Retry-After") ?? 0);
  throw new ApiError(response.status, detail, Number.isFinite(retryAfter) ? Math.max(0, retryAfter) : 0);
}

export async function requestJson<T = void>(path: string, options?: RequestInit): Promise<T> {
  const response = await request(path, options);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export function jsonBody(method: "POST" | "PATCH", body: object): RequestInit {
  return { method, body: JSON.stringify(body), headers: { "Content-Type": "application/json" } };
}

export function explain(error: unknown) {
  return error instanceof ApiError ? error.message : "无法完成请求，请检查网络后重试";
}
