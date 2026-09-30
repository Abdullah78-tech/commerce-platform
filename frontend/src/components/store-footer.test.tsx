import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StoreFooter } from "@/components/store-footer";
import type { StorefrontConfiguration } from "@/storefront/types";

describe("StoreFooter", () => {
  it("renders configured parent and child links as a semantic hierarchy", () => {
    const configuration = {
      name: "Fallback",
      slug: "store",
      canonical_hostname: "store.example",
      currency: { code: "USD", minor_unit_count: 2 },
      presentation: {
        branding: {
          display_name: "Published Store",
          tagline: "Published tagline",
          support_email: null,
          support_phone: null,
          social_links: [],
        },
        navigation: {
          footer: [
            {
              label: "About",
              href: "/about",
              external: false,
              children: [
                {
                  label: "Journal",
                  href: "https://example.com/journal",
                  external: true,
                  children: [],
                },
              ],
            },
          ],
        },
      },
    } as unknown as StorefrontConfiguration;
    render(<StoreFooter configuration={configuration} />);
    expect(screen.getByText("Published Store")).toBeVisible();
    expect(screen.getByText("Published tagline")).toBeVisible();
    const navigation = screen.getByRole("navigation", {
      name: "Footer navigation",
    });
    const parent = within(navigation).getByRole("link", { name: "About" });
    const parentItem = parent.closest("li");
    expect(parentItem).not.toBeNull();
    const child = within(parentItem!).getByRole("link", { name: "Journal" });
    expect(within(parentItem!).getByRole("list")).toContainElement(child);
    expect(child).toHaveAttribute("target", "_blank");
    expect(child).toHaveAttribute("rel", "noopener noreferrer external");
  });
});
