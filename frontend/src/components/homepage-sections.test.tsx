import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { HomepageSections } from "@/components/homepage-sections";
import type { PublicHomepageSection } from "@/storefront/types";

const media = {
  url: "/api/v1/storefront/media/01990000-0000-7000-8000-000000000001",
  mime_type: "image/webp",
  width: 1200,
  height: 800,
};

const sections: PublicHomepageSection[] = [
  {
    type: "hero",
    key: "hero",
    content: {
      title: "Welcome home",
      body: "A considered collection.",
      media,
      media_alt_text: "A chair beside a sunlit window",
      decorative: false,
      call_to_action_label: "Shop now",
      call_to_action_link: { href: "/products", external: false },
    },
  },
  {
    type: "announcement",
    key: "announcement",
    content: {
      text: "Read our journal",
      link: { href: "https://example.com/journal", external: true },
    },
  },
  {
    type: "featured_products",
    key: "products",
    content: { title: "Products", product_slugs: ["lounge-chair"] },
  },
  {
    type: "featured_categories",
    key: "categories",
    content: { title: "Categories", category_slugs: ["seating"] },
  },
  {
    type: "featured_collections",
    key: "collections",
    content: { title: "Collections", collection_slugs: ["quiet-room"] },
  },
  {
    type: "image_with_text",
    key: "story",
    content: {
      title: "Made carefully",
      body: "Built by hand.",
      media,
      media_alt_text: "An artisan finishing a wooden chair",
      image_position: "start",
      link_label: "Our story",
      link: { href: "/collections/quiet-room", external: false },
    },
  },
  {
    type: "trust_features",
    key: "trust",
    content: {
      title: "Why shop with us",
      features: [
        {
          icon: "quality",
          title: "Made well",
          body: "Materials selected with care.",
        },
      ],
    },
  },
  {
    type: "newsletter",
    key: "newsletter",
    content: { title: "Stay informed", body: "Subscriptions are coming soon." },
  },
];

describe("HomepageSections", () => {
  it("renders all eight configured section types in deterministic order", () => {
    const { container } = render(<HomepageSections sections={sections} />);
    expect(
      Array.from(container.querySelectorAll("section")).map((section) =>
        section.textContent?.trim(),
      ),
    ).toEqual([
      "Welcome homeA considered collection.Shop now",
      "Read our journalLearn more",
      "ProductsLounge Chair",
      "CategoriesSeating",
      "CollectionsQuiet Room",
      "Made carefullyBuilt by hand.Our story",
      "Why shop with usMade wellMaterials selected with care.",
      "Stay informedSubscriptions are coming soon.Email newsletter subscriptions are coming soon.",
    ]);
    expect(
      screen.getByRole("heading", { level: 1, name: "Welcome home" }),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", { level: 2, name: "Made carefully" }),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", { level: 3, name: "Made well" }),
    ).toBeVisible();
  });

  it("preserves safe links and explicit media accessibility", () => {
    render(<HomepageSections sections={sections} />);
    expect(screen.getByRole("link", { name: "Shop now" })).toHaveAttribute(
      "href",
      "/products",
    );
    expect(screen.getByRole("link", { name: "Learn more" })).toHaveAttribute(
      "rel",
      "noopener noreferrer external",
    );
    expect(
      screen.getByRole("img", { name: "A chair beside a sunlit window" }),
    ).toBeVisible();
    expect(
      screen.getByRole("img", { name: "An artisan finishing a wooden chair" }),
    ).toBeVisible();
  });

  it("renders explicitly decorative hero media with empty alt text", () => {
    const decorative = structuredClone(sections[0]!);
    decorative.content.media_alt_text = null;
    decorative.content.decorative = true;
    const { container } = render(<HomepageSections sections={[decorative]} />);
    expect(container.querySelector("img")).toHaveAttribute("alt", "");
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("keeps the newsletter control visibly disabled and non-submitting", () => {
    render(<HomepageSections sections={[sections[7]!]} />);
    const newsletter = screen
      .getByRole("heading", { name: "Stay informed" })
      .closest("section");
    expect(newsletter).not.toBeNull();
    expect(within(newsletter!).getByRole("textbox")).toBeDisabled();
    expect(newsletter!.querySelector("form")).toBeNull();
  });
});
