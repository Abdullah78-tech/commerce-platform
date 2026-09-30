import {
  StorefrontConfigurationError,
  StorefrontNotFoundError,
} from "@/storefront/errors";
import type {
  ProductQuery,
  PublicAttribute,
  PublicCategory,
  PublicCollection,
  PublicMedia,
  PublicStorefrontPresentation,
  PublicPrice,
  PublicProductDetail,
  PublicProductSummary,
  PublicVariant,
  StorefrontClient,
  StorefrontConfiguration,
} from "@/storefront/types";

type FixtureStore = {
  configuration: StorefrontConfiguration;
  categories: PublicCategory[];
  collections: PublicCollection[];
  products: PublicProductDetail[];
};

const ids = [
  "01990000-0000-7000-8000-000000000001",
  "01990000-0000-7000-8000-000000000002",
  "01990000-0000-7000-8000-000000000003",
  "01990000-0000-7000-8000-000000000004",
  "01990000-0000-7000-8000-000000000005",
  "01990000-0000-7000-8000-000000000006",
];

function presentation(
  displayName: string,
  preset: "electronics" | "beauty" | "furniture",
  categorySlug: string,
): PublicStorefrontPresentation {
  return {
    branding: {
      display_name: displayName,
      tagline: "A carefully considered online collection.",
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
      preset,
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
              label: "Featured category",
              href: `/categories/${categorySlug}`,
              external: false,
              children: [],
            },
          ],
        },
      ],
      footer: [
        {
          label: "Explore",
          href: "/products",
          external: false,
          children: [
            {
              label: "Search",
              href: "/search",
              external: false,
              children: [],
            },
          ],
        },
      ],
    },
    homepage: [],
  };
}

function image(path: string, alt: string, primary = false): PublicMedia {
  return {
    url: `/demo/${path}.svg`,
    alt_text: alt,
    width: 1200,
    height: 1400,
    mime_type: "image/svg+xml",
    is_primary: primary,
  };
}

function price(amount: number, currencyCode = "USD"): PublicPrice {
  return {
    amount_minor: amount,
    currency_code: currencyCode,
    minor_unit_count: 2,
  };
}

function variant(
  id: string,
  amount: number,
  option: [string, string, string, string],
  gallery: PublicMedia[],
  availability: PublicVariant["availability"] = "in_stock",
): PublicVariant {
  return {
    id,
    selections: [
      {
        option_code: option[0],
        option_name: option[1],
        value_code: option[2],
        value_name: option[3],
      },
    ],
    price: price(amount),
    selling_unit_code: "each",
    minimum_quantity: "1",
    quantity_step: "1",
    quantity_scale: 0,
    availability,
    gallery,
  };
}

function attribute(
  code: string,
  name: string,
  group: string,
  value: string,
): PublicAttribute {
  return {
    code,
    name,
    data_type: "short_text",
    unit_code: null,
    display_group: group,
    filterable: true,
    values: [
      {
        value,
        choice_code: value.toLowerCase().replaceAll(" ", "-"),
        choice_label: value,
      },
    ],
  };
}

function product(seed: {
  name: string;
  slug: string;
  description: string;
  image: string;
  amount: number;
  category: PublicCategory;
  collection: PublicCollection;
  variants: PublicVariant[];
  attributes: PublicAttribute[];
  availability?: PublicProductDetail["availability"];
}): PublicProductDetail {
  const primary = image(seed.image, `${seed.name}, studio view`, true);
  return {
    name: seed.name,
    slug: seed.slug,
    short_description: seed.description,
    description: {
      plain_text: seed.description,
      document: {
        type: "doc",
        content: [
          {
            type: "paragraph",
            content: [{ type: "text", text: seed.description }],
          },
          {
            type: "bullet_list",
            content: [
              {
                type: "list_item",
                content: [
                  {
                    type: "paragraph",
                    content: [
                      { type: "text", text: "Designed for lasting daily use" },
                    ],
                  },
                ],
              },
              {
                type: "list_item",
                content: [
                  {
                    type: "paragraph",
                    content: [
                      { type: "text", text: "Materials selected with care" },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
    },
    categories: [seed.category],
    collections: [seed.collection],
    attributes: seed.attributes,
    variants: seed.variants,
    price: price(seed.amount),
    primary_image: primary,
    gallery: [primary, image(seed.image, `${seed.name}, detail view`)],
    availability: seed.availability ?? "in_stock",
    related_products: [],
  };
}

const electronicsCategory = {
  name: "Personal audio",
  slug: "personal-audio",
  parent_slug: null,
};
const electronicsCollection = {
  name: "Precision series",
  slug: "precision-series",
  description: "Tools tuned for focused work and clear listening.",
};
const cameraCategory = { name: "Cameras", slug: "cameras", parent_slug: null };
const electronicsProducts = [
  product({
    name: "Axis Studio Headphones",
    slug: "axis-headphones",
    description:
      "Reference wireless headphones with adaptive acoustic control.",
    image: "electronics-axis",
    amount: 34900,
    category: electronicsCategory,
    collection: electronicsCollection,
    variants: [
      variant(
        ids[0],
        34900,
        ["finish", "Finish", "graphite", "Graphite"],
        [image("electronics-axis", "Graphite Axis headphones")],
      ),
      variant(
        ids[1],
        34900,
        ["finish", "Finish", "white", "Ceramic white"],
        [image("electronics-axis", "Ceramic white Axis headphones")],
      ),
    ],
    attributes: [
      attribute("battery-life", "Battery life", "Performance", "38 hours"),
      attribute("material", "Material", "Construction", "Anodized aluminum"),
    ],
  }),
  product({
    name: "Frame Pocket Camera",
    slug: "frame-camera",
    description:
      "A compact fixed-lens camera built for deliberate observation.",
    image: "electronics-camera",
    amount: 89900,
    category: cameraCategory,
    collection: electronicsCollection,
    variants: [
      variant(
        ids[2],
        89900,
        ["finish", "Finish", "black", "Satin black"],
        [image("electronics-camera", "Frame camera in satin black")],
      ),
    ],
    attributes: [
      attribute("sensor", "Sensor", "Imaging", "Full frame"),
      attribute("material", "Material", "Construction", "Magnesium alloy"),
    ],
  }),
];

const beautyCategory = {
  name: "Foundations",
  slug: "foundations",
  parent_slug: null,
};
const beautyCollection = {
  name: "Soft form",
  slug: "soft-form",
  description: "Quiet essentials shaped for ease and confidence.",
};
const ritualCategory = {
  name: "Daily ritual",
  slug: "daily-ritual",
  parent_slug: null,
};
const beautyProducts = [
  product({
    name: "Silk Balance Set",
    slug: "silk-balance-set",
    description:
      "A softly structured pairing in washable silk with considered support.",
    image: "beauty-silk",
    amount: 12800,
    category: beautyCategory,
    collection: beautyCollection,
    variants: [
      variant(
        ids[0],
        12800,
        ["color", "Color", "berry", "Deep berry"],
        [image("beauty-silk", "Silk set in deep berry")],
      ),
      variant(
        ids[1],
        12800,
        ["color", "Color", "rose", "Muted rose"],
        [image("beauty-silk", "Silk set in muted rose")],
      ),
    ],
    attributes: [
      attribute("material", "Material", "Composition", "Washable silk"),
      attribute("care", "Care", "Details", "Delicate wash"),
    ],
  }),
  product({
    name: "Petal Renewal Serum",
    slug: "petal-serum",
    description: "A light, replenishing serum for a composed morning ritual.",
    image: "beauty-serum",
    amount: 7400,
    category: ritualCategory,
    collection: beautyCollection,
    variants: [
      variant(
        ids[2],
        7400,
        ["size", "Size", "30ml", "30 ml"],
        [image("beauty-serum", "Petal Renewal Serum bottle")],
      ),
    ],
    attributes: [
      attribute("texture", "Texture", "Formula", "Silken gel"),
      attribute("finish", "Finish", "Formula", "Soft glow"),
    ],
  }),
];

const furnitureCategory = {
  name: "Seating",
  slug: "seating",
  parent_slug: null,
};
const furnitureCollection = {
  name: "Harbor room",
  slug: "harbor-room",
  description: "Low, generous forms for unhurried rooms.",
};
const tablesCategory = { name: "Tables", slug: "tables", parent_slug: null };
const furnitureProducts = [
  product({
    name: "Harbor Lounge Chair",
    slug: "harbor-lounge-chair",
    description:
      "A low lounge chair with a solid walnut frame and generous linen upholstery.",
    image: "furniture-chair",
    amount: 189500,
    category: furnitureCategory,
    collection: furnitureCollection,
    variants: [
      variant(
        ids[0],
        189500,
        ["fabric", "Upholstery", "sand", "Sand linen"],
        [image("furniture-chair", "Harbor chair in sand linen")],
      ),
      variant(
        ids[1],
        194500,
        ["fabric", "Upholstery", "olive", "Muted olive wool"],
        [image("furniture-chair", "Harbor chair in muted olive wool")],
      ),
    ],
    attributes: [
      attribute("frame", "Frame", "Materials", "Solid walnut"),
      attribute("upholstery", "Upholstery", "Materials", "Belgian linen"),
    ],
  }),
  product({
    name: "Contour Side Table",
    slug: "contour-side-table",
    description:
      "A sculpted walnut table balanced on a quiet architectural base.",
    image: "furniture-table",
    amount: 68000,
    category: tablesCategory,
    collection: furnitureCollection,
    variants: [
      variant(
        ids[2],
        68000,
        ["finish", "Finish", "walnut", "Natural walnut"],
        [image("furniture-table", "Contour side table in walnut")],
      ),
    ],
    attributes: [
      attribute("material", "Material", "Materials", "American walnut"),
      attribute("finish", "Finish", "Materials", "Natural oil"),
    ],
  }),
];

function withRelated(products: PublicProductDetail[]): PublicProductDetail[] {
  return products.map((item) => ({
    ...item,
    related_products: products
      .filter((candidate) => candidate.slug !== item.slug)
      .map(summary),
  }));
}

function summary(item: PublicProductDetail): PublicProductSummary {
  return {
    name: item.name,
    slug: item.slug,
    short_description: item.short_description,
    price: item.price,
    primary_image: item.primary_image,
    availability: item.availability,
  };
}

const stores: Record<string, FixtureStore> = {
  "electronics.localhost": {
    configuration: {
      name: "Volt & Form",
      slug: "electronics",
      canonical_hostname: "electronics.localhost",
      currency: { code: "USD", minor_unit_count: 2 },
      presentation: presentation(
        "Volt & Form",
        "electronics",
        "personal-audio",
      ),
    },
    categories: [electronicsCategory, cameraCategory],
    collections: [electronicsCollection],
    products: withRelated(electronicsProducts),
  },
  "beauty.localhost": {
    configuration: {
      name: "Élan Atelier",
      slug: "beauty",
      canonical_hostname: "beauty.localhost",
      currency: { code: "USD", minor_unit_count: 2 },
      presentation: presentation("Élan Atelier", "beauty", "foundations"),
    },
    categories: [beautyCategory, ritualCategory],
    collections: [beautyCollection],
    products: withRelated(beautyProducts),
  },
  "furniture.localhost": {
    configuration: {
      name: "Still House",
      slug: "furniture",
      canonical_hostname: "furniture.localhost",
      currency: { code: "USD", minor_unit_count: 2 },
      presentation: presentation("Still House", "furniture", "seating"),
    },
    categories: [furnitureCategory, tablesCategory],
    collections: [furnitureCollection],
    products: withRelated(furnitureProducts),
  },
};

class FixtureClient implements StorefrontClient {
  constructor(private readonly store: FixtureStore) {}
  async configuration() {
    return this.store.configuration;
  }
  async categories() {
    return { items: this.store.categories, next_cursor: null };
  }
  async category(slug: string) {
    const item = this.store.categories.find(
      (category) => category.slug === slug,
    );
    if (!item) throw new StorefrontNotFoundError();
    return {
      ...item,
      product_count: this.store.products.filter((product) =>
        product.categories.some((category) => category.slug === slug),
      ).length,
    };
  }
  async collections() {
    return { items: this.store.collections, next_cursor: null };
  }
  async collection(slug: string) {
    const item = this.store.collections.find(
      (collection) => collection.slug === slug,
    );
    if (!item) throw new StorefrontNotFoundError();
    return {
      ...item,
      product_count: this.store.products.filter((product) =>
        product.collections.some((collection) => collection.slug === slug),
      ).length,
    };
  }
  async products(query: ProductQuery = {}) {
    let items = this.store.products.filter(
      (item) =>
        (!query.search ||
          `${item.name} ${item.short_description ?? ""}`
            .toLowerCase()
            .includes(query.search.toLowerCase())) &&
        (!query.category ||
          item.categories.some(
            (category) => category.slug === query.category,
          )) &&
        (!query.collection ||
          item.collections.some(
            (collection) => collection.slug === query.collection,
          )) &&
        (query.minimumPrice === undefined ||
          item.price.amount_minor >= query.minimumPrice) &&
        (query.maximumPrice === undefined ||
          item.price.amount_minor <= query.maximumPrice) &&
        (!query.availableOnly || item.availability !== "out_of_stock") &&
        (query.attributes ?? []).every((filter) => {
          const [code, value] = filter.split(":", 2);
          return item.attributes.some(
            (attribute) =>
              attribute.code === code &&
              attribute.values.some(
                (entry) =>
                  String(entry.choice_code ?? entry.value).toLowerCase() ===
                  value.toLowerCase(),
              ),
          );
        }),
    );
    if (query.sort === "name")
      items = items.toSorted(
        (a, b) => a.name.localeCompare(b.name) || a.slug.localeCompare(b.slug),
      );
    if (query.sort === "price_asc")
      items = items.toSorted(
        (a, b) =>
          a.price.amount_minor - b.price.amount_minor ||
          a.slug.localeCompare(b.slug),
      );
    if (query.sort === "price_desc")
      items = items.toSorted(
        (a, b) =>
          b.price.amount_minor - a.price.amount_minor ||
          a.slug.localeCompare(b.slug),
      );
    return {
      items: items.slice(0, query.limit ?? 20).map(summary),
      next_cursor: null,
    };
  }
  async product(slug: string) {
    const item = this.store.products.find((product) => product.slug === slug);
    if (!item) throw new StorefrontNotFoundError();
    return item;
  }
  async variant(productSlug: string, variantId: string) {
    const product = await this.product(productSlug);
    const item = product.variants.find((variant) => variant.id === variantId);
    if (!item) throw new StorefrontNotFoundError();
    return item;
  }
}

export function getFixtureClient(hostname: string): StorefrontClient | null {
  if (process.env.STOREFRONT_DEMO_MODE !== "true") return null;
  if (process.env.NODE_ENV === "production") {
    throw new StorefrontConfigurationError(
      "Demo storefront data is disabled in production.",
    );
  }
  const normalizedHostname = hostname.split(":", 1)[0]!;
  const store = stores[normalizedHostname];
  if (store) return new FixtureClient(store);
  if (
    normalizedHostname === "localhost" ||
    normalizedHostname.endsWith(".localhost") ||
    normalizedHostname.endsWith(".test")
  ) {
    throw new StorefrontNotFoundError();
  }
  return null;
}
