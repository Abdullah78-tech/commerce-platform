import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StoreHeader } from "@/components/store-header";
import type { StorefrontConfiguration } from "@/storefront/types";

const configuration = {
  name: "Still House",
  slug: "furniture",
  canonical_hostname: "furniture.localhost",
  currency: { code: "USD", minor_unit_count: 2 },
  presentation: null,
};

const configured = {
  ...configuration,
  presentation: {
    branding: {
      display_name: "Published House",
      tagline: null,
      announcement_text: null,
      announcement_enabled: false,
      logo: null,
      favicon: null,
      social_image: null,
      support_email: null,
      support_phone: null,
      social_links: [],
    },
    theme: {
      preset: "furniture",
      palette: {
        background: "#FFFFFF",
        surface: "#F3F4F6",
        text: "#111827",
        muted_text: "#4B5563",
        primary: "#1D4ED8",
        primary_text: "#FFFFFF",
        border: "#D1D5DB",
      },
      typography: "modern",
      button_style: "solid",
      corner_radius: "subtle",
      spacing_density: "comfortable",
      product_card_style: "bordered",
      header_style: "minimal",
      footer_style: "columns",
    },
    navigation: {
      header: [
        {
          label: "Shop",
          href: "/products",
          external: false,
          children: [
            {
              label: "Seating",
              href: "/categories/seating",
              external: false,
              children: [],
            },
            {
              label: "Journal",
              href: "https://example.com/journal",
              external: true,
              children: [],
            },
          ],
        },
      ],
      footer: [],
    },
    homepage: [],
  },
} satisfies StorefrontConfiguration;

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

  it("preserves nested desktop navigation and protected external links", () => {
    render(
      <StoreHeader
        configuration={configured}
        categories={[]}
        collections={[]}
      />,
    );
    const desktop = screen.getByRole("navigation", {
      name: "Primary navigation",
    });
    expect(
      screen.getByRole("link", { name: "Published House, home" }),
    ).toBeVisible();
    const parent = within(desktop).getByRole("link", { name: "Shop" });
    const parentItem = parent.closest("li");
    expect(parentItem).not.toBeNull();
    const child = within(parentItem!).getByRole("link", { name: "Seating" });
    expect(child).toHaveAttribute("href", "/categories/seating");
    child.focus();
    expect(child).toHaveFocus();
    expect(within(parentItem!).getByRole("list")).toContainElement(child);
    expect(
      within(parentItem!).getByRole("link", { name: "Journal" }),
    ).toHaveAttribute("rel", "noopener noreferrer external");
  });

  it("keeps nested mobile links operable and closes after navigation", () => {
    render(
      <StoreHeader
        configuration={configured}
        categories={[]}
        collections={[]}
      />,
    );
    const menu = screen.getByRole("button", { name: "Menu" });
    fireEvent.click(menu);
    const dialog = screen.getByRole("dialog", { name: "Mobile navigation" });
    const child = within(dialog).getByRole("link", { name: "Seating" });
    child.focus();
    expect(child).toHaveFocus();
    child.addEventListener("click", (event) => event.preventDefault());
    fireEvent.click(child);
    expect(
      screen.queryByRole("dialog", { name: "Mobile navigation" }),
    ).toBeNull();
    expect(menu).toHaveFocus();
  });
});
