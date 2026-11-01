import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, tokenStore } from "./client";

const TOKEN_KEY = "deltaforge_token";

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// A Response body can only be read once, so build a fresh one for every call.
function mockFetch(makeResponse = () => jsonResponse({})) {
  const fetchMock = vi
    .fn()
    .mockImplementation(() => Promise.resolve(makeResponse()));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function lastCall(fetchMock) {
  const [url, options] = fetchMock.mock.calls[fetchMock.mock.calls.length - 1];
  return { url, options };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("tokenStore", () => {
  it("starts empty", () => {
    expect(tokenStore.get()).toBeNull();
  });

  it("stores and returns a token", () => {
    tokenStore.set("abc123");

    expect(tokenStore.get()).toBe("abc123");
    expect(localStorage.getItem(TOKEN_KEY)).toBe("abc123");
  });

  it("removes the token when set to nothing", () => {
    tokenStore.set("abc123");

    tokenStore.set(null);

    expect(localStorage.getItem(TOKEN_KEY)).toBeNull();
  });

  it("clear() removes the token", () => {
    tokenStore.set("abc123");

    tokenStore.clear();

    expect(tokenStore.get()).toBeNull();
  });

  it("survives unavailable storage", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage disabled");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("storage disabled");
    });

    expect(tokenStore.get()).toBeNull();
    expect(() => tokenStore.set("abc123")).not.toThrow();
  });
});

describe("ApiError", () => {
  it("carries the status and message", () => {
    const error = new ApiError(404, "not found");

    expect(error).toBeInstanceOf(Error);
    expect(error.name).toBe("ApiError");
    expect(error.status).toBe(404);
    expect(error.message).toBe("not found");
  });
});

describe("api requests", () => {
  beforeEach(() => {
    tokenStore.clear();
  });

  it("calls the REST endpoints under /api", async () => {
    const fetchMock = mockFetch();

    await api.state();
    expect(lastCall(fetchMock).url).toBe("/api/state");

    await api.signals();
    expect(lastCall(fetchMock).url).toBe("/api/signals");

    await api.trades();
    expect(lastCall(fetchMock).url).toBe("/api/trades");

    await api.risk();
    expect(lastCall(fetchMock).url).toBe("/api/risk");

    await api.strategies();
    expect(lastCall(fetchMock).url).toBe("/api/strategies");

    await api.health();
    expect(lastCall(fetchMock).url).toBe("/api/health");
  });

  it("sends JSON with no auth header when signed out", async () => {
    const fetchMock = mockFetch();

    await api.health();

    expect(lastCall(fetchMock).options.headers).toEqual({
      "Content-Type": "application/json",
    });
  });

  it("attaches the bearer token once one is stored", async () => {
    tokenStore.set("abc123");
    const fetchMock = mockFetch();

    await api.me();

    expect(lastCall(fetchMock).options.headers.Authorization).toBe(
      "Bearer abc123",
    );
  });

  it("returns the parsed JSON body", async () => {
    mockFetch(() => jsonResponse({ strategies: ["ema", "rsi"] }));

    await expect(api.strategies()).resolves.toEqual({
      strategies: ["ema", "rsi"],
    });
  });

  it("returns null for an empty 204 response", async () => {
    mockFetch(() => new Response(null, { status: 204 }));

    await expect(api.stop()).resolves.toBeNull();
  });

  it("posts the credentials for login and registration", async () => {
    const fetchMock = mockFetch();

    await api.login({ email: "ada@desk.com", password: "secret123" });
    expect(lastCall(fetchMock).url).toBe("/api/auth/login");
    expect(lastCall(fetchMock).options.method).toBe("POST");
    expect(JSON.parse(lastCall(fetchMock).options.body)).toEqual({
      email: "ada@desk.com",
      password: "secret123",
    });

    await api.register({
      name: "Ada",
      email: "ada@desk.com",
      password: "secret123",
    });
    expect(lastCall(fetchMock).url).toBe("/api/auth/register");
    expect(JSON.parse(lastCall(fetchMock).options.body)).toEqual({
      name: "Ada",
      email: "ada@desk.com",
      password: "secret123",
    });
  });

  it("controls the bot with POST requests", async () => {
    const fetchMock = mockFetch();

    await api.start();
    expect(lastCall(fetchMock).url).toBe("/api/bot/start");
    expect(lastCall(fetchMock).options.method).toBe("POST");

    await api.stop();
    expect(lastCall(fetchMock).url).toBe("/api/bot/stop");
    expect(lastCall(fetchMock).options.method).toBe("POST");
  });

  it("sends config changes wrapped in an updates object", async () => {
    const fetchMock = mockFetch();

    await api.patchConfig({ risk: { max_positions: 3 } });

    const { url, options } = lastCall(fetchMock);
    expect(url).toBe("/api/config");
    expect(options.method).toBe("PUT");
    expect(JSON.parse(options.body)).toEqual({
      updates: { risk: { max_positions: 3 } },
    });
  });

  it("posts backtest requests", async () => {
    const fetchMock = mockFetch();

    await api.backtest({ symbol: "BTC/USDT", days: 30 });

    const { url, options } = lastCall(fetchMock);
    expect(url).toBe("/api/backtest");
    expect(JSON.parse(options.body)).toEqual({ symbol: "BTC/USDT", days: 30 });
  });
});

describe("api errors", () => {
  beforeEach(() => {
    tokenStore.clear();
  });

  it("clears the stored token and reports an expired session on 401", async () => {
    tokenStore.set("stale-token");
    mockFetch(() => jsonResponse({ detail: "invalid token" }, 401));

    const error = await api.me().catch((e) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(401);
    expect(error.message).toBe("Session expired. Please sign in again.");
    expect(tokenStore.get()).toBeNull();
  });

  it("reports a network error with status 0 when the API is unreachable", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
    );

    const error = await api.health().catch((e) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(0);
    expect(error.message).toBe("Network error: is the API running?");
  });

  it.each([
    ["detail", { detail: "insufficient margin" }, "insufficient margin"],
    ["message", { message: "bad request" }, "bad request"],
    ["the whole body", { code: 7 }, JSON.stringify({ code: 7 })],
  ])("uses %s from an error body", async (_label, body, expected) => {
    mockFetch(() => jsonResponse(body, 400));

    const error = await api.start().catch((e) => e);

    expect(error.status).toBe(400);
    expect(error.message).toBe(expected);
  });

  // Known defect: the client reads the body with res.json() first, which consumes
  // it, so the res.text() fallback can never return the server's plain-text
  // message. it.fails flips to a failure once that is fixed, as a cue to switch
  // this back to a normal test.
  it.fails("surfaces a plain-text error body from the server", async () => {
    mockFetch(
      () =>
        new Response("upstream exploded", {
          status: 502,
          statusText: "Bad Gateway",
        }),
    );

    const error = await api.state().catch((e) => e);

    expect(error.message).toBe("upstream exploded");
  });

  it("falls back to the status text when the error body is not JSON", async () => {
    mockFetch(
      () =>
        new Response("upstream exploded", {
          status: 502,
          statusText: "Bad Gateway",
        }),
    );

    const error = await api.state().catch((e) => e);

    expect(error.status).toBe(502);
    expect(error.message).toBe("Bad Gateway");
  });
});
