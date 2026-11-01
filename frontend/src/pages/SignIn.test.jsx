import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useAuth } from "../auth/AuthContext";
import SignIn from "./SignIn";

vi.mock("../auth/AuthContext", () => ({ useAuth: vi.fn() }));

const mockedUseAuth = vi.mocked(useAuth);
const login = vi.fn();

// Stands in for whatever page sign in redirects to.
function Destination() {
  const location = useLocation();
  return <p>arrived at {location.pathname}</p>;
}

function renderSignIn(entry = "/signin") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/signin" element={<SignIn />} />
        <Route path="*" element={<Destination />} />
      </Routes>
    </MemoryRouter>,
  );
}

const email = () => screen.getByLabelText("Email");
const password = () => screen.getByLabelText("Password");
const submit = () => screen.getByRole("button", { name: "Sign in" });

async function fillAndSubmit(user = userEvent) {
  await user.type(email(), "ada@desk.com");
  await user.type(password(), "secret123");
  await user.click(submit());
}

describe("SignIn page", () => {
  beforeEach(() => {
    login.mockReset();
    mockedUseAuth.mockReset();
    mockedUseAuth.mockReturnValue({ login });
  });

  it("renders the sign in form", () => {
    renderSignIn();

    expect(
      screen.getByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(email()).toHaveAttribute("type", "email");
    expect(password()).toHaveAttribute("type", "password");
    expect(
      screen.getByRole("link", { name: "Create an account" }),
    ).toHaveAttribute("href", "/signup");
  });

  it("signs in and opens the dashboard", async () => {
    login.mockResolvedValue({ id: "u1" });
    renderSignIn();

    await userEvent.type(email(), "ada@desk.com");
    await userEvent.type(password(), "secret123");
    await userEvent.click(submit());

    expect(login).toHaveBeenCalledWith("ada@desk.com", "secret123");
    expect(
      await screen.findByText("arrived at /dashboard"),
    ).toBeInTheDocument();
  });

  it("returns the user to the page they were trying to open", async () => {
    login.mockResolvedValue({ id: "u1" });
    renderSignIn({ pathname: "/signin", state: { from: "/trades" } });

    await fillAndSubmit();

    expect(await screen.findByText("arrived at /trades")).toBeInTheDocument();
  });

  it("shows the error message and stays on the page", async () => {
    login.mockRejectedValue(new Error("invalid credentials"));
    renderSignIn();

    await fillAndSubmit();

    expect(await screen.findByText("invalid credentials")).toBeInTheDocument();
    expect(screen.queryByText(/arrived at/)).not.toBeInTheDocument();
  });

  it("falls back to a generic message when the error has none", async () => {
    login.mockRejectedValue(new Error(""));
    renderSignIn();

    await fillAndSubmit();

    expect(await screen.findByText("Sign in failed.")).toBeInTheDocument();
  });

  it("disables the button and shows progress while signing in", async () => {
    let finish = () => {};
    login.mockReturnValue(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    renderSignIn();

    await fillAndSubmit();

    expect(screen.getByRole("button", { name: "Signing in…" })).toBeDisabled();

    finish();
    expect(
      await screen.findByText("arrived at /dashboard"),
    ).toBeInTheDocument();
  });
});
