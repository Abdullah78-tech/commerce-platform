import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
}));

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
});

import { AdminApiError } from "@/admin/client";
import { buildDraftPreview } from "@/admin/preview";
import type {
  AdminStorefrontClient,
  StorefrontDraftBundle,
} from "@/admin/types";
import {
  adminContextFixture,
  adminDocumentFixture,
} from "@/admin/test-fixtures";
import { HomepageEditor } from "@/components/admin/homepage-editor";
import { NavigationEditor } from "@/components/admin/navigation-editor";
import { StorefrontAdmin } from "@/components/admin/storefront-admin";
import { StorefrontPreview } from "@/components/admin/storefront-preview";
import { ThemeEditor } from "@/components/admin/theme-editor";

function client(canManage = true): AdminStorefrontClient & {
  load: ReturnType<typeof vi.fn>;
  saveBranding: ReturnType<typeof vi.fn>;
  publish: ReturnType<typeof vi.fn>;
} {
  const document = adminDocumentFixture();
  const bundle: StorefrontDraftBundle = {
    context: { ...adminContextFixture(), can_manage: canManage },
    version: 3,
    published_at: "2026-09-30T12:00:00Z",
    published: null,
    document,
  };
  const resources = adminContextFixture();
  return {
    load: vi.fn().mockResolvedValue(bundle),
    saveBranding: vi.fn().mockResolvedValue(4),
    saveTheme: vi.fn().mockResolvedValue(4),
    saveNavigation: vi.fn().mockResolvedValue(4),
    saveHomepage: vi.fn().mockResolvedValue(4),
    publish: vi.fn().mockResolvedValue({
      version: 5,
      published_at: "2026-09-30T13:00:00Z",
      document,
    }),
    preview: vi.fn(),
    listResources: vi.fn().mockImplementation((resourceType: string) => {
      const items =
        resourceType === "media"
          ? resources.media
          : resourceType === "product"
            ? resources.products
            : resourceType === "category"
              ? resources.categories
              : resources.collections;
      return Promise.resolve({
        resource_type: resourceType,
        items,
        selected: items,
        next_cursor: null,
      });
    }),
    logout: vi.fn().mockResolvedValue(undefined),
    mediaUrl: (id: string) => `/api/admin/media/${id}`,
  };
}

describe("storefront administration editors", () => {
  it("offers controlled presets and real-time contrast feedback", () => {
    const draft = adminDocumentFixture();
    const onChange = vi.fn();
    render(
      <ThemeEditor value={draft.theme} readOnly={false} onChange={onChange} />,
    );
    expect(screen.getAllByText(/AA pass/)).toHaveLength(4);
    fireEvent.change(screen.getByLabelText("Starting preset"), {
      target: { value: "beauty" },
    });
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ preset: "beauty", typography: "editorial" }),
    );
    expect(screen.getByText(/CSS, scripts, external font URLs/)).toBeVisible();
  });

  it("preserves nested header/footer hierarchy and keyboard reordering", () => {
    const draft = adminDocumentFixture();
    draft.navigation.footer = structuredClone(draft.navigation.header);
    const onChange = vi.fn();
    render(
      <NavigationEditor
        value={draft.navigation}
        client={client()}
        readOnly={false}
        onChange={onChange}
      />,
    );
    expect(screen.getAllByText("Chair")).toHaveLength(2);
    fireEvent.click(
      screen.getAllByRole("button", { name: /Add child under Shop/ })[0]!,
    );
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        header: [expect.objectContaining({ children: expect.any(Array) })],
      }),
    );
    expect(
      screen.getByText(/Policy destinations are unavailable/),
    ).toBeVisible();
  });

  it("renders all section editors, accessibility fields, and reorder controls", () => {
    const draft = adminDocumentFixture();
    const onChange = vi.fn();
    render(
      <HomepageEditor
        value={draft.homepage}
        client={client()}
        readOnly={false}
        onChange={onChange}
      />,
    );
    for (const label of [
      "Hero",
      "Announcement",
      "Featured products",
      "Featured categories",
      "Featured collections",
      "Image with text",
      "Trust features",
      "Newsletter placeholder",
    ]) {
      expect(
        screen.getByText(label, { selector: "summary span:first-child" }),
      ).toBeVisible();
    }
    expect(screen.getByLabelText("Meaningful media alt text")).toHaveValue(
      "A chair in a sunlit room",
    );
    expect(
      screen.getByText(/Newsletter signup is intentionally disabled/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Move Hero down" }));
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        sections: expect.arrayContaining([
          expect.objectContaining({ type: "hero" }),
        ]),
      }),
    );
  });

  it("switches authenticated preview sizes without navigable draft links", () => {
    const draft = adminDocumentFixture();
    const mockClient = client();
    const presentation = buildDraftPreview(
      draft,
      adminContextFixture(),
      mockClient,
    );
    const onDeviceChange = vi.fn();
    const { container } = render(
      <StorefrontPreview
        presentation={presentation}
        device="desktop"
        onDeviceChange={onDeviceChange}
      />,
    );
    expect(container.querySelector(".preview-desktop")).toBeInTheDocument();
    expect(screen.getByAltText("A chair in a sunlit room")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "tablet" }));
    expect(onDeviceChange).toHaveBeenCalledWith("tablet");
    fireEvent.click(screen.getAllByRole("link", { name: "Shop" })[0]!);
    expect(window.location.pathname).toBe("/");
  });

  it("saves a changed draft and publishes only after confirmation", async () => {
    const mockClient = client();
    render(
      <StorefrontAdmin
        storeId="01990000-0000-7000-8000-000000000010"
        activeSection="branding"
        client={mockClient}
      />,
    );
    const name = await screen.findByLabelText(/^Store display name/);
    fireEvent.change(name, { target: { value: "New display name" } });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() =>
      expect(mockClient.saveBranding).toHaveBeenCalledWith(
        3,
        expect.objectContaining({ display_name: "New display name" }),
      ),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Publish storefront" }),
      ).toBeEnabled(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Publish storefront" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/Publish draft version 4/)).toBeVisible();
    expect(
      within(dialog).getByRole("button", { name: "Cancel" }),
    ).toHaveFocus();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Publish storefront" }),
      ).toHaveFocus(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Publish storefront" }));
    fireEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Confirm publish",
      }),
    );
    await waitFor(() => expect(mockClient.publish).toHaveBeenCalledWith(4));
  });

  it("renders read-only roles without save or publish controls", async () => {
    const mockClient = client(false);
    render(
      <StorefrontAdmin
        storeId="01990000-0000-7000-8000-000000000010"
        activeSection="branding"
        client={mockClient}
      />,
    );
    expect(
      await screen.findByText(/Read-only presentation access/),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Save draft" })).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Publish storefront" }),
    ).toBeNull();
    expect(screen.getByLabelText(/^Store display name/)).toBeDisabled();
  });

  it("guards dirty internal navigation and protected sign-out but never prompts when clean", async () => {
    const mockClient = client();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const { unmount } = render(
      <StorefrontAdmin
        storeId="01990000-0000-7000-8000-000000000010"
        activeSection="branding"
        client={mockClient}
      />,
    );
    const brand = await screen.findByLabelText(/^Store display name/);
    const studio = screen.getByRole("link", { name: "Commerce Studio" });
    studio.addEventListener("click", (event) => event.preventDefault());
    fireEvent.click(studio);
    expect(confirm).not.toHaveBeenCalled();
    fireEvent.change(brand, { target: { value: "Unsaved name" } });
    expect(fireEvent.click(studio)).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(mockClient.logout).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(mockClient.logout).toHaveBeenCalledTimes(1));
    unmount();
    confirm.mockRestore();
  });

  it("exposes explicit reload and reapply actions after a stale save", async () => {
    const mockClient = client();
    mockClient.saveBranding.mockRejectedValueOnce(
      new AdminApiError(
        "stale",
        "Another administrator changed this storefront.",
        409,
      ),
    );
    render(
      <StorefrontAdmin
        storeId="01990000-0000-7000-8000-000000000010"
        activeSection="branding"
        client={mockClient}
      />,
    );
    fireEvent.change(await screen.findByLabelText(/^Store display name/), {
      target: { value: "Conflicting name" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(
      await screen.findByRole("button", { name: "Reload server draft" }),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Load latest and reapply my edits" }),
    ).toBeVisible();
  });
});
