import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useAuth } from "./AuthContext";
import PublicOnlyRoute from "./PublicOnlyRoute";

vi.mock("./AuthContext", () => ({ useAuth: vi.fn() }));

const mockedUseAuth = vi.mocked(useAuth);

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route
          path="/signin"
          element={
            <PublicOnlyRoute>
              <p>sign in form</p>
            </PublicOnlyRoute>
          }
        />
        <Route path="/dashboard" element={<p>dashboard page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("PublicOnlyRoute", () => {
  beforeEach(() => {
    mockedUseAuth.mockReset();
  });

  it("shows its children to an anonymous visitor", () => {
    mockedUseAuth.mockReturnValue({ isAuthenticated: false, loading: false });
    renderAt("/signin");

    expect(screen.getByText("sign in form")).toBeInTheDocument();
  });

  it("sends a signed in user to the dashboard", () => {
    mockedUseAuth.mockReturnValue({ isAuthenticated: true, loading: false });
    renderAt("/signin");

    expect(screen.getByText("dashboard page")).toBeInTheDocument();
    expect(screen.queryByText("sign in form")).not.toBeInTheDocument();
  });

  it("renders nothing while the session is being restored", () => {
    mockedUseAuth.mockReturnValue({ isAuthenticated: true, loading: true });
    const { container } = renderAt("/signin");

    expect(container).toBeEmptyDOMElement();
  });
});
