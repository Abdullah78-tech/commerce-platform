import type { StorefrontConfiguration } from "@/storefront/types";

export type ThemeId = "electronics" | "beauty" | "furniture";

export interface StorefrontTheme {
  id: ThemeId;
  displayName: string;
  eyebrow: string;
  heroTitle: string;
  heroDescription: string;
  featuredLabel: string;
  editorialNote: string;
  featuredProductSlug: string;
}

export const storefrontThemes: Record<ThemeId, StorefrontTheme> = {
  electronics: {
    id: "electronics",
    displayName: "Volt & Form",
    eyebrow: "Engineered for the everyday",
    heroTitle: "Clarity in every detail.",
    heroDescription:
      "Purposeful technology, carefully specified and ready for the way you work.",
    featuredLabel: "The precision edit",
    editorialNote: "Measured performance. Considered form.",
    featuredProductSlug: "axis-headphones",
  },
  beauty: {
    id: "beauty",
    displayName: "Élan Atelier",
    eyebrow: "Quiet rituals, beautifully made",
    heroTitle: "Comfort, composed.",
    heroDescription:
      "An intimate edit of thoughtful essentials, presented with warmth and discretion.",
    featuredLabel: "The soft essentials",
    editorialNote: "For the private rituals that shape a day.",
    featuredProductSlug: "silk-balance-set",
  },
  furniture: {
    id: "furniture",
    displayName: "Still House",
    eyebrow: "Objects for considered rooms",
    heroTitle: "Space to live well.",
    heroDescription:
      "Architectural furniture in honest materials, designed for calm and lasting use.",
    featuredLabel: "The living collection",
    editorialNote: "Natural materials. Enduring proportions.",
    featuredProductSlug: "harbor-lounge-chair",
  },
};

const aliases: Record<string, ThemeId> = {
  "electronics.localhost": "electronics",
  "beauty.localhost": "beauty",
  "furniture.localhost": "furniture",
  electronics: "electronics",
  "undergarments-beauty": "beauty",
  beauty: "beauty",
  furniture: "furniture",
};

export function selectStorefrontTheme(
  configuration: StorefrontConfiguration,
  requestHostname?: string,
): StorefrontTheme {
  const hostname = requestHostname?.split(":", 1)[0]?.toLowerCase();
  const publishedPreset = configuration.presentation?.theme.preset;
  const id =
    (publishedPreset && publishedPreset !== "custom" && publishedPreset) ||
    (hostname && aliases[hostname]) ||
    aliases[configuration.canonical_hostname] ||
    aliases[configuration.slug] ||
    "electronics";
  return storefrontThemes[id];
}
