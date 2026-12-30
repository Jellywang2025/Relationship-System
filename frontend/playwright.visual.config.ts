import { existsSync } from "node:fs";
import { defineConfig } from "@playwright/test";
import config from "./playwright.config";

if (!process.env.APP_CHROME_EXECUTABLE || !existsSync(process.env.APP_CHROME_EXECUTABLE)) {
  throw new Error("请设置 APP_CHROME_EXECUTABLE，指定已安装的正式 Chrome。");
}
if (!process.env.APP_E2E_VISUAL_DIR) {
  throw new Error("请设置 APP_E2E_VISUAL_DIR，指定截图输出目录。");
}
if (process.env.APP_E2E_BASE_URL) {
  throw new Error("视觉回归需使用自动创建的本地隔离服务。");
}

export default defineConfig({ ...config, testMatch: "exploration.spec.ts" });
