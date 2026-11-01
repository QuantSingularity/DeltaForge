import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { api, tokenStore } from "./api/client";

// Only the network layer is faked: the real AuthProvider, router, layout and
// auth pages run.
vi.mock("./api/client", () => ({
  api: {
    me: vi.fn(),
    login: vi.fn(),
    register: vi.fn(),
    start: vi.fn(),
    stop: vi.fn(),
  },
  tokenStore: { get: vi.fn(), set: vi.fn(), clear: vi.fn() },
}));

// The layout opens a WebSocket to stream live state; routing is what is under test.
vi.mock("./hooks/useLiveState", () => ({
  useLiveState: () => ({ state: null, connected: false }),
}));

// The real pages pull in charts and many API calls, so each one is a stand-in.
vi.mock("./pages/Dashboard", () => ({ default: () => <p>dashboard page</p> }));
vi.mock("./pages/Trades", () => ({ default: () => <p>trades page</p> }));
vi.mock("./pages/Strategies", () => ({
  default: () => <p>strategies page</p>,
}));
vi.mock("./pages/Backtest", () => ({ default: () => <p>backtest page</p> }));
vi.mock("./pages/Settings", () => ({ default: () => <p>settings page</p> }));

const user = { id: "u1", name: "Ada Lovelace", email: "ada@desk.com" };

// App owns its BrowserRouter, so navigation is driven through the real history.
function renderAt(path) {
  window.history.pushState({}, "", path);
  return render(<App />);
}

function signedIn() {
  tokenStore.get.mockReturnValue("valid-token");
  api.me.mockResolvedValue({ user });
}

describe("App routing", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    tokenStore.get.mockReturnValue(null);
    window.history.pushState({}, "", "/");
  });

  describe("anonymous visitors", () => {
    it("see the landing page on /", async () => {
      renderAt("/");

      expect(
        await screen.findByRole("heading", {
          level: 1,
          name: /confluence, not guesswork/i,
        }),
      ).toBeInTheDocument();
      expect(
        screen.getAllByRole("link", { name: "Create an account" }).length,
      ).toBeGreaterThan(0);
    });

    it("can open the sign in page", async () => {
      renderAt("/signin");

      expect(
        await screen.findByRole("heading", { name: "Sign in" }),
      ).toBeInTheDocument();
    });

    it("can open the sign up page", async () => {
      renderAt("/signup");

      expect(
        await screen.findByRole("heading", { name: "Create your account" }),
      ).toBeInTheDocument();
    });

    it.each(["/dashboard", "/trades", "/strategies", "/backtest", "/settings"])(
      "are redirected from %s to the sign in page",
      async (path) => {
        renderAt(path);

        expect(
          await screen.findByRole("heading", { name: "Sign in" }),
        ).toBeInTheDocument();
        expect(window.location.pathname).toBe("/signin");
      },
    );

    it("are sent to the 404 page for unknown paths", async () => {
      renderAt("/does-not-exist");

      expect(await screen.findByText("404")).toBeInTheDocument();
      expect(window.location.pathname).toBe("/404");
    });
  });

  describe("signed in users", () => {
    beforeEach(signedIn);

    it.each([
      ["/dashboard", "dashboard page"],
      ["/trades", "trades page"],
      ["/strategies", "strategies page"],
      ["/backtest", "backtest page"],
      ["/settings", "settings page"],
    ])("can open %s", async (path, text) => {
      renderAt(path);

      expect(await screen.findByText(text)).toBeInTheDocument();
    });

    it("see an Open dashboard link on the landing page", async () => {
      renderAt("/");

      expect(
        (await screen.findAllByRole("link", { name: "Open dashboard" })).length,
      ).toBeGreaterThan(0);
      expect(
        screen.queryByRole("link", { name: "Create an account" }),
      ).not.toBeInTheDocument();
    });

    it.each(["/signin", "/signup"])(
      "are sent from %s straight to the dashboard",
      async (path) => {
        renderAt(path);

        expect(await screen.findByText("dashboard page")).toBeInTheDocument();
        expect(window.location.pathname).toBe("/dashboard");
      },
    );
  });

  it("drops a stale token and treats the visitor as anonymous", async () => {
    tokenStore.get.mockReturnValue("revoked-token");
    api.me.mockRejectedValue(new Error("unauthorized"));

    renderAt("/dashboard");

    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(tokenStore.clear).toHaveBeenCalled();
  });
});
