import { expect, test, type Page, type Route } from "@playwright/test";
import { Buffer } from "node:buffer";

const STORE_ID = "01990000-0000-7000-8000-000000000010";
const root = `http://127.0.0.1:3000/admin/stores/${STORE_ID}/storefront`;

test.describe.configure({ timeout: 120_000 });

const document = {
  branding: {
    display_name: "Example Store",
    tagline: "Considered goods",
    announcement_text: null,
    announcement_enabled: false,
    logo_asset_id: null,
    favicon_asset_id: null,
    social_image_asset_id: null,
    support_email: null,
    support_phone: null,
    social_links: [],
  },
  theme: {
    preset: "electronics",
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
        key: "home",
        label: "Home",
        enabled: true,
        link: {
          kind: "internal",
          destination: "home",
          target_id: null,
          query: null,
          url: null,
        },
        children: [],
      },
    ],
    footer: [],
  },
  homepage: { sections: [] },
};

async function mockAdministratorApi(page: Page, canManage = true) {
  let version = 3;
  const draft = structuredClone(document);
  await page.context().addCookies([
    {
      name: "commerce_admin_csrf",
      value: "abcdefghijklmnopqrstuvwxyz0123456789_TOKEN",
      url: "http://127.0.0.1:3000",
    },
  ]);
  const json = (route: Route, body: object, status = 200) =>
    route.fulfill({
      status,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  await page.route(/\/api\/admin\//u, async (route) => {
    const request = route.request();
    const pathname = new URL(request.url()).pathname;
    if (pathname === "/api/admin/stores") {
      await json(route, {
        items: [
          {
            id: STORE_ID,
            name: "Example Store",
            slug: "example-store",
            authorization_scope: "store",
            role: canManage ? "store_admin" : "viewer",
          },
        ],
        next_cursor: null,
      });
      return;
    }
    if (pathname.endsWith("/content")) {
      await route.fulfill({
        status: 200,
        contentType: "image/png",
        body: Buffer.from(
          "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M/wHwAF/gL+WnU3YQAAAABJRU5ErkJggg==",
          "base64",
        ),
      });
      return;
    }
    if (pathname.endsWith("/editor-context")) {
      await json(route, {
        store_name: "Example Store",
        authorization_scope: "store",
        role: canManage ? "store_admin" : "viewer",
        can_manage: canManage,
      });
      return;
    }
    if (pathname.endsWith("/resources")) {
      const resourceType = new URL(request.url()).searchParams.get(
        "resource_type",
      );
      await json(route, {
        resource_type: resourceType,
        items: [],
        selected: [],
        next_cursor: null,
      });
      return;
    }
    for (const section of [
      "branding",
      "theme",
      "navigation",
      "homepage",
    ] as const) {
      if (pathname.endsWith(`/${section}/draft`)) {
        if (request.method() === "PUT") {
          version += 1;
          draft[section] = request.postDataJSON()[section];
        }
        await json(route, { version, [section]: draft[section] });
        return;
      }
    }
    if (pathname.endsWith("/published")) {
      await json(route, {
        version,
        published_at: "2026-09-30T12:00:00Z",
        document: draft,
      });
      return;
    }
    if (pathname.endsWith("/publish")) {
      version += 1;
      await json(route, {
        version,
        published_at: "2026-09-30T13:00:00Z",
        document: draft,
      });
      return;
    }
    await json(route, { detail: "Not found" }, 404);
  });
}

test("store administrator edits, saves, previews responsively, and confirms publish", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("requestfailed", (request) =>
    errors.push(
      `request failed: ${request.url()} ${request.failure()?.errorText}`,
    ),
  );
  await mockAdministratorApi(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(`${root}/branding`);
  await expect(
    page.getByRole("heading", { level: 1, name: "Branding" }),
  ).toBeVisible({ timeout: 60_000 });
  await page.getByLabel(/^Store display name/).fill("New display name");
  await expect(page.getByText("1 unsaved area")).toBeVisible();
  page.once("dialog", async (dialog) => dialog.dismiss());
  await page.getByRole("link", { name: /Theme/ }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Branding" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText(/saved as draft version 4/)).toBeVisible();

  await page.goto(`${root}/preview`);
  await expect(
    page.getByRole("heading", { name: "Storefront preview" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "mobile" }).click();
  await expect(page.locator(".admin-preview-frame")).toHaveClass(
    /preview-mobile/,
  );
  await page.getByRole("button", { name: "tablet" }).click();
  await expect(page.locator(".admin-preview-frame")).toHaveClass(
    /preview-tablet/,
  );

  await page.getByRole("button", { name: "Publish storefront" }).click();
  await expect(page.getByRole("dialog")).toContainText("Publish draft version");
  await expect(page.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await expect(
    page.getByRole("button", { name: "Publish storefront" }),
  ).toBeFocused();
  await page.getByRole("button", { name: "Publish storefront" }).click();
  await page.getByRole("button", { name: "Confirm publish" }).click();
  await expect(page.getByText(/published successfully/i)).toBeVisible();
  expect(errors).toEqual([]);
});

test("viewer is read-only and store selection fails closed", async ({
  page,
}) => {
  await mockAdministratorApi(page, false);
  await page.goto(`${root}/homepage`);
  await expect(page.getByText(/Read-only presentation access/)).toBeVisible({
    timeout: 60_000,
  });
  await expect(
    page.getByRole("group", { name: "Homepage sections" }),
  ).toHaveAttribute("disabled", "");
  await expect(
    page.getByRole("button", { name: "Publish storefront" }),
  ).toHaveCount(0);

  await page.goto("http://127.0.0.1:3000/admin");
  await expect(
    page.getByRole("button", { name: /Example Store/ }),
  ).toBeVisible();
  await expect(page.getByText("foreign-store")).toHaveCount(0);
});
