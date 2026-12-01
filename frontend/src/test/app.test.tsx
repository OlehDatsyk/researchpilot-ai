import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ReportView } from "@/components/ReportView";
import { api, ApiError, qs, setAccessToken } from "@/lib/api";
import { AuthProvider, WorkspaceProvider } from "@/lib/auth";
import { safeHttpUrl } from "@/lib/utils";
import { LoginPage } from "@/pages/AuthPages";
import { sampleReport } from "./fixtures";

function jsonResponse(status: number, body: unknown) {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function wrap(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("safeHttpUrl", () => {
  it("allows http(s) and rejects dangerous schemes", () => {
    expect(safeHttpUrl("https://example.com/a")).toBe("https://example.com/a");
    expect(safeHttpUrl("javascript:alert(1)")).toBeNull();
    expect(safeHttpUrl("data:text/html,<b>")).toBeNull();
    expect(safeHttpUrl("https://user:pw@example.com")).toBeNull();
    expect(safeHttpUrl("not a url")).toBeNull();
  });

  it("builds query strings without empty values", () => {
    expect(qs({ a: "1", b: "", c: undefined, d: false })).toBe("?a=1&d=false");
    expect(qs({})).toBe("");
  });
});

describe("api client", () => {
  it("refreshes the access token once on 401 and retries", async () => {
    setAccessToken("expired");
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(jsonResponse(401, { detail: "expired" }))
      .mockResolvedValueOnce(jsonResponse(200, { access_token: "fresh" }))
      .mockResolvedValueOnce(jsonResponse(200, { ok: true }));
    await expect(api("/api/users/me")).resolves.toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    const retryHeaders = fetchMock.mock.calls[2][1]?.headers as Record<string, string>;
    expect(retryHeaders.Authorization).toBe("Bearer fresh");
    expect(fetchMock.mock.calls[1][0]).toBe("/api/auth/refresh");
  });

  it("surfaces validation errors from the server", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      jsonResponse(422, { detail: "Invalid request", errors: [{ field: "question", message: "too short" }] }),
    );
    const err = (await api("/api/x", { method: "POST", body: {} }).catch((e) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(422);
    expect(err.message).toContain("question: too short");
  });

  it("reports network failures clearly", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(api("/api/x")).rejects.toThrow(/Cannot reach the server/);
  });
});

describe("ReportView", () => {
  it("renders citations, labels unsupported claims and never links unsafe URLs", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(401, { detail: "no session" }));
    wrap(
      <AuthProvider>
        <WorkspaceProvider>
          <ReportView report={sampleReport} />
        </WorkspaceProvider>
      </AuthProvider>,
    );
    expect(screen.getByText("Widgets cure everything.").parentElement).toHaveTextContent("unsupported");
    expect(screen.getByText("interpretation")).toBeInTheDocument();
    expect(screen.getByText("(check citation)")).toBeInTheDocument();
    const study = screen.getByRole("link", { name: "Widget study" });
    expect(study).toHaveAttribute("href", "https://study.example.edu/w");
    expect(study).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(screen.queryByRole("link", { name: "Malicious link" })).toBeNull();
    expect(screen.getByText("Malicious link")).toBeInTheDocument();
    expect(screen.getByText(/2 invalid citations removed/)).toBeInTheDocument();
    expect(screen.getByText(/page metadata/)).toBeInTheDocument();
  });
});

describe("LoginPage", () => {
  it("shows the server error when sign-in fails", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/auth/refresh")) return jsonResponse(401, { detail: "no session" });
      if (url.endsWith("/api/auth/login")) return jsonResponse(401, { detail: "Incorrect e-mail or password" });
      return jsonResponse(404, { detail: "not found" });
    });
    wrap(
      <AuthProvider>
        <WorkspaceProvider>
          <LoginPage />
        </WorkspaceProvider>
      </AuthProvider>,
    );
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("E-mail"), "a@example.com");
    await user.type(screen.getByLabelText("Password"), "wrong-password-1");
    await user.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => expect(screen.getByText("Incorrect e-mail or password")).toBeInTheDocument());
  });
});
