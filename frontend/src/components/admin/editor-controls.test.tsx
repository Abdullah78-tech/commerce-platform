import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AdminStorefrontClient } from "@/admin/types";
import { ResourcePicker } from "@/components/admin/editor-controls";

const MEDIA_ID = "01990000-0000-7000-8000-000000000001";
const OTHER_ID = "01990000-0000-7000-8000-000000000002";

function client(): AdminStorefrontClient {
  return {
    load: vi.fn(),
    saveBranding: vi.fn(),
    saveTheme: vi.fn(),
    saveNavigation: vi.fn(),
    saveHomepage: vi.fn(),
    publish: vi.fn(),
    preview: vi.fn(),
    logout: vi.fn(),
    mediaUrl: (id) => `/api/admin/stores/store/media/${id}/content`,
    listResources: vi.fn().mockResolvedValue({
      resource_type: "media",
      items: [
        {
          id: OTHER_ID,
          mime_type: "image/png",
          width: 640,
          height: 480,
          created_at: "2026-10-01T00:00:00Z",
        },
      ],
      selected: [
        {
          id: MEDIA_ID,
          mime_type: "image/webp",
          width: 1200,
          height: 800,
          created_at: "2026-10-01T00:00:00Z",
        },
      ],
      next_cursor: null,
    }),
  };
}

describe("bounded resource picker", () => {
  it("keeps an out-of-page media selection visible and keyboard-operable", async () => {
    const api = client();
    const onChange = vi.fn();
    render(
      <ResourcePicker
        label="Hero media"
        resourceType="media"
        selected={[MEDIA_ID]}
        client={api}
        multiple={false}
        onChange={onChange}
      />,
    );
    const selected = await screen.findByRole(
      "button",
      { name: /Deselect WEBP media, 1200 by 800 pixels/ },
      { timeout: 10_000 },
    );
    expect(selected).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("1200×800 · WEBP")).toBeVisible();
    selected.focus();
    fireEvent.keyDown(selected, { key: "Enter" });
    fireEvent.click(selected);
    expect(onChange).toHaveBeenCalledWith([]);
    fireEvent.change(screen.getByLabelText("Search media"), {
      target: { value: "0199" },
    });
    await waitFor(
      () =>
        expect(api.listResources).toHaveBeenLastCalledWith("media", {
          search: "0199",
          selected: [MEDIA_ID],
        }),
      { timeout: 10_000 },
    );
  });
});
