import { createHash } from "node:crypto";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { expect, type Locator, type Page, type TestInfo } from "@playwright/test";

export const sampleText = "周谨宁，1971年8月生，栖云洛汀人。\n\n" +
  "2011年至2013年任洛汀市委办综合科科长；2014年1月至2016年8月任洛汀市委办副主任；" +
  "2016年9月至2020年4月任白沙县委书记；2020年4月至今任临浦市政府常务副市长。\n" +
  "2009年1月至2010年12月任洛汀档案局档案员。";
export const followupText = "周谨宁，1998年1月至1999年12月任栖云省地方志馆档案员。";

export async function screenshot(page: Page, name: string) {
  const output = process.env.APP_E2E_VISUAL_DIR;
  if (!output) return;
  await mkdir(output, { recursive: true });
  await page.evaluate(async () => {
    await document.fonts.ready;
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
  });
  await page.screenshot({ path: join(output, name + ".png"), animations: "disabled" });
  if (await page.evaluate(() => document.documentElement.scrollHeight > innerHeight)) {
    await page.screenshot({ path: join(output, name + "-full.png"), fullPage: true, animations: "disabled" });
  }
}

export async function noOverflow(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth), page.url()).toBe(390);
}

export async function tap(target: Locator) {
  await expect(target).toBeVisible();
  const box = await target.boundingBox();
  expect(box?.width).toBeGreaterThanOrEqual(44);
  expect(box?.height).toBeGreaterThanOrEqual(44);
  await target.tap();
}

export const scaledBrowserRun = process.env.APP_E2E_SCALE === "1";
export const backupTimeout = scaledBrowserRun ? 150_000 : 40_000;

export async function downloadBackup(page: Page, info: TestInfo, name: string) {
  const pending = page.waitForEvent("download", { timeout: backupTimeout });
  await page.getByRole("button", { name: "下载备份" }).click();
  const file = info.outputPath(name + ".sqlite");
  await (await pending).saveAs(file);
  return file;
}

export async function restoreBackup(page: Page, file: string) {
  await page.goto("/settings/backup");
  await page.getByLabel("备份文件").setInputFiles(file);
  await page.getByRole("button", { name: "校验备份" }).click();
  await expect(page.getByText("文件校验通过，可以恢复。")).toBeVisible({ timeout: backupTimeout });
  await page.getByRole("button", { name: "恢复数据库" }).click();
  await page.getByRole("button", { name: "确认覆盖" }).click();
  await expect(page.getByRole("heading", { name: "登录脉络" })).toBeVisible({ timeout: backupTimeout });
}

export function inspectBackup(file: string) {
  const database = new DatabaseSync(file, { readOnly: true });
  try {
    const tables = [
      "officials", "tenures", "tenure_groups", "org_nodes", "org_aliases",
      "official_research", "research_notes", "manual_relations", "source_documents",
      "ingestion_tasks", "relation_edges", "schema_migrations", "settings", "admin", "ingestion_limits", "relation_clock",
    ];
    expect(database.prepare("PRAGMA integrity_check").get()).toMatchObject({ integrity_check: "ok" });
    expect(database.prepare("PRAGMA foreign_key_check").all()).toEqual([]);
    expect(database.prepare("SELECT count(*) AS count FROM sessions").get()).toMatchObject({ count: 0 });
    return Object.fromEntries(tables.map((table) => {
      const rows = database.prepare(`SELECT * FROM ${table}`).all().map((row) => JSON.stringify(row)).sort();
      const digest = createHash("sha256").update(JSON.stringify(rows)).digest("hex");
      return [table, { count: rows.length, digest }];
    }));
  } finally {
    database.close();
  }
}
