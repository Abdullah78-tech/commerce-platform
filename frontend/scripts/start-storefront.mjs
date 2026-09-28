import { createServer } from "node:http";
import {
  enforceHostnameVary,
  handleStorefrontRequest,
  resolveStorefrontServerConfiguration,
} from "./storefront-server.mjs";

const { bindHost, development, port } = resolveStorefrontServerConfiguration({
  arguments_: process.argv.slice(2),
  environment: process.env,
});

process.env.NODE_ENV = development ? "development" : "production";
const { default: next } = await import("next");
const application = next({ dev: development, hostname: bindHost, port });
const handle = application.getRequestHandler();

await application.prepare();
const server = createServer((request, response) => {
  enforceHostnameVary(response);
  void handleStorefrontRequest(handle, request, response);
});

server.listen(port, bindHost, () => {
  console.log(
    `Storefront listening at http://${bindHost}:${port} in ${development ? "development" : "production"} mode`,
  );
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => server.close(() => process.exit(0)));
}
