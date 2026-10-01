import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { push, listAuthorizedStores } = vi.hoisted(() => ({
  push: vi.fn(),
  listAuthorizedStores: vi.fn(),
}));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/admin/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/admin/client")>()),
  listAuthorizedStores,
}));

import { StoreChooser } from "@/components/admin/store-chooser";

const STORE_ID = "01990000-0000-7000-8000-000000000010";

describe("authorized store chooser", () => {
  beforeEach(() => {
    push.mockReset();
    listAuthorizedStores.mockReset().mockResolvedValue({
      items: [
        {
          id: STORE_ID,
          name: "Example Store",
          slug: "example-store",
          authorization_scope: "store",
          role: "store_admin",
        },
      ],
      next_cursor: null,
    });
  });

  it("shows only the safe authorized projection and routes by its opaque identifier", async () => {
    render(<StoreChooser />);
    const store = await screen.findByRole("button", { name: /Example Store/ });
    expect(screen.getByText("/example-store")).toBeVisible();
    expect(screen.queryByText(STORE_ID)).toBeNull();
    fireEvent.click(store);
    expect(push).toHaveBeenCalledWith(`/admin/stores/${STORE_ID}/storefront`);
  });

  it("searches with a bounded query and renders an explicit empty state", async () => {
    listAuthorizedStores.mockResolvedValueOnce({
      items: [],
      next_cursor: null,
    });
    render(<StoreChooser />);
    expect(
      await screen.findByText("No active authorized stores found."),
    ).toBeVisible();
    fireEvent.change(screen.getByLabelText("Search stores"), {
      target: { value: "chairs" },
    });
    await waitFor(() =>
      expect(listAuthorizedStores).toHaveBeenLastCalledWith({
        search: "chairs",
      }),
    );
  });
});
