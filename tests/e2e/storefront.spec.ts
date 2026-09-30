import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

const stores = [
  {
    host: "electronics.localhost",
    theme: "electronics",
    name: "Volt & Form",
    product: "axis-headphones",
    productName: "Axis Studio Headphones",
  },
  {
    host: "beauty.localhost",
    theme: "beauty",
    name: "Élan Atelier",
    product: "silk-balance-set",
    productName: "Silk Balance Set",
  },
  {
    host: "furniture.localhost",
    theme: "furniture",
    name: "Still House",
    product: "harbor-lounge-chair",
    productName: "Harbor Lounge Chair",
  },
] as const;

function url(host: string, pathname = "/") {
  return `http://${host}:3000${pathname}`;
}

function screenshotPath(
  theme: string,
  page: "home" | "product",
  device: string,
) {
  return path.resolve(
    process.cwd(),
    "frontend",
    "test-results",
    "phase4a-screenshots",
    `${theme}-${page}-${device}.png`,
  );
}

function captureStorefrontServiceErrors(page: Page): string[] {
  const serviceErrors: string[] = [];
  page.on("console", (message) => {
    if (message.text().includes("StorefrontServiceError")) {
      serviceErrors.push(message.text());
    }
  });
  page.on("pageerror", (error) => {
    if (error.message.includes("StorefrontServiceError")) {
      serviceErrors.push(error.message);
    }
  });
  return serviceErrors;
}

for (const store of stores) {
  test(`${store.theme} home is isolated and responsive`, async ({
    page,
  }, testInfo) => {
    const serviceErrors = captureStorefrontServiceErrors(page);
    await page.goto(url(store.host));
    await expect(page.locator(".storefront")).toHaveAttribute(
      "data-theme",
      store.theme,
    );
    await expect(
      page.getByRole("link", { name: `${store.name}, home` }),
    ).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator("body")).not.toContainText(
      /store_id|user_id|storage_key|database_url|audit_log/i,
    );
    const overflow = await page.evaluate(
      () =>
        document.documentElement.scrollWidth >
        document.documentElement.clientWidth,
    );
    expect(overflow).toBe(false);
    if (
      testInfo.project.name === "desktop" ||
      testInfo.project.name === "mobile"
    ) {
      await page.screenshot({
        path: screenshotPath(store.theme, "home", testInfo.project.name),
        fullPage: true,
      });
    }
    expect(serviceErrors).toEqual([]);
  });

  test(`${store.theme} product supports keyboard-safe presentation controls`, async ({
    page,
  }, testInfo) => {
    const serviceErrors = captureStorefrontServiceErrors(page);
    await page.goto(url(store.host, `/products/${store.product}`));
    await expect(
      page.getByRole("heading", { level: 1, name: store.productName }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Cart coming soon" }),
    ).toBeDisabled();
    await page.getByRole("button", { name: "Increase quantity" }).click();
    await expect(page.getByText("2", { exact: true })).toBeVisible();
    const overflow = await page.evaluate(
      () =>
        document.documentElement.scrollWidth >
        document.documentElement.clientWidth,
    );
    expect(overflow).toBe(false);
    if (
      testInfo.project.name === "desktop" ||
      testInfo.project.name === "mobile"
    ) {
      await page.screenshot({
        path: screenshotPath(store.theme, "product", testInfo.project.name),
        fullPage: true,
      });
    }
    expect(serviceErrors).toEqual([]);
  });
}

test("mobile navigation manages focus and closes with Escape", async ({
  page,
}, testInfo) => {
  test.skip(
    testInfo.project.name === "desktop",
    "Responsive navigation is covered at tablet and mobile widths.",
  );
  await page.goto(url("electronics.localhost"));
  const menu = page.getByRole("button", { name: "Menu" });
  await menu.click();
  await expect(
    page.getByRole("dialog", { name: "Mobile navigation" }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("dialog", { name: "Mobile navigation" })
      .getByRole("button", { name: "Close menu" }),
  ).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menu).toBeFocused();
  await menu.click();
  const dialog = page.getByRole("dialog", { name: "Mobile navigation" });
  const child = dialog.getByRole("link", { name: "Featured category" });
  await child.focus();
  await expect(child).toBeFocused();
  await child.click();
  await expect(page).toHaveURL(/\/categories\/personal-audio$/);
  await expect(dialog).toBeHidden();
});

test("published header and footer navigation preserve parent-child hierarchy", async ({
  page,
}, testInfo) => {
  await page.goto(url("electronics.localhost"));
  const primary =
    testInfo.project.name === "desktop"
      ? page.getByRole("navigation", { name: "Primary navigation" })
      : page.getByRole("dialog", { name: "Mobile navigation" });
  if (testInfo.project.name !== "desktop") {
    await page.getByRole("button", { name: "Menu" }).click();
    await expect(primary).toBeVisible();
  }
  const shopItem = primary.getByRole("link", { name: "Shop" }).locator("..");
  await expect(
    shopItem.getByRole("link", { name: "Featured category" }),
  ).toHaveAttribute("href", "/categories/personal-audio");
  const footer = page.getByRole("navigation", { name: "Footer navigation" });
  const exploreItem = footer
    .getByRole("link", { name: "Explore" })
    .locator("..");
  await expect(
    exploreItem.getByRole("link", { name: "Search" }),
  ).toHaveAttribute("href", "/search");
});

test("URL filters remain shareable after refresh", async ({ page }) => {
  await page.goto(
    url(
      "furniture.localhost",
      "/products?q=chair&category=seating&available=true&sort=price_asc",
    ),
  );
  await expect(
    page.getByRole("searchbox", { name: "Search products" }),
  ).toHaveValue("chair");
  await expect(
    page.getByRole("checkbox", { name: "Available only" }),
  ).toBeChecked();
  await page.reload();
  await expect(page).toHaveURL(/q=chair/);
  await expect(
    page.getByRole("heading", { name: "Harbor Lounge Chair" }),
  ).toBeVisible();
});

test("reduced motion preference disables meaningful animation", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(url("beauty.localhost"));
  const duration = await page
    .locator(".hero-object")
    .evaluate((element) =>
      Number.parseFloat(getComputedStyle(element).transitionDuration),
    );
  expect(duration).toBeLessThanOrEqual(0.001);
});

test("unknown local domains fail closed without fixture data", async ({
  page,
}) => {
  const response = await page.goto(url("unknown.localhost"));
  expect(response?.status()).toBe(404);
  await expect(
    page.getByRole("heading", { name: "This store is unavailable" }),
  ).toBeVisible();
});
