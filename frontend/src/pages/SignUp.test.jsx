import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useAuth } from "../auth/AuthContext";
import SignUp from "./SignUp";

vi.mock("../auth/AuthContext", () => ({ useAuth: vi.fn() }));

const mockedUseAuth = vi.mocked(useAuth);
const register = vi.fn();

function Destination() {
  const location = useLocation();
  return <p>arrived at {location.pathname}</p>;
}

function renderSignUp() {
  return render(
    <MemoryRouter initialEntries={["/signup"]}>
      <Routes>
        <Route path="/signup" element={<SignUp />} />
        <Route path="*" element={<Destination />} />
      </Routes>
    </MemoryRouter>,
  );
}

async function fill({
  name = "Ada Lovelace",
  email = "ada@desk.com",
  password = "secret123",
  confirm = password,
} = {}) {
  await userEvent.type(screen.getByLabelText("Name"), name);
  await userEvent.type(screen.getByLabelText("Email"), email);
  await userEvent.type(screen.getByLabelText("Password"), password);
  await userEvent.type(screen.getByLabelText("Confirm password"), confirm);
}

const submit = () => screen.getByRole("button", { name: "Create account" });

describe("SignUp page", () => {
  beforeEach(() => {
    register.mockReset();
    mockedUseAuth.mockReset();
    mockedUseAuth.mockReturnValue({ register });
  });

  it("renders the registration form", () => {
    renderSignUp();

    expect(
      screen.getByRole("heading", { name: "Create your account" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/signin",
    );
  });

  it.each([
    [{ password: "short" }, "Password must be at least 8 characters."],
    [
      { password: "secret123", confirm: "different1" },
      "Passwords do not match.",
    ],
  ])("rejects %j with %j", async (form, message) => {
    renderSignUp();
    await fill(form);

    await userEvent.click(submit());

    expect(screen.getByText(message)).toBeInTheDocument();
    expect(register).not.toHaveBeenCalled();
  });

  it("registers with a trimmed name and opens the dashboard", async () => {
    register.mockResolvedValue({ id: "u1" });
    renderSignUp();
    await fill({ name: "  Ada Lovelace  " });

    await userEvent.click(submit());

    expect(register).toHaveBeenCalledWith(
      "Ada Lovelace",
      "ada@desk.com",
      "secret123",
    );
    expect(
      await screen.findByText("arrived at /dashboard"),
    ).toBeInTheDocument();
  });

  it("shows the error message and stays on the page", async () => {
    register.mockRejectedValue(new Error("email already registered"));
    renderSignUp();
    await fill();

    await userEvent.click(submit());

    expect(
      await screen.findByText("email already registered"),
    ).toBeInTheDocument();
    expect(screen.queryByText(/arrived at/)).not.toBeInTheDocument();
  });

  it("falls back to a generic message when the error has none", async () => {
    register.mockRejectedValue(new Error(""));
    renderSignUp();
    await fill();

    await userEvent.click(submit());

    expect(
      await screen.findByText("Could not create the account."),
    ).toBeInTheDocument();
  });

  it("disables the button and shows progress while registering", async () => {
    let finish = () => {};
    register.mockReturnValue(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    renderSignUp();
    await fill();

    await userEvent.click(submit());

    expect(
      screen.getByRole("button", { name: "Creating account…" }),
    ).toBeDisabled();

    finish();
    expect(
      await screen.findByText("arrived at /dashboard"),
    ).toBeInTheDocument();
  });
});
