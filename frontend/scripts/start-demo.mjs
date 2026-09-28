import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

if (process.env.NODE_ENV === "production") {
  throw new Error("The demo storefront server cannot run in production.");
}

const server = fileURLToPath(new URL("start-storefront.mjs", import.meta.url));
const child = spawn(
  process.execPath,
  [server, "--dev", "--hostname", "127.0.0.1", "--port", "3000"],
  {
    env: { ...process.env, STOREFRONT_DEMO_MODE: "true" },
    stdio: "inherit",
  },
);

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => child.kill(signal));
}

child.on("exit", (code) => {
  process.exitCode = code ?? 1;
});
