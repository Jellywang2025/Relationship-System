import { randomBytes } from "node:crypto";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

const external = process.env.APP_E2E_BASE_URL;
const root = fileURLToPath(new URL("..", import.meta.url));
const runDir = mkdtempSync(resolve(tmpdir(), "relationship-chrome-"));
const chrome = process.env.APP_CHROME_EXECUTABLE;
const scale = process.env.APP_E2E_SCALE === "1";
const baseURL = external ?? "http://127.0.0.1:17643";

process.env.APP_E2E_USERNAME ??= "研究管理员";
process.env.APP_E2E_PASSWORD ??= randomBytes(24).toString("base64url");

export default defineConfig({
  testDir: "e2e",
  outputDir: runDir,
  workers: 1,
  fullyParallel: false,
  reporter: [["list"]],
  use: {
    baseURL,
    browserName: "chromium",
    launchOptions: chrome ? { executablePath: chrome } : {},
  },
  webServer: external ? undefined : {
    command: '"' + (process.env.CHECK_PYTHON ?? "python") +
      '" -m uvicorn tests.ingestion_browser_server:create_app --factory --host 127.0.0.1 --port 17643 --no-access-log',
    cwd: root,
    url: baseURL + "/api/health",
    reuseExistingServer: false,
    timeout: scale ? 420_000 : 60_000,
    stdout: scale ? "pipe" : "ignore",
    env: {
      APP_DB_PATH: resolve(runDir, "browser.sqlite"),
      APP_SECRET_KEY: randomBytes(32).toString("base64").replaceAll("+", "-").replaceAll("/", "_"),
      APP_ADMIN_USERNAME: process.env.APP_E2E_USERNAME,
      APP_ADMIN_PASSWORD: process.env.APP_E2E_PASSWORD,
      APP_PUBLIC_ORIGIN: baseURL,
      APP_FRONTEND_DIR: resolve(root, process.env.APP_FRONTEND_DIR ?? "frontend/dist"),
      PYTHONDONTWRITEBYTECODE: "1",
    },
  },
});
