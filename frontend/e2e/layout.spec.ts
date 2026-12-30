import { randomBytes } from "node:crypto";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";

test.use({ viewport: { width: 1280, height: 1024 }, deviceScaleFactor: 2 });

async function signIn(page: Page) {
  await page.getByLabel("管理员账号").fill(process.env.APP_E2E_USERNAME ?? "");
  await page.getByLabel("密码", { exact: true }).fill(process.env.APP_E2E_PASSWORD ?? "");
  await page.getByRole("button", { name: "登录", exact: true }).click();
}

async function screenshot(page: Page, name: string) {
  const output = process.env.APP_E2E_SCREENSHOT_DIR;
  if (!output) return;
  await mkdir(output, { recursive: true });
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: join(output, name + ".png"), animations: "disabled" });
  const scrolls = await page.evaluate(() => document.documentElement.scrollHeight > innerHeight);
  if (scrolls) {
    await page.screenshot({ path: join(output, name + "-full.png"), animations: "disabled", fullPage: true });
  }
}

test("桌面研究台使用独立白色侧栏和冷灰画布", async ({ page }) => {
  await page.goto("/");
  await signIn(page);
  const navigation = page.getByRole("navigation", { name: "知识库" });
  await expect(navigation).toBeVisible();
  const sidebar = page.getByRole("complementary", { name: "主导航" });
  await expect(sidebar).toHaveCSS("position", "fixed", { timeout: 3000 });
  await expect(sidebar).toHaveCSS("width", "224px");
  await expect(sidebar).toHaveCSS("background-color", "rgb(255, 255, 255)");
  await expect(page.getByRole("main")).toHaveCSS("background-color", "rgb(246, 248, 250)");
  await expect(sidebar.getByText("本机 HTTP 连接")).toBeVisible();
});

test("桌面和手机浏览同一组合成资料与设置", async ({ page, browser }) => {
  test.setTimeout(60000);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "登录脉络" })).toBeVisible();
  await screenshot(page, "00-login");
  await signIn(page);
  await expect(page.getByRole("main").getByLabel("全局搜索")).toBeVisible();

  async function create(path: string, data: object) {
    const response = await page.request.post(`/api/${path}`, { data });
    expect(response.ok(), `${path} ${response.status()}`).toBeTruthy();
    return (await response.json()).id as string;
  }

  const province = await create("orgs", { name: "示例青岚省", node_type: "region", region_level: "province" });
  const city = await create("orgs", { name: "澄屿市", node_type: "region", region_level: "city", parent_id: province });
  const office = await create("orgs", {
    name: "澄屿市档案协调办公室", node_type: "org", region_id: city,
    org_category: "hub_office", admin_level: 5, aliases: ["澄屿档案办", "市档案协调办"],
    lineage_group_id: "澄屿档案协调机构沿革",
  });
  await create("orgs", { name: "澄屿市档案联络处", node_type: "org", region_id: city,
    lineage_group_id: "澄屿档案协调机构沿革" });
  await create("orgs", { name: "青岚地方研修学院", node_type: "school" });

  const fixture = [
    { name: "示例员甲", title: "档案协调办公室主任", rank: 5, start: 201502, end: 201806, status: "active" },
    { name: "示例员乙", title: "档案协调办公室副主任", rank: 4, start: 201508, end: 201812, status: "active" },
    { name: "示例员丙", title: "综合科科长", rank: 3, start: 201504, end: 201710, status: "retired" },
    { name: "示例员丁", title: "档案编研科科长", rank: 3, start: 201702, end: 201812, status: "transferred" },
  ];
  let profile = "";
  for (const person of fixture) {
    const id = await create("officials", {
      name: person.name, current_title: person.title, current_status: person.status,
      hometown_region_id: city, gender: "女", birth_ym: 197205,
      tags: ["档案协调", "重点跟踪"], topics: ["澄屿档案沿革", "青岚任职核对"],
    });
    await create(`officials/${id}/tenures`, {
      org_node_id: office, title: person.title, start_ym: person.start, end_ym: person.end, rank_level: person.rank,
    });
    if (person === fixture[0]) {
      profile = `/officials/${id}`;
      await create(`officials/${id}/tenures`, {
        org_node_id: office, title: "综合科科长", start_ym: 201102, end_ym: 201501, rank_level: 3,
      });
    }
  }

  await page.reload();
  const profiles = page.getByRole("region", { name: "检索结果" }).getByRole("link", { name: /^示例员/ });
  await expect(profiles).toHaveCount(4);
  await expect(page.getByRole("heading", { name: "研判专题" })).toBeVisible();
  await screenshot(page, "01-home");
  let matchingSearches = 0;
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname === "/api/search" && url.searchParams.get("q") === "澄屿档案办") matchingSearches++;
  });
  await page.getByLabel("全局搜索").fill("澄屿档案办");
  await expect(page.getByRole("region", { name: "全局搜索结果" }).getByRole("link", { name: "示例员甲" })).toBeVisible();
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  await expect(profiles).toHaveCount(4);
  expect.soft(matchingSearches).toBe(1);
  await screenshot(page, "01-search-results");

  await page.getByRole("link", { name: "机构树治理" }).click();
  await page.getByLabel("查找机构").fill("澄屿档案办");
  await page.getByRole("button", { name: /澄屿市档案协调办公室/ }).click();
  await expect(page.getByRole("region", { name: "机构属性" })).toContainText("澄屿市");
  await expect(page.getByText("澄屿档案协调机构沿革", { exact: true })).toBeVisible();
  await page.getByLabel("查找机构").clear();
  await page.getByRole("heading", { name: "机构树治理" }).click();
  await screenshot(page, "06-org-tree");
  await page.getByRole("button", { name: "编辑属性" }).click();
  await page.getByLabel("标准名称").fill("澄屿市档案协调办公室草稿");
  await page.getByRole("button", { name: "合并或删除" }).click();
  await expect(page.getByLabel("保留的目标机构")).toBeVisible();
  await page.getByRole("button", { name: "编辑属性" }).click();
  await expect.soft(page.getByLabel("标准名称")).toHaveValue("澄屿市档案协调办公室草稿", { timeout: 1500 });

  await page.getByRole("link", { name: "时光机" }).click();
  await page.getByLabel("机构或行政区划").selectOption(city);
  await page.getByLabel("包含下辖机构").check();
  await page.getByLabel("起始年月").fill("2015-01");
  await page.getByLabel("结束年月").fill("2018-12");
  await page.getByRole("button", { name: "查询任职" }).click();
  await expect(page.getByRole("heading", { name: "4 位任职人员" })).toBeVisible();
  await page.getByRole("checkbox", { name: "将示例员甲加入对比" }).check();
  await page.getByRole("checkbox", { name: "将示例员乙加入对比" }).check();
  await expect(page.getByRole("heading", { name: "并排时间轴" })).toBeVisible();
  await screenshot(page, "05-timemachine");

  await page.getByRole("link", { name: "系统设置" }).click();
  await expect(page.getByRole("heading", { name: "账号安全与全库备份" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "履历解析模型" })).toBeVisible();
  const template = page.getByRole("textbox", { name: /^抽取指令/ });
  const initialTemplate = await template.inputValue();
  await template.fill("");
  const templateSummary = page.getByText("抽取指令与定级参考", { exact: true });
  await templateSummary.click();
  await expect(template).toBeHidden();
  await page.getByRole("button", { name: "保存设置" }).click();
  await expect.soft(template).toBeVisible({ timeout: 1500 });
  if (!await template.isVisible()) await templateSummary.click();
  await template.fill(initialTemplate);
  await page.getByLabel("API Base URL").fill("https://model.example.test/v1");
  await page.getByLabel("模型名称").fill("archive-extractor");
  await page.getByLabel("API Key").fill(randomBytes(24).toString("base64url"));
  await page.getByLabel("启用维基百科代理").check();
  await page.getByLabel("代理地址").fill("http://proxy.example.test:8080");
  await page.getByRole("button", { name: "保存设置" }).click();
  await expect(page.getByRole("status")).toContainText("设置已保存");
  await expect(page.getByLabel("API Key")).toHaveAttribute("placeholder", "已保存");
  await screenshot(page, "07-settings-backup");
  await page.getByRole("link", { name: "备份与恢复" }).click();
  await expect(page.getByRole("heading", { name: "从备份恢复" })).toBeVisible();
  await screenshot(page, "07-backup");
  await page.getByRole("link", { name: "系统设置" }).click();
  await page.getByRole("link", { name: "账号安全" }).click();
  await expect(page.getByRole("heading", { name: "账号安全" })).toBeVisible();
  await screenshot(page, "07-account");
  await page.goto(profile);
  await page.getByRole("button", { name: "履历", exact: true }).click();
  await expect(page.getByRole("heading", { name: "履历时间线" })).toBeVisible();
  await expect.soft(page.locator(".dossier-heading")).toContainText("澄屿市", { timeout: 1500 });
  await screenshot(page, "02-profile");

  const mobile = await browser.newContext({
    viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
  });
  try {
    const phone = await mobile.newPage();
    await phone.goto(profile);
    await signIn(phone);
    await expect(phone.getByRole("heading", { name: "示例员甲", level: 1 })).toBeVisible();
    const menu = phone.getByRole("button", { name: "菜单" });
    await expect(menu).toBeVisible();
    await menu.tap();
    await expect(phone.getByRole("navigation", { name: "知识库" })).toBeVisible();
    await phone.getByRole("link", { name: "官员档案库" }).tap();
    await expect(phone.getByRole("navigation", { name: "知识库" })).toBeHidden();
    await phone.getByRole("link", { name: "示例员甲" }).tap();
    const note = phone.getByRole("button", { name: "保存笔记" });
    expect((await note.boundingBox())?.height).toBeGreaterThanOrEqual(44);
    expect(await phone.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await phone.getByLabel("记一笔", { exact: true }).fill("核对两段任职的交接月份。");
    await note.tap();
    await expect(phone.getByText("已记一笔")).toBeVisible();
    await screenshot(phone, "08-mobile-profile");
    await page.getByRole("button", { name: "私有研判" }).click();
    await expect(page.getByRole("paragraph").filter({ hasText: "核对两段任职的交接月份。" })).toBeVisible();
    await screenshot(page, "02-profile-research");

    await phone.goto("/timeline");
    await phone.getByLabel("机构或行政区划").selectOption(city);
    await phone.getByLabel("包含下辖机构").check();
    await phone.getByLabel("起始年月").fill("2015-01");
    await phone.getByLabel("结束年月").fill("2018-12");
    await phone.getByRole("button", { name: "查询任职" }).tap();
    const choose = phone.getByRole("checkbox", { name: "将示例员甲加入对比" });
    await expect(choose).toBeVisible();
    const touchTarget = await choose.evaluate((control: HTMLInputElement) => {
      const rect = control.labels?.[0]?.getBoundingClientRect();
      return { width: rect?.width ?? 0, height: rect?.height ?? 0 };
    });
    expect.soft(touchTarget.width).toBeGreaterThanOrEqual(44);
    expect.soft(touchTarget.height).toBeGreaterThanOrEqual(44);
    await choose.tap();
    await expect(choose).toBeChecked();
    expect(await phone.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await screenshot(phone, "05-timemachine-mobile");
  } finally {
    await mobile.close();
  }
});
