import { isIP } from "node:net";

const HOST_TOKEN = "host";
const VARY_HEADER = "vary";

function isVaryHeader(name) {
  return String(name).toLowerCase() === VARY_HEADER;
}

export function mergeVaryHeaders(...values) {
  const tokens = values
    .flatMap((value) => (Array.isArray(value) ? value : [value]))
    .flatMap((value) => String(value ?? "").split(","))
    .map((value) => value.trim())
    .filter(Boolean);

  if (tokens.includes("*")) {
    return "*";
  }

  const unique = new Map();
  for (const token of tokens) {
    const normalized = token.toLowerCase();
    if (!unique.has(normalized)) {
      unique.set(normalized, normalized === HOST_TOKEN ? "Host" : token);
    }
  }
  if (!unique.has(HOST_TOKEN)) {
    unique.set(HOST_TOKEN, "Host");
  }
  return [...unique.values()].join(", ");
}

function mergeObjectHeaders(headers, currentVary) {
  const merged = {};
  const varyValues = [currentVary];
  for (const [name, value] of Object.entries(headers)) {
    if (isVaryHeader(name)) {
      varyValues.push(value);
    } else {
      merged[name] = value;
    }
  }
  merged.Vary = mergeVaryHeaders(...varyValues);
  return merged;
}

function mergeRawHeaders(headers, currentVary) {
  const merged = [];
  const varyValues = [currentVary];
  for (let index = 0; index < headers.length; index += 2) {
    const name = headers[index];
    const value = headers[index + 1];
    if (isVaryHeader(name)) {
      varyValues.push(value);
    } else {
      merged.push(name, value);
    }
  }
  merged.push("Vary", mergeVaryHeaders(...varyValues));
  return merged;
}

function mergeWriteHeadHeaders(headers, currentVary) {
  return Array.isArray(headers)
    ? mergeRawHeaders(headers, currentVary)
    : mergeObjectHeaders(headers, currentVary);
}

export function enforceHostnameVary(response) {
  const setHeader = response.setHeader.bind(response);
  const appendHeader = response.appendHeader.bind(response);
  const removeHeader = response.removeHeader.bind(response);
  const writeHead = response.writeHead.bind(response);

  response.setHeader = (name, value) =>
    setHeader(
      name,
      isVaryHeader(name)
        ? mergeVaryHeaders(response.getHeader(name), value)
        : value,
    );
  response.appendHeader = (name, value) =>
    isVaryHeader(name)
      ? setHeader(name, mergeVaryHeaders(response.getHeader(name), value))
      : appendHeader(name, value);
  response.removeHeader = (name) =>
    isVaryHeader(name)
      ? setHeader(name, mergeVaryHeaders(response.getHeader(name)))
      : removeHeader(name);
  response.writeHead = (statusCode, statusMessageOrHeaders, headers) => {
    const currentVary = response.getHeader("Vary");
    if (typeof statusMessageOrHeaders === "string") {
      if (headers === undefined) {
        response.setHeader("Vary", currentVary);
        return writeHead(statusCode, statusMessageOrHeaders);
      }
      return writeHead(
        statusCode,
        statusMessageOrHeaders,
        mergeWriteHeadHeaders(headers, currentVary),
      );
    }
    if (statusMessageOrHeaders === undefined) {
      response.setHeader("Vary", currentVary);
      return writeHead(statusCode);
    }
    return writeHead(
      statusCode,
      mergeWriteHeadHeaders(statusMessageOrHeaders, currentVary),
    );
  };

  response.setHeader("Vary", "Host");
}

function parseArguments(arguments_) {
  const options = new Map();
  let development = false;
  for (let index = 0; index < arguments_.length; index += 1) {
    const argument = arguments_[index];
    if (argument === "--dev") {
      development = true;
      continue;
    }
    if (argument !== "--hostname" && argument !== "--port") {
      throw new Error(`Unknown storefront server option: ${argument}`);
    }
    if (options.has(argument)) {
      throw new Error(`Duplicate storefront server option: ${argument}`);
    }
    const value = arguments_[index + 1];
    if (value === undefined || value.startsWith("--")) {
      throw new Error(`A value is required for ${argument}.`);
    }
    options.set(argument, value);
    index += 1;
  }
  return { development, options };
}

function validBindHost(value) {
  if (
    typeof value !== "string" ||
    value.length === 0 ||
    value.length > 253 ||
    value !== value.trim()
  ) {
    return false;
  }
  if (isIP(value) !== 0) {
    return true;
  }
  if (/^\d+(?:\.\d+){3}$/u.test(value)) {
    return false;
  }
  const labels = value.split(".");
  return labels.every(
    (label) =>
      label.length > 0 &&
      label.length <= 63 &&
      /^[a-z\d](?:[a-z\d-]*[a-z\d])?$/iu.test(label),
  );
}

function parsePort(value) {
  const text = String(value);
  if (!/^[1-9]\d{0,4}$/u.test(text)) {
    throw new Error(
      "The storefront port must be an integer from 1 through 65535.",
    );
  }
  const port = Number(text);
  if (port > 65_535) {
    throw new Error(
      "The storefront port must be an integer from 1 through 65535.",
    );
  }
  return port;
}

export function resolveStorefrontServerConfiguration({
  arguments_ = [],
  environment = {},
} = {}) {
  const { development, options } = parseArguments(arguments_);
  const bindHost =
    options.get("--hostname") ??
    environment.STOREFRONT_BIND_HOST ??
    (development ? "127.0.0.1" : "0.0.0.0");
  if (!validBindHost(bindHost)) {
    throw new Error("A valid storefront bind hostname is required.");
  }
  const port = parsePort(options.get("--port") ?? environment.PORT ?? "3000");
  return { bindHost, development, port };
}

export async function handleStorefrontRequest(handler, request, response) {
  try {
    await handler(request, response);
  } catch {
    if (response.headersSent) {
      response.destroy();
      return;
    }
    for (const name of response.getHeaderNames()) {
      response.removeHeader(name);
    }
    response.statusCode = 500;
    response.statusMessage = "Internal Server Error";
    response.setHeader("Cache-Control", "no-store");
    response.setHeader("Content-Type", "text/plain; charset=utf-8");
    response.setHeader("X-Content-Type-Options", "nosniff");
    response.end("Internal Server Error");
  }
}
