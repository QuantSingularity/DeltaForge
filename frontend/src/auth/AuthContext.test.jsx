import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, tokenStore } from "../api/client";
import { AuthProvider, useAuth } from "./AuthContext";

// The context talks to the network only through ../api/client, so fake that module.
vi.mock("../api/client", () => ({
  api: { me: vi.fn(), login: vi.fn(), register: vi.fn() },
  tokenStore: { get: vi.fn(), set: vi.fn(), clear: vi.fn() },
}));

const user = { id: "u1", name: "Ada Lovelace", email: "ada@desk.com" };

const wrapper = ({ children }) => <AuthProvider>{children}</AuthProvider>;

async function renderAuth() {
  const hook = renderHook(() => useAuth(), { wrapper });
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  return hook;
}

describe("AuthProvider", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    tokenStore.get.mockReturnValue(null);
  });

  describe("restoring a session", () => {
    it("is signed out when there is no stored token", async () => {
      const { result } = await renderAuth();

      expect(result.current.user).toBeNull();
      expect(result.current.isAuthenticated).toBe(false);
      expect(api.me).not.toHaveBeenCalled();
    });

    it("validates a stored token and signs the user in", async () => {
      tokenStore.get.mockReturnValue("stored-token");
      api.me.mockResolvedValue({ user });

      const { result } = await renderAuth();

      expect(result.current.user).toEqual(user);
      expect(result.current.isAuthenticated).toBe(true);
    });

    it("accepts a response that is the user itself", async () => {
      tokenStore.get.mockReturnValue("stored-token");
      api.me.mockResolvedValue(user);

      const { result } = await renderAuth();

      expect(result.current.user).toEqual(user);
    });

    it("discards a token the server rejects", async () => {
      tokenStore.get.mockReturnValue("revoked-token");
      api.me.mockRejectedValue(new Error("unauthorized"));

      const { result } = await renderAuth();

      expect(result.current.user).toBeNull();
      expect(tokenStore.clear).toHaveBeenCalled();
    });

    it("keeps loading until the token check has finished", async () => {
      tokenStore.get.mockReturnValue("stored-token");
      let finish = () => {};
      api.me.mockReturnValue(
        new Promise((resolve) => {
          finish = () => resolve({ user });
        }),
      );

      const { result } = renderHook(() => useAuth(), { wrapper });
      expect(result.current.loading).toBe(true);

      await act(async () => finish());

      expect(result.current.loading).toBe(false);
      expect(result.current.user).toEqual(user);
    });
  });

  describe("login", () => {
    it("stores the token and returns the signed in user", async () => {
      api.login.mockResolvedValue({ token: "new-token", user });
      const { result } = await renderAuth();

      let returned;
      await act(async () => {
        returned = await result.current.login("ada@desk.com", "secret123");
      });

      expect(api.login).toHaveBeenCalledWith({
        email: "ada@desk.com",
        password: "secret123",
      });
      expect(tokenStore.set).toHaveBeenCalledWith("new-token");
      expect(returned).toEqual(user);
      expect(result.current.user).toEqual(user);
    });

    it("stays signed out and rethrows when the server rejects the login", async () => {
      api.login.mockRejectedValue(new Error("invalid credentials"));
      const { result } = await renderAuth();

      await expect(
        act(async () => {
          await result.current.login("ada@desk.com", "wrong");
        }),
      ).rejects.toThrow("invalid credentials");

      expect(result.current.user).toBeNull();
      expect(tokenStore.set).not.toHaveBeenCalled();
    });
  });

  describe("register", () => {
    it("creates the account and signs the new user in", async () => {
      api.register.mockResolvedValue({ token: "reg-token", user });
      const { result } = await renderAuth();

      await act(async () => {
        await result.current.register(
          "Ada Lovelace",
          "ada@desk.com",
          "secret123",
        );
      });

      expect(api.register).toHaveBeenCalledWith({
        name: "Ada Lovelace",
        email: "ada@desk.com",
        password: "secret123",
      });
      expect(tokenStore.set).toHaveBeenCalledWith("reg-token");
      expect(result.current.user).toEqual(user);
    });

    it("rethrows registration errors", async () => {
      api.register.mockRejectedValue(new Error("email already registered"));
      const { result } = await renderAuth();

      await expect(
        act(async () => {
          await result.current.register("Ada", "ada@desk.com", "secret123");
        }),
      ).rejects.toThrow("email already registered");
      expect(result.current.user).toBeNull();
    });
  });

  describe("logout", () => {
    it("clears the token and the user", async () => {
      tokenStore.get.mockReturnValue("stored-token");
      api.me.mockResolvedValue({ user });
      const { result } = await renderAuth();

      act(() => result.current.logout());

      expect(tokenStore.clear).toHaveBeenCalled();
      expect(result.current.user).toBeNull();
      expect(result.current.isAuthenticated).toBe(false);
    });
  });

  describe("useAuth", () => {
    it("throws outside an AuthProvider", () => {
      // React logs the thrown error; keep the test output clean.
      vi.spyOn(console, "error").mockImplementation(() => {});

      expect(() => renderHook(() => useAuth())).toThrow(
        "useAuth must be used within an AuthProvider",
      );
    });
  });
});
