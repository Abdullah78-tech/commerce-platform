import { describe, expect, it, vi } from "vitest";

import {
  enforceHostnameVary,
  handleStorefrontRequest,
  resolveStorefrontServerConfiguration,
} from "./storefront-server.mjs";

function createResponse({ headersSent = false } = {}) {
  const headers = new Map();
  const response = {
    destroy: vi.fn(),
    end: vi.fn(),
    getHeader: vi.fn((name) => headers.get(String(name).toLowerCase())),
    getHeaderNames: vi.fn(() => [...headers.keys()]),
    headersSent,
    removeHeader: vi.fn(function (name) {
      headers.delete(String(name).toLowerCase());
    }),
    setHeader: vi.fn(function (name, value) {
      headers.set(String(name).toLowerCase(), value);
      return this;
    }),
    appendHeader: vi.fn(function (name, value) {
      const key = String(name).toLowerCase();
      const existing = headers.get(key);
      headers.set(
        key,
        existing === undefined ? value : [existing, value].flat(),
      );
      return this;
    }),
    statusCode: 200,
    statusMessage: "OK",
    writeHead: vi.fn(function () {
      return this;
    }),
  };
  return { headers, response };
}

describe("hostname Vary enforcement", () => {
  it("preserves Host through case-insensitive setHeader calls", () => {
    const { response } = createResponse();
    const originalSetHeader = response.setHeader;
    enforceHostnameVary(response);

    response.setHeader("vArY", "RSC, Next-Router-State-Tree");

    expect(response.getHeader("Vary")).toBe(
      "Host, RSC, Next-Router-State-Tree",
    );
    expect(originalSetHeader).toHaveBeenLastCalledWith(
      "vArY",
      "Host, RSC, Next-Router-State-Tree",
    );
  });

  it("preserves Host through appendHeader and removeHeader calls", () => {
    const { response } = createResponse();
    enforceHostnameVary(response);

    response.appendHeader("VARY", "RSC");
    response.appendHeader("vary", "Accept-Encoding");
    response.removeHeader("VaRy");

    expect(response.getHeader("Vary")).toBe("Host, RSC, Accept-Encoding");
  });

  it("collapses duplicate case-varied Host tokens", () => {
    const { response } = createResponse();
    enforceHostnameVary(response);

    response.setHeader("Vary", "host, HOST, Accept-Encoding, accept-encoding");

    expect(response.getHeader("Vary")).toBe("Host, Accept-Encoding");
  });

  it("keeps a wildcard Vary value alone", () => {
    const { response } = createResponse();
    enforceHostnameVary(response);

    response.setHeader("Vary", "RSC, *");
    response.appendHeader("Vary", "Accept-Encoding");
    response.removeHeader("Vary");

    expect(response.getHeader("Vary")).toBe("*");
  });

  it("does not alter unrelated or multi-value headers", () => {
    const { response } = createResponse();
    const originalAppendHeader = response.appendHeader;
    const originalRemoveHeader = response.removeHeader;
    const originalSetHeader = response.setHeader;
    const cookies = ["session=one", "preference=two"];
    enforceHostnameVary(response);

    response.setHeader("Set-Cookie", cookies);
    response.appendHeader("Set-Cookie", "recent=three");
    response.removeHeader("X-Unrelated");

    expect(originalSetHeader).toHaveBeenLastCalledWith("Set-Cookie", cookies);
    expect(originalAppendHeader).toHaveBeenCalledWith(
      "Set-Cookie",
      "recent=three",
    );
    expect(originalRemoveHeader).toHaveBeenCalledWith("X-Unrelated");
  });

  it("preserves Host through writeHead(statusCode)", () => {
    const { response } = createResponse();
    const originalWriteHead = response.writeHead;
    enforceHostnameVary(response);
    response.setHeader("Vary", "RSC");

    response.writeHead(200);

    expect(originalWriteHead).toHaveBeenCalledWith(200);
    expect(response.getHeader("Vary")).toBe("Host, RSC");
  });

  it("preserves existing tokens through writeHead(statusCode, headers)", () => {
    const { response } = createResponse();
    const originalWriteHead = response.writeHead;
    const cookies = ["session=one", "preference=two"];
    enforceHostnameVary(response);
    response.setHeader("Vary", "RSC");

    response.writeHead(200, {
      "Set-Cookie": cookies,
      vary: "Accept-Encoding, host, HOST",
      "X-Unrelated": "unchanged",
    });

    expect(originalWriteHead).toHaveBeenCalledWith(200, {
      "Set-Cookie": cookies,
      Vary: "Host, RSC, Accept-Encoding",
      "X-Unrelated": "unchanged",
    });
  });

  it("preserves Host through writeHead(statusCode, statusMessage, headers)", () => {
    const { response } = createResponse();
    const originalWriteHead = response.writeHead;
    enforceHostnameVary(response);

    response.writeHead(201, "Created", {
      VARY: "Next-Router-Prefetch",
    });

    expect(originalWriteHead).toHaveBeenCalledWith(201, "Created", {
      Vary: "Host, Next-Router-Prefetch",
    });
  });

  it("supports Node raw header arrays without altering other entries", () => {
    const { response } = createResponse();
    const originalWriteHead = response.writeHead;
    const cookies = ["session=one", "preference=two"];
    enforceHostnameVary(response);

    response.writeHead(200, [
      "Set-Cookie",
      cookies,
      "vArY",
      "RSC, host",
      "X-Unrelated",
      "unchanged",
    ]);

    expect(originalWriteHead).toHaveBeenCalledWith(200, [
      "Set-Cookie",
      cookies,
      "X-Unrelated",
      "unchanged",
      "Vary",
      "Host, RSC",
    ]);
  });
});

describe("storefront server configuration", () => {
  it("uses safe development and production bind defaults", () => {
    expect(
      resolveStorefrontServerConfiguration({ arguments_: ["--dev"] }),
    ).toEqual({ bindHost: "127.0.0.1", development: true, port: 3000 });
    expect(resolveStorefrontServerConfiguration()).toEqual({
      bindHost: "0.0.0.0",
      development: false,
      port: 3000,
    });
  });

  it("gives CLI bind configuration precedence over the environment", () => {
    expect(
      resolveStorefrontServerConfiguration({
        arguments_: ["--hostname", "127.0.0.2", "--port", "4100"],
        environment: {
          PORT: "4200",
          STOREFRONT_BIND_HOST: "0.0.0.0",
        },
      }),
    ).toEqual({ bindHost: "127.0.0.2", development: false, port: 4100 });
  });

  it.each([
    [["--port", "3000extra"], {}],
    [["--port", "0"], {}],
    [["--port", "65536"], {}],
    [[], { PORT: "3.5" }],
    [["--hostname", "https://store.example"], {}],
    [["--hostname", "127.0.0.1:3000"], {}],
    [["--hostname", "999.999.999.999"], {}],
    [[], { STOREFRONT_BIND_HOST: "bad host" }],
    [["--hostname"], {}],
  ])("rejects invalid bind input", (arguments_, environment) => {
    expect(() =>
      resolveStorefrontServerConfiguration({ arguments_, environment }),
    ).toThrow();
  });
});

describe("storefront request failures", () => {
  it("returns only a generic response before headers are sent", async () => {
    const { response } = createResponse();

    await handleStorefrontRequest(
      async (_request, outgoingResponse) => {
        outgoingResponse.statusMessage =
          "secret path C:/deployment and request contents";
        outgoingResponse.setHeader("X-Debug-Details", "environment secret");
        throw new Error("secret path C:/deployment and request contents");
      },
      { url: "/private?token=secret" },
      response,
    );

    expect(response.statusCode).toBe(500);
    expect(response.statusMessage).toBe("Internal Server Error");
    expect(response.getHeader("X-Debug-Details")).toBeUndefined();
    expect(response.setHeader).toHaveBeenCalledWith(
      "Cache-Control",
      "no-store",
    );
    expect(response.setHeader).toHaveBeenCalledWith(
      "Content-Type",
      "text/plain; charset=utf-8",
    );
    expect(response.setHeader).toHaveBeenCalledWith(
      "X-Content-Type-Options",
      "nosniff",
    );
    expect(response.end).toHaveBeenCalledWith("Internal Server Error");
    expect(JSON.stringify(response.end.mock.calls)).not.toContain("secret");
    expect(response.destroy).not.toHaveBeenCalled();
  });

  it("terminates safely after headers have been sent", async () => {
    const { response } = createResponse({ headersSent: true });

    await handleStorefrontRequest(
      async () => {
        throw new Error("sensitive failure");
      },
      {},
      response,
    );

    expect(response.destroy).toHaveBeenCalledOnce();
    expect(response.end).not.toHaveBeenCalled();
  });
});
