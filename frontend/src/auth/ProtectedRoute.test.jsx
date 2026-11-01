import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useAuth } from "./AuthContext";
import ProtectedRoute from "./ProtectedRoute";

vi.mock("./AuthContext", () => ({ useAuth: vi.fn() }));

const mockedUseAuth = vi.mocked(useAuth);

// Shows where the redirect came from, so the test can check the saved location.
function SignInProbe() {
  const location = useLocation();
  return <p>sign in page, came from {location.state?.from}</p>;
}

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route
          path="/dashboard"
          element={
            <ProtectedRoute>
              <p>dashboard content</p>
            </ProtectedRoute>
          }
        />
        <Route path="/signin" element={<SignInProbe />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("ProtectedRoute", () => {
  beforeEach(() => {
    mockedUseAuth.mockReset();
  });

  it("renders its children for a signed in user", () => {
    mockedUseAuth.mockReturnValue({ isAuthenticated: true, loading: false });
    renderAt("/dashboard");

    expect(screen.getByText("dashboard content")).toBeInTheDocument();
  });

  it("redirects an anonymous visitor to sign in and remembers the origin", () => {
    mockedUseAuth.mockReturnValue({ isAuthenticated: false, loading: false });
    renderAt("/dashboard");

    expect(screen.queryByText("dashboard content")).not.toBeInTheDocument();
    expect(
      screen.getByText("sign in page, came from /dashboard"),
    ).toBeInTheDocument();
  });

  it("shows a loader while the session is being restored", () => {
    mockedUseAuth.mockReturnValue({ isAuthenticated: false, loading: true });
    renderAt("/dashboard");

    expect(screen.getByText("Restoring session…")).toBeInTheDocument();
    expect(screen.queryByText("dashboard content")).not.toBeInTheDocument();
    expect(screen.queryByText(/sign in page/)).not.toBeInTheDocument();
  });
});
