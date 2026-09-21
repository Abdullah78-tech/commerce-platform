import { describe, expect, it, vi } from "vitest";

import { getApiHealth } from "@/services/health";

describe("getApiHealth", () => {
  it("returns the API health response", async () => {
    const request = vi.fn(async () =>
      Promise.resolve(
        new Response(JSON.stringify({ service: "api", status: "ok" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(getApiHealth(request as typeof fetch)).resolves.toEqual({
      service: "api",
      status: "ok",
    });
    expect(request).toHaveBeenCalledWith(
      "http://localhost:8000/api/v1/health",
      expect.objectContaining({ cache: "no-store" }),
    );
  });
});
