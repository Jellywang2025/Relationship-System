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
  const topicName = "合成、核验专题 现场";
  const literalTopic = "原始专题";
  const multilineTopic = "两行专题 第二行";
  await page.goto("/orgs");
  await signIn(page);
  await page.getByRole("button", { name: "新建机构" }).click();
  await page.getByLabel("标准名称").fill("浏览器合成档案馆");
  await page.getByRole("button", { name: "创建机构" }).click();
  await expect(page.getByRole("button", { name: /浏览器合成档案馆/ })).toBeVisible();

  await page.getByRole("link", { name: "总览与搜索" }).click();
  await page.getByRole("button", { name: "新建档案" }).click();
  await page.getByLabel("姓名", { exact: true }).fill("演练人物甲");
  await page.getByRole("button", { name: "创建档案" }).click();
  await expect(page.getByRole("heading", { name: "演练人物甲", level: 1 })).toBeVisible();
  await page.getByText("新增履历", { exact: true }).click();
  await page.getByLabel("职务或学习内容").fill("合成档案员");
  await page.getByLabel("标准机构").selectOption({ label: "浏览器合成档案馆" });
  await page.getByLabel("开始年月").fill("2015");
  await page.getByLabel("结束年月").fill("2018-03");
  await page.getByRole("button", { name: "添加履历" }).click();
  await expect(page.getByText("合成档案员", { exact: true })).toBeVisible();
  const profile = new URL(page.url()).pathname;
  await page.getByText("合成档案员", { exact: true }).click();
  const editor = page.locator("details.tenure-item").filter({ hasText: "合成档案员" });
  await page.getByText("维护任期组", { exact: true }).click();
  await page.getByText("新建任期组", { exact: true }).click();
  await page.getByLabel("任期组名称").fill("首段人工任期");
  await page.getByLabel("人工修正级别").selectOption("7");
  await page.getByRole("checkbox", { name: /合成档案员/ }).check();
  await page.getByRole("button", { name: "建立分组" }).click();
  await expect(page.locator(".dossier-heading")).toContainText("正厅级");
  await editor.getByLabel("职务或学习内容").fill("合成档案主任");
  await editor.getByRole("button", { name: "保存履历" }).click();
  await expect(page.getByText("合成档案主任", { exact: true })).toBeVisible();
  await expect.soft(page.locator(".dossier-heading")).toContainText("正厅级");

  const mobile = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  });
  try {
    const phone = await mobile.newPage();
    await phone.goto(profile);
    await signIn(phone);
    await expect(phone.getByRole("heading", { name: "演练人物甲", level: 1 })).toBeVisible();
    await phone.getByLabel("记一笔", { exact: true }).fill("移动端合成研判证据");
    await phone.getByRole("button", { name: "保存笔记" }).click();
    await expect(phone.getByText("已记一笔")).toBeVisible();
    expect(await phone.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    if (process.env.APP_E2E_SCREENSHOTS)
      await phone.screenshot({ path: testInfo.outputPath("records-mobile.png"), fullPage: true });
    await phone.getByRole("button", { name: "私有研判" }).click();
    await expect(phone.getByLabel("家族与亲属备注")).toHaveValue("");

    await page.getByRole("button", { name: "私有研判" }).click();
    await expect(page.getByRole("paragraph").filter({ hasText: "移动端合成研判证据" })).toBeVisible();
    await page.getByRole("link", { name: "时光机" }).click();
    await page.getByLabel("机构或行政区划").selectOption({ label: "浏览器合成档案馆" });
    await page.getByLabel("起始年月").fill("2015-01");
    await page.getByLabel("结束年月").fill("2018-12");
    await page.getByRole("button", { name: "查询任职" }).click();
    await expect(page.getByText("切片内全部任职 39 个月")).toBeVisible();
    await page.locator("summary").filter({ hasText: /^加入专题$/ }).click();
    await page.getByRole("textbox", { name: "专题名称", exact: true }).fill("\ufeff 合成、核验专题\n\t现场 ");
    await page.getByRole("button", { name: "加入专题", exact: true }).click();
    await expect(page.getByText("已加入专题")).toBeVisible();
    await phone.getByLabel("家族与亲属备注").fill("  手机端新增独立备注  ");
    await phone.getByRole("button", { name: "保存研判备注" }).click();
    await expect(phone.getByText("已保存", { exact: true })).toBeVisible();
    const literalResponse = await page.request.post(`/api${profile}/topics`, { data: { topic: "\ufeff" + literalTopic } });
    expect(literalResponse.ok()).toBeTruthy();
    expect((await literalResponse.json()).topics).toContain(literalTopic);
    const multilineResponse = await page.request.post(`/api${profile}/topics`, { data: { topic: "两行专题\n第二行" } });
    expect(multilineResponse.ok()).toBeTruthy();
    await phone.reload();
    await phone.getByRole("button", { name: "私有研判" }).click();
    await expect.soft(phone.getByLabel("家族与亲属备注")).toHaveValue("  手机端新增独立备注  ");
    await phone.getByLabel("家族与亲属备注").fill("已撤销的暂存备注");
    await phone.getByLabel("家族与亲属备注").fill("  手机端新增独立备注  ");
    const concurrent = await page.request.patch(`/api${profile}`, { data: { family_notes: "另一端新家族备注" } });
    expect(concurrent.ok()).toBeTruthy();
    await phone.getByLabel("关联企业与商界备注").fill("单独新增企业备注");
    await phone.getByRole("button", { name: "保存研判备注" }).click();
    await expect(phone.getByText("已保存", { exact: true })).toBeVisible();
    const after = await page.request.get(`/api${profile}`);
    const saved = await after.json();
    expect.soft(saved.topics).toContain(literalTopic);
    expect.soft(saved.family_notes).toBe("另一端新家族备注");
    if (process.env.APP_E2E_SCREENSHOTS)
      await page.screenshot({ path: testInfo.outputPath("timeline-desktop.png"), fullPage: true });

    await page.getByLabel("全局搜索").fill("移动端合成研判证据");
    await expect(page.getByRole("region", { name: "全局搜索结果" }).getByRole("link", { name: "演练人物甲" })).toBeVisible();
    await page.getByRole("button", { name: "搜索", exact: true }).click();
    await expect(page.getByRole("link", { name: "演练人物甲" })).toBeVisible();
    await expect(page.getByRole("region", { name: "检索结果" }).getByText(topicName)).toBeVisible();
    await page.getByText("筛选条件", { exact: true }).click();
    await page.getByLabel("专题", { exact: true }).fill(topicName);
    await expect(page.getByRole("link", { name: "演练人物甲" })).toBeVisible();
    const [exactMatch] = await Promise.all([
      page.waitForResponse((response) => {
        const url = new URL(response.url());
        return url.pathname === "/api/search" && url.searchParams.get("topic") === multilineTopic;
      }, { timeout: 8000 }),
      page.getByRole("button", { name: "按专题筛选 两行专题 第二行", exact: true }).click(),
    ]);
    expect(exactMatch.ok()).toBeTruthy();
    expect((await exactMatch.json()).items).toHaveLength(1);
  } finally {
    await mobile.close();
  }
});

test("人物和机构仅保存更改字段并拒绝并发改名", async ({ page, request }) => {
  test.setTimeout(45000);
  await page.goto("/orgs");
  await signIn(page);
  await expect(page.getByRole("heading", { name: "机构树" })).toBeVisible();
  const secondLogin = await request.post("/api/auth/login", { data: {
    username: process.env.APP_E2E_USERNAME ?? "", password: process.env.APP_E2E_PASSWORD ?? "",
  } });
  expect(secondLogin.ok()).toBeTruthy();
  const create = async (path: string, body: object) => {
    const response = await page.request.post(path, { data: body });
    expect(response.ok()).toBeTruthy();
    return (await response.json()).id as string;
  };
  const org = await create("/api/orgs", { name: "跨端测试机构", node_type: "org", aliases: ["原机构别名"] });
  const person = await create("/api/officials", { name: "跨端测试人物", aliases: ["原曾用名"] });
  for (const mode of ["org", "profile"] as const) {
    const path = mode === "org" ? `/api/orgs/${org}` : `/api/officials/${person}`;
    await page.goto(mode === "org" ? "/orgs" : `/officials/${person}`);
    if (mode === "org") {
      await page.getByRole("button", { name: /跨端测试机构/ }).click();
      await page.getByRole("button", { name: "编辑属性" }).click();
    }
    else await page.getByRole("button", { name: "编辑档案" }).click();
    const alias = page.getByRole("textbox", { name: mode === "org" ? "别名 1" : "曾用名 1", exact: true });
    await expect(alias).toHaveValue(mode === "org" ? "原机构别名" : "原曾用名");
    const other = page.getByLabel(mode === "org" ? "行政层级" : "现任或最后职务", { exact: true });
    const save = page.getByRole("button", { name: mode === "org" ? "保存机构" : "保存画像" });
    const apply = async (data: object) => expect((await request.patch(path, { data })).ok()).toBeTruthy();
    await apply({ aliases: ["新端编辑"], ...(mode === "org" ? { name: "另一端机构名" } : { name: "另一端人物名" }) });
    await page.getByRole("button", { name: mode === "org" ? "添加别名" : "添加曾用名", exact: true }).click();
    await page.getByRole("textbox", { name: mode === "org" ? "别名 2" : "曾用名 2", exact: true }).fill("   ");
    await other.fill(mode === "org" ? "3" : "本端新职务");
    const [updated] = await Promise.all([page.waitForResponse((r) => r.request().method() === "PATCH" && r.url().endsWith(path)), save.click()]);
    expect(updated.ok()).toBeTruthy();
    const changed = mode === "org" ? "admin_level" : "current_title";
    expect(updated.request().postDataJSON()).toEqual({
      [changed]: mode === "org" ? 3 : "本端新职务",
      expected: { [changed]: mode === "org" ? 0 : null },
    });
    await expect(alias).toHaveValue("新端编辑");
    expect((await updated.json()).name).toBe(mode === "org" ? "另一端机构名" : "另一端人物名");
    await apply({ aliases: ["再次由另一端编辑"] });
    await alias.fill("同字段冲突");
    await other.fill(mode === "org" ? "4" : "不应部分写入");
    const [conflict] = await Promise.all([page.waitForResponse((r) => r.request().method() === "PATCH" && r.url().endsWith(path)), save.click()]);
    expect(conflict.status()).toBe(409);
    const persisted = await (await page.request.get(path)).json();
    expect(mode === "org" ? persisted.admin_level : persisted.current_title).toBe(mode === "org" ? 3 : "本端新职务");
    await alias.fill("新端编辑");
    const [reverted] = await Promise.all([page.waitForResponse((r) => r.request().method() === "PATCH" && r.url().endsWith(path)), save.click()]);
    expect(reverted.ok()).toBeTruthy();
    expect((await reverted.json()).aliases).toEqual(["再次由另一端编辑"]);
  }
});
