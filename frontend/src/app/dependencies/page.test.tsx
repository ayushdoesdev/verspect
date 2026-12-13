import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import DependenciesPage from "./page";

vi.mock("@/lib/auth-context", () => ({
  useRequireAuth: () => ({ isAuthenticated: true }),
}));
vi.mock("@/lib/nav-router", () => ({ useNavRouter: () => ({}) }));
vi.mock("@/components/layout/app-shell", () => ({
  AppShell: ({ children }: { children: ReactNode }) => children,
  PageHeader: ({ actions }: { actions: ReactNode }) => actions,
}));
vi.mock("@/components/navigation/nav-link", () => ({
  NavLink: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("@/lib/api", () => ({
  api: {
    me: async () => ({ github_login: "tester" }),
    dependencies: vi.fn(async (query: string) => {
      const page = Number(new URLSearchParams(query).get("page"));
      return {
        items: [{ id: "1", package_name: "react", status: "outdated", usage_count: 3 }],
        page,
        pages: 2,
        total: 51,
        has_next: page === 1,
        has_prev: page === 2,
      };
    }),
  },
}));

function lastRequest() {
  const query = vi.mocked(api.dependencies).mock.calls.at(-1)?.[0];
  return Object.fromEntries(new URLSearchParams(query));
}

describe("Dependencies sorting", () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <DependenciesPage />
      </QueryClientProvider>,
    );
    await screen.findByText("Page 1 of 2 (51 packages)");
  });

  it("keeps the existing default and sends each sort to the API", async () => {
    const sort = screen.getByRole("combobox", { name: "Sort by" });
    expect(lastRequest()).toEqual({
      page: "1",
      page_size: "50",
      sort_by: "risk_score",
      sort_order: "desc",
    });

    for (const [sort_by, sort_order] of [
      ["package_name", "asc"],
      ["usage_count", "desc"],
      ["health_score", "asc"],
    ]) {
      fireEvent.change(sort, { target: { value: sort_by } });
      await waitFor(() => expect(lastRequest()).toMatchObject({ sort_by, sort_order }));
    }
  });

  it("resets pagination on sort while keeping the search and status filter", async () => {
    fireEvent.change(screen.getByPlaceholderText("Search packages…"), {
      target: { value: "react" },
    });
    fireEvent.click(screen.getByRole("button", { name: "outdated" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByText("Page 2 of 2 (51 packages)");

    fireEvent.change(screen.getByRole("combobox", { name: "Sort by" }), {
      target: { value: "usage_count" },
    });
    await screen.findByText("Page 1 of 2 (51 packages)");
    const expected = {
      search: "react",
      is_outdated: "true",
      sort_by: "usage_count",
      sort_order: "desc",
    };
    expect(lastRequest()).toMatchObject({ ...expected, page: "1" });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByText("Page 2 of 2 (51 packages)");
    expect(lastRequest()).toMatchObject({ ...expected, page: "2" });
  });
});
