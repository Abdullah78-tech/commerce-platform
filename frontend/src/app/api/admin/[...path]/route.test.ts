import { afterEach, describe, expect, it, vi } from "vitest";

import { GET, HEAD, POST, PUT } from "./route";

const STORE_ID = "01990000-0000-7000-8000-000000000010";
const MEDIA_ID = "01990000-0000-7000-8000-000000000001";
const CSRF = "abcdefghijklmnopqrstuvwxyz0123456789_TOKEN";

function context(path: string[]) {
  return { params: Promise.resolve({ path }) };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("same-origin administrator API boundary", () => {
  it("allows only the explicit store-scoped storefront surface", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const response = await GET(
      new Request("http://localhost/api/admin/stores/other/audits"),
      context(["stores", STORE_ID, "audits"]),
    );
    expect(response.status).toBe(404);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards the secure session and CSRF value without trusting actor fields", async () => {
    vi.stubEnv("API_BASE_URL", "https://api.internal.example");
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        Response.json({ version: 4, branding: {} }, { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);
    const path = ["stores", STORE_ID, "storefront", "branding", "draft"];
    const response = await PUT(
      new Request(`http://localhost/api/admin/${path.join("/")}`, {
        method: "PUT",
        headers: {
          cookie: `commerce_admin_session=opaque; commerce_admin_csrf=${CSRF}; analytics=secret`,
          "content-type": "application/json",
          origin: "http://localhost",
          "sec-fetch-site": "same-origin",
          "x-csrf-token": CSRF,
        },
        body: JSON.stringify({ expected_version: 3, branding: {} }),
      }),
      context(path),
    );
    expect(response.status).toBe(200);
    expect(fetchMock.mock.calls[0]![0]).toBe(
      `https://api.internal.example/api/v1/admin/${path.join("/")}`,
    );
    expect(fetchMock.mock.calls[0]![1]).toEqual(
      expect.objectContaining({ method: "PUT" }),
    );
    const forwarded = fetchMock.mock.calls[0]![1]!.headers as Headers;
    expect(forwarded.get("cookie")).toContain("commerce_admin_session=opaque");
    expect(forwarded.get("x-csrf-token")).toBe(CSRF);
    expect(forwarded.get("cookie")).not.toContain("analytics");
    expect(
      new TextDecoder().decode(
        fetchMock.mock.calls[0]![1]!.body as ArrayBuffer,
      ),
    ).toBe(JSON.stringify({ expected_version: 3, branding: {} }));
  });

  it("fails closed when a state-changing request lacks CSRF", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const path = ["stores", STORE_ID, "storefront", "publish"];
    const response = await POST(
      new Request(`http://localhost/api/admin/${path.join("/")}`, {
        method: "POST",
        headers: {
          origin: "http://localhost",
          "content-type": "application/json",
        },
        body: "{}",
      }),
      context(path),
    );
    expect(response.status).toBe(403);
    expect(await response.json()).toEqual({ detail: "Request denied" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each(["image/jpeg", "image/png; charset=binary", "image/webp"])(
    "proxies safe administrator media type %s",
    async (mime) => {
      vi.stubEnv("API_BASE_URL", "https://api.internal.example");
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue(
          new Response(new Uint8Array([1, 2, 3]), {
            headers: { "content-type": mime },
          }),
        ),
      );
      const path = ["stores", STORE_ID, "media", MEDIA_ID, "content"];
      const response = await GET(
        new Request(`http://localhost/api/admin/${path.join("/")}`),
        context(path),
      );
      expect(response.status).toBe(200);
      expect(response.headers.get("content-type")).toBe(mime.split(";")[0]);
      expect((await response.arrayBuffer()).byteLength).toBe(3);
    },
  );

  it("rejects foreign origins, cross-site metadata, duplicate CSRF cookies, and mismatched actual headers", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const path = ["stores", STORE_ID, "storefront", "publish"];
    const base = {
      method: "POST",
      body: "{}",
      headers: {
        "content-type": "application/json",
        cookie: `commerce_admin_csrf=${CSRF}; commerce_admin_session=session`,
        "x-csrf-token": CSRF,
      },
    };
    for (const headers of [
      { ...base.headers },
      { ...base.headers, origin: "not a valid origin" },
      { ...base.headers, origin: "https://evil.example" },
      {
        ...base.headers,
        origin: "http://localhost",
        "sec-fetch-site": "cross-site",
      },
      {
        ...base.headers,
        origin: "http://localhost",
        cookie: `commerce_admin_csrf=${CSRF}; commerce_admin_csrf=${CSRF}`,
      },
      {
        ...base.headers,
        origin: "http://localhost",
        cookie: "commerce_admin_session=session",
      },
      { ...base.headers, origin: "http://localhost", "x-csrf-token": "" },
      {
        ...base.headers,
        origin: "http://localhost",
        "x-csrf-token": `${CSRF}x`,
      },
    ]) {
      const response = await POST(
        new Request(`http://localhost/api/admin/${path.join("/")}`, {
          ...base,
          headers,
        }),
        context(path),
      );
      expect(response.status).toBe(403);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("protects login by Origin and logout by the full authenticated CSRF boundary", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(Response.json({ status: "logged_out" }));
    vi.stubGlobal("fetch", fetchMock);
    const login = await POST(
      new Request("http://localhost/api/admin/auth/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: "{}",
      }),
      context(["auth", "login"]),
    );
    expect(login.status).toBe(403);
    const logoutPath = ["auth", "logout"];
    const rejected = await POST(
      new Request("http://localhost/api/admin/auth/logout", {
        method: "POST",
        headers: {
          origin: "http://localhost",
          "content-type": "application/json",
        },
        body: "{}",
      }),
      context(logoutPath),
    );
    expect(rejected.status).toBe(403);
    const accepted = await POST(
      new Request("http://localhost/api/admin/auth/logout", {
        method: "POST",
        headers: {
          origin: "http://localhost",
          "content-type": "application/json",
          cookie: `commerce_admin_session=session; commerce_admin_csrf=${CSRF}`,
          "x-csrf-token": CSRF,
        },
        body: "{}",
      }),
      context(logoutPath),
    );
    expect(accepted.status).toBe(200);
    expect(await accepted.json()).toEqual({ status: "logged_out" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("enforces declared and streamed request limits before proxying", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const path = ["auth", "login"];
    const headers = {
      origin: "http://localhost",
      "content-type": "application/json",
    };
    const oversized = await POST(
      new Request(`http://localhost/api/admin/auth/login`, {
        method: "POST",
        headers: { ...headers, "content-length": "1000001" },
        body: "{}",
      }),
      context(path),
    );
    expect(oversized.status).toBe(413);
    const malformed = await POST(
      new Request(`http://localhost/api/admin/auth/login`, {
        method: "POST",
        headers: { ...headers, "content-length": "-1" },
        body: "{}",
      }),
      context(path),
    );
    expect(malformed.status).toBe(400);
    const streamed = await POST(
      new Request(`http://localhost/api/admin/auth/login`, {
        method: "POST",
        headers,
        body: "x".repeat(1_000_001),
      }),
      context(path),
    );
    expect(streamed.status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects unknown, duplicate, and malformed administration query fields", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const path = ["stores", STORE_ID, "storefront", "resources"];
    for (const query of [
      "?resource_type=product&unknown=x",
      "?resource_type=product&limit=10&limit=20",
      "?resource_type=other",
      "?resource_type=product&limit=51",
      "?resource_type=product&search=bad%00query",
    ]) {
      const response = await GET(
        new Request(`http://localhost/api/admin/${path.join("/")}${query}`),
        context(path),
      );
      expect(response.status).toBe(400);
    }
    const preview = ["stores", STORE_ID, "storefront", "preview"];
    expect(
      (
        await GET(
          new Request(`http://localhost/api/admin/${preview.join("/")}`),
          context(preview),
        )
      ).status,
    ).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("sanitizes login success and accepts only approved authentication cookies", async () => {
    vi.stubEnv("API_BASE_URL", "https://api.internal.example");
    const upstream = new Response(
      JSON.stringify({ expires_at: "secret", user_id: "secret" }),
      { headers: { "content-type": "application/json" } },
    );
    Object.defineProperty(upstream.headers, "getSetCookie", {
      value: () => [
        "commerce_admin_session=opaque; HttpOnly; Secure",
        "commerce_admin_csrf=token; Secure",
      ],
    });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(upstream));
    const response = await POST(
      new Request("http://localhost/api/admin/auth/login", {
        method: "POST",
        headers: {
          origin: "http://localhost",
          "content-type": "application/json",
        },
        body: "{}",
      }),
      context(["auth", "login"]),
    );
    expect(await response.json()).toEqual({ status: "authenticated" });
    expect(response.headers.get("set-cookie")).not.toContain("expires_at");
  });

  it("rejects arbitrary upstream cookies and redirects without exposing their targets", async () => {
    vi.stubEnv("API_BASE_URL", "https://api.internal.example");
    const path = ["stores", STORE_ID, "storefront", "editor-context"];
    const cookieResponse = Response.json({ store_name: "safe" });
    Object.defineProperty(cookieResponse.headers, "getSetCookie", {
      value: () => ["unexpected_token=secret; Secure"],
    });
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(cookieResponse)
      .mockResolvedValueOnce(
        new Response("secret", {
          status: 302,
          headers: { location: "https://internal.example/private" },
        }),
      );
    vi.stubGlobal("fetch", fetchMock);
    const first = await GET(
      new Request(`http://localhost/api/admin/${path.join("/")}`),
      context(path),
    );
    expect(first.status).toBe(502);
    expect(first.headers.get("set-cookie")).toBeNull();
    const second = await GET(
      new Request(`http://localhost/api/admin/${path.join("/")}`),
      context(path),
    );
    expect(second.status).toBe(502);
    expect(second.headers.get("location")).toBeNull();
    expect(await second.text()).not.toContain("internal");
  });

  it.each(["text/html", "text/plain", "application/octet-stream"])(
    "rejects non-JSON administrative responses (%s) without leakage",
    async (mime) => {
      vi.stubEnv("API_BASE_URL", "https://api.internal.example");
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue(
          new Response("C:\\secret\\path", {
            headers: { "content-type": mime },
          }),
        ),
      );
      const path = ["stores", STORE_ID, "storefront", "editor-context"];
      const response = await GET(
        new Request(`http://localhost/api/admin/${path.join("/")}`),
        context(path),
      );
      expect(response.status).toBe(502);
      expect(await response.text()).not.toContain("secret");
    },
  );

  it("rejects missing JSON content types and strips non-successful media bodies", async () => {
    vi.stubEnv("API_BASE_URL", "https://api.internal.example");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response("internal diagnostics"))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "C:\\private\\asset" }), {
          status: 404,
          headers: { "content-type": "application/json" },
        }),
      );
    vi.stubGlobal("fetch", fetchMock);
    const jsonPath = ["stores", STORE_ID, "storefront", "editor-context"];
    const json = await GET(
      new Request(`http://localhost/api/admin/${jsonPath.join("/")}`),
      context(jsonPath),
    );
    expect(json.status).toBe(502);
    expect(await json.text()).not.toContain("diagnostics");
    const mediaPath = ["stores", STORE_ID, "media", MEDIA_ID, "content"];
    const media = await GET(
      new Request(`http://localhost/api/admin/${mediaPath.join("/")}`),
      context(mediaPath),
    );
    expect(media.status).toBe(404);
    expect(await media.text()).toBe("");
  });

  it("uses upstream HEAD and returns a bodyless media response", async () => {
    vi.stubEnv("API_BASE_URL", "https://api.internal.example");
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        new Response(null, { headers: { "content-type": "image/webp" } }),
      );
    vi.stubGlobal("fetch", fetchMock);
    const path = ["stores", STORE_ID, "media", MEDIA_ID, "content"];
    const response = await HEAD(
      new Request(`http://localhost/api/admin/${path.join("/")}`, {
        method: "HEAD",
      }),
      context(path),
    );
    expect((fetchMock.mock.calls[0]![1] as RequestInit).method).toBe("HEAD");
    expect(await response.text()).toBe("");
  });

  it.each(["image/svg+xml", "text/html", "application/json"])(
    "rejects unsafe administrator media type %s without leaking its body",
    async (mime) => {
      vi.stubEnv("API_BASE_URL", "https://api.internal.example");
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue(
          new Response("secret upstream path C:\\media\\asset", {
            headers: { "content-type": mime },
          }),
        ),
      );
      const path = ["stores", STORE_ID, "media", MEDIA_ID, "content"];
      const response = await GET(
        new Request(`http://localhost/api/admin/${path.join("/")}`),
        context(path),
      );
      expect(response.status).toBe(502);
      expect(await response.text()).toBe("");
      expect(response.headers.get("cache-control")).toBe("private, no-store");
      expect(response.headers.get("x-content-type-options")).toBe("nosniff");
    },
  );
});
