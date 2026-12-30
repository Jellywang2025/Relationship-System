import { randomBytes } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { backupTimeout, scaledBrowserRun } from "./explorationEvidence";

test.use({ viewport: { width: 1280, height: 1024 } });

async function signIn(page: Page, password: string) {
  await page.getByLabel("管理员账号").fill(process.env.APP_E2E_USERNAME ?? "");
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
}

test("same store through desktop settings, mobile backup, restore and password change", async ({
  page, browser,
}, testInfo) => {
  test.setTimeout(scaledBrowserRun ? 300_000 : 90_000);
  const initialPassword = process.env.APP_E2E_PASSWORD ?? "";
  const mode = "synthetic-browser-model";
  const changed = "synthetic-changed-model";
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "登录脉络" })).toBeVisible();
  await signIn(page, initialPassword);
  await expect(page.getByRole("heading", { name: "履历解析模型" })).toBeVisible();
  await page.getByLabel("API Base URL").fill("https://model.example.test/v1");
  await page.getByLabel("模型名称").fill(mode);
  await page.getByLabel("API Key").fill(randomBytes(24).toString("base64url"));
  await page.getByRole("button", { name: "保存设置" }).click();
  await expect(page.getByRole("status")).toContainText("设置已保存");
  await page.getByLabel("API Base URL").fill("https://changed.example.test/v1");
  await page.getByRole("button", { name: "保存设置" }).click();
  const rebind = page.getByText("模型地址已变更，请重填或清除已保存的 API Key。");
  await expect(rebind).toBeVisible();
  await page.getByLabel("API Key").fill(randomBytes(24).toString("base64url"));
  await page.getByRole("button", { name: "保存设置" }).click();
  await expect(rebind).toBeHidden();
  await expect(page.getByRole("status")).toContainText("设置已保存");
  if (process.env.APP_E2E_SCREENSHOTS) {
    await page.screenshot({ path: testInfo.outputPath("settings-desktop.png"), fullPage: true });
  }

  const mobile = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const phone = await mobile.newPage();
  await phone.goto("/settings");
  await signIn(phone, initialPassword);
  await expect(phone.getByLabel("模型名称")).toHaveValue(mode);
  await expect(phone.getByLabel("API Key")).toHaveAttribute("placeholder", "已保存");
  await page.getByLabel("API Base URL").fill("https://confirmed.example.test/v1");
  await page.getByRole("button", { name: "保存设置" }).click();
  await expect(rebind).toBeVisible();
  await phone.getByLabel("API Key").fill(randomBytes(24).toString("base64url"));
  await phone.getByRole("button", { name: "保存设置" }).click();
  await expect(phone.getByRole("alert")).toContainText("服务地址已被修改");
  await phone.getByRole("button", { name: "刷新设置" }).click();
  await expect(phone.getByLabel("API Base URL")).toHaveValue("https://confirmed.example.test/v1");
  await expect(phone.getByLabel("API Key")).toHaveValue("");
  await phone.getByLabel("API Key").fill(randomBytes(24).toString("base64url"));
  await phone.getByRole("button", { name: "保存设置" }).click();
  await expect(phone.getByRole("status")).toContainText("设置已保存");
  await phone.getByRole("link", { name: "备份与恢复" }).click();
  await expect(phone.getByRole("heading", { name: "备份与恢复" })).toBeVisible();
  expect(await phone.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  if (process.env.APP_E2E_SCREENSHOTS) {
    await phone.screenshot({ path: testInfo.outputPath("backup-mobile.png"), fullPage: true });
  }
  const [download] = await Promise.all([
    phone.waitForEvent("download", { timeout: backupTimeout }),
    phone.getByRole("button", { name: "下载备份" }).click(),
  ]);
  const snapshot = testInfo.outputPath("isolated-backup.sqlite");
  await download.saveAs(snapshot);

  await page.getByLabel("模型名称").fill(changed);
  await page.getByRole("button", { name: "保存设置" }).click();
  await expect(page.getByRole("status")).toContainText("设置已保存");
  await phone.getByLabel("备份文件").setInputFiles(snapshot);
  await expect(phone.getByRole("button", { name: "恢复数据库" })).toBeDisabled();
  await phone.getByRole("button", { name: "校验备份" }).click();
  await expect(phone.getByRole("status")).toContainText("文件校验通过", { timeout: backupTimeout });
  await phone.getByRole("button", { name: "恢复数据库" }).click();
  await phone.getByRole("button", { name: "先不恢复" }).click();
  await page.reload();
  await expect(page.getByLabel("模型名称")).toHaveValue(changed);
  await phone.getByRole("button", { name: "恢复数据库" }).click();
  await phone.getByRole("button", { name: "确认覆盖" }).click();
  await expect(phone.getByRole("status")).toContainText("数据库已恢复", { timeout: backupTimeout });
  await page.reload();
  await expect(page).toHaveURL(/\/login$/);
  await signIn(page, initialPassword);
  await expect(page.getByLabel("模型名称")).toHaveValue(mode);

  await page.getByRole("link", { name: "账号安全" }).click();
  const newPassword = randomBytes(24).toString("base64url");
  await page.getByLabel("当前密码").fill(initialPassword);
  await page.getByLabel("新密码", { exact: true }).fill(newPassword);
  await page.getByLabel("确认新密码").fill(newPassword);
  await page.getByRole("button", { name: "更新密码" }).click();
  await expect(page.getByRole("status")).toContainText("密码已更新");
  await signIn(page, newPassword);
  await page.getByRole("button", { name: "退出登录" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await mobile.close();
});
