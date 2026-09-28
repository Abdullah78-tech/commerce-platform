import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StoreHeader } from "@/components/store-header";

const configuration = {
  name: "Still House",
  slug: "furniture",
  canonical_hostname: "furniture.localhost",
  currency: { code: "USD", minor_unit_count: 2 },
};

describe("StoreHeader", () => {
  it("opens, focuses, and closes the accessible mobile navigation", () => {
    render(
      <StoreHeader
        configuration={configuration}
        categories={[{ name: "Seating", slug: "seating", parent_slug: null }]}
        collections={[]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Menu" }));
    const dialog = screen.getByRole("dialog", { name: "Mobile navigation" });
    expect(dialog).toHaveAttribute("data-open", "true");
    expect(
      within(dialog).getByRole("button", { name: "Close menu" }),
    ).toHaveFocus();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(
      screen.queryByRole("dialog", { name: "Mobile navigation" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Menu" })).toHaveFocus();
  });

  it("marks cart behavior as unavailable", () => {
    render(
      <StoreHeader
        configuration={configuration}
        categories={[]}
        collections={[]}
      />,
    );
    expect(screen.getByRole("button", { name: "Cart" })).toBeDisabled();
    expect(
      screen.getByText("Cart will be available in a future release."),
    ).toBeInTheDocument();
  });
});
