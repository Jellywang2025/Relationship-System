import { afterEach, expect, it, vi } from "vitest";
import { ApiError, requestJson } from "./api";

afterEach(() => vi.unstubAllGlobals());

it("signals an expired session without treating bad login credentials as session expiry", async () => {
  vi.stubGlobal("window", new EventTarget());
  vi.stubGlobal("fetch", vi.fn(async () =>
    new Response(JSON.stringify({ detail: "请先登录" }), { status: 401 }),
  ));
  const expired = vi.fn();
  window.addEventListener("session-expired", expired);
  await expect(requestJson("/api/settings")).rejects.toBeInstanceOf(ApiError);
  expect(expired).toHaveBeenCalledTimes(1);
  await expect(requestJson("/api/auth/login")).rejects.toThrow("请先登录");
  expect(expired).toHaveBeenCalledTimes(1);
});

it("normalizes the retry interval and preserves a 204 response", async () => {
  const request = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "请稍后重试" }), {
      status: 429,
      headers: { "Retry-After": "145" },
    }))
    .mockResolvedValueOnce(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", request);
  await expect(requestJson("/api/auth/login")).rejects.toMatchObject({ retryAfter: 145 });
  await expect(requestJson("/api/auth/logout")).resolves.toBeUndefined();
});
