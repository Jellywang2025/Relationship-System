import { expect, test, type Page } from "@playwright/test";

async function signIn(page: Page) {
  await page.getByLabel("管理员账号").fill(process.env.APP_E2E_USERNAME ?? "");
  await page.getByLabel("密码", { exact: true }).fill(process.env.APP_E2E_PASSWORD ?? "");
  await page.getByRole("button", { name: "登录", exact: true }).click();
}

test("录入机构和档案，并在手机研判后通过时光机查询同一案例", async ({
  page, browser,
}, testInfo) => {
  test.setTimeout(60000);
  await page.goto("/orgs");
  await signIn(page);
  await page.getByRole("button", { name: "新建机构" }).click();
  await page.getByLabel("标准名称").fill("浏览器合成档案馆");
  await page.getByRole("button", { name: "创建机构" }).click();
  await expect(page.getByRole("button", { name: /浏览器合成档案馆/ })).toBeVisible();

  await page.getByRole("link", { name: "人物检索" }).click();
  await page.getByRole("button", { name: "新建档案" }).click();
  await page.getByLabel("姓名", { exact: true }).fill("演练人物甲");
  await page.getByRole("button", { name: "创建档案" }).click();
  await expect(page.getByRole("heading", { name: "演练人物甲" })).toBeVisible();
  await page.getByText("新增履历", { exact: true }).click();
  await page.getByLabel("职务或学习内容").fill("合成档案员");
  await page.getByLabel("标准机构").selectOption({ label: "浏览器合成档案馆" });
  await page.getByLabel("开始年月").fill("2015");
  await page.getByLabel("结束年月").fill("2018-03");
  await page.getByRole("button", { name: "添加履历" }).click();
  await expect(page.getByText("合成档案员", { exact: true })).toBeVisible();
  const profile = new URL(page.url()).pathname;

  const mobile = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  });
  try {
    const phone = await mobile.newPage();
    await phone.goto(profile);
    await signIn(phone);
    await expect(phone.getByRole("heading", { name: "演练人物甲" })).toBeVisible();
    await phone.getByLabel("记一笔", { exact: true }).fill("移动端合成研判证据");
    await phone.getByRole("button", { name: "保存笔记" }).click();
    await expect(phone.getByText("已记一笔")).toBeVisible();
    expect(await phone.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    if (process.env.APP_E2E_SCREENSHOTS)
      await phone.screenshot({ path: testInfo.outputPath("records-mobile.png"), fullPage: true });

    await page.getByRole("button", { name: "私有研判" }).click();
    await expect(page.getByRole("paragraph").filter({ hasText: "移动端合成研判证据" })).toBeVisible();
    await page.getByRole("link", { name: "时光机" }).click();
    await page.getByLabel("机构或行政区划").selectOption({ label: "浏览器合成档案馆" });
    await page.getByLabel("起始年月").fill("2015-01");
    await page.getByLabel("结束年月").fill("2018-12");
    await page.getByRole("button", { name: "查询任职" }).click();
    await expect(page.getByText("切片内任职 39 个月")).toBeVisible();
    await page.locator("summary").filter({ hasText: /^加入专题$/ }).click();
    await page.getByLabel("专题名称").fill("合成核验专题");
    await page.getByRole("button", { name: "加入专题", exact: true }).click();
    await expect(page.getByText("已加入专题")).toBeVisible();
    if (process.env.APP_E2E_SCREENSHOTS)
      await page.screenshot({ path: testInfo.outputPath("timeline-desktop.png"), fullPage: true });

    await page.getByLabel("全局搜索").fill("移动端合成研判证据");
    await page.getByRole("button", { name: "搜索", exact: true }).click();
    await expect(page.getByRole("link", { name: "演练人物甲" })).toBeVisible();
    await expect(page.getByText(/合成核验专题/)).toBeVisible();
  } finally {
    await mobile.close();
  }
});
