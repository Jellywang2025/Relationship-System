import { expect, test, type CDPSession, type Locator, type Page } from "@playwright/test";

test.use({ viewport: { width: 1280, height: 1024 } });

async function signIn(page: Page, useIme = false) {
  await page.goto("/");
  const username = page.getByLabel("管理员账号");
  const account = process.env.APP_E2E_USERNAME ?? "";
  if (useIme) {
    const cdp = await page.context().newCDPSession(page);
    await commit(cdp, username, "yanjiuguanliyuan", account);
    await cdp.detach();
  } else await username.fill(account);
  await page.getByLabel("密码", { exact: true }).fill(process.env.APP_E2E_PASSWORD ?? "");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.getByRole("searchbox", { name: "全局搜索" })).toBeVisible();
}

async function compose(cdp: CDPSession, field: Locator, pinyin: string, replace = false) {
  if (replace) await field.selectText();
  else await field.focus();
  for (let length = 1; length <= pinyin.length; length++) {
    await cdp.send("Input.imeSetComposition", {
      text: pinyin.slice(0, length), selectionStart: length, selectionEnd: length,
    });
  }
}

async function commit(cdp: CDPSession, field: Locator, pinyin: string, text: string) {
  await compose(cdp, field, pinyin, true);
  await expect(field).toHaveValue(pinyin);
  await cdp.send("Input.insertText", { text });
  await expect(field).toHaveValue(text);
  await expect(field).toBeFocused();
}

for (const route of ["/", "/officials", "/orgs"]) {
  test(`${route} 全局搜索等待中文候选上屏`, async ({ page }) => {
    await signIn(page);
    if (route !== "/") await page.goto(route);
    const field = page.getByRole("searchbox", { name: "全局搜索" });
    const cdp = await page.context().newCDPSession(page);
    const queries: string[] = [];
    page.on("request", (request) => {
      const url = new URL(request.url());
      const query = url.searchParams.get("q");
      if (url.pathname === "/api/search" && query) queries.push(query);
    });

    await compose(cdp, field, "hecheng");
    await expect(field).toHaveValue("hecheng");
    // 超过现有检索防抖窗口，确认停下来选字时也不会查询拼音草稿。
    await page.waitForTimeout(350);
    expect.soft(queries).toEqual([]);
    expect.soft(new URL(page.url()).searchParams.get("q")).toBeNull();
    await expect(field).toBeFocused();

    await cdp.send("Input.insertText", { text: "贺澄" });
    await expect(field).toHaveValue("贺澄");
    await expect(field).toBeFocused();
    await expect.poll(() => queries).toEqual(["贺澄"]);
  });
}

test("标签和专题保留在组合输入框内，取消候选不会改变已生效的筛选", async ({ page }) => {
  await signIn(page);
  await page.getByText("筛选条件", { exact: true }).click();
  const cdp = await page.context().newCDPSession(page);
  const tag = page.getByRole("textbox", { name: "标签", exact: true });
  await compose(cdp, tag, "zhongdian");
  await expect(tag).toHaveValue("zhongdian");
  expect(new URL(page.url()).searchParams.get("tag")).toBeNull();
  await cdp.send("Input.insertText", { text: "重点" });
  await expect(tag).toHaveValue("重点");
  await expect.poll(() => new URL(page.url()).searchParams.get("tag")).toBe("重点");

  const topic = page.getByRole("textbox", { name: "专题", exact: true });
  await commit(cdp, topic, "danganzhuti", "档案专题");
  await topic.press("End");
  await compose(cdp, topic, "quxiao");
  await cdp.send("Input.imeSetComposition", { text: "", selectionStart: 0, selectionEnd: 0 });
  await expect(topic).toHaveValue("档案专题");
  await expect(topic).toBeFocused();
  expect(new URL(page.url()).searchParams.get("topic")).toBe("档案专题");
});

test("机构别名与人物筛选只在上屏后更新，设置可正常保存中文", async ({ page }) => {
  await signIn(page);
  const org = await page.request.post("/api/orgs", { data: {
    name: "合成芦湾档案馆", node_type: "org", aliases: ["芦湾馆"],
  } });
  expect(org.ok()).toBeTruthy();
  await page.getByRole("link", { name: "机构树治理" }).click();
  const cdp = await page.context().newCDPSession(page);
  const orgSearch = page.getByRole("searchbox", { name: "查找机构" });
  const branch = page.getByRole("button", { name: /合成芦湾档案馆/ });
  await expect(branch).toBeVisible();
  await compose(cdp, orgSearch, "luwanguan");
  await expect(branch).toBeVisible();
  await cdp.send("Input.insertText", { text: "芦湾馆" });
  await expect(orgSearch).toHaveValue("芦湾馆");
  await expect(orgSearch).toBeFocused();
  await branch.click();
  await expect(page.getByRole("heading", { name: "合成芦湾档案馆" })).toBeVisible();
  await page.getByRole("button", { name: "编辑属性" }).click();
  await commit(cdp, page.getByRole("textbox", { name: "标准名称" }), "luwandanganguan", "芦湾地方档案馆");
  await page.getByRole("button", { name: "保存机构" }).click();
  await expect(page.getByRole("heading", { name: "芦湾地方档案馆" })).toBeVisible();

  await page.getByRole("link", { name: "时光机" }).click();
  await page.getByText("按姓名筛选", { exact: true }).first().click();
  await commit(cdp, page.getByRole("searchbox", { name: "筛选起点人物" }), "shenming", "沈明");

  await page.getByRole("link", { name: "系统设置" }).click();
  const prompt = page.getByRole("textbox", { name: "抽取指令" });
  const previous = await prompt.inputValue();
  const model = page.getByRole("textbox", { name: "模型名称" });
  const previousModel = await model.inputValue();
  const save = page.getByRole("button", { name: "保存设置" });
  await compose(cdp, prompt, "anliejiangyao", true);
  await expect(save).toBeDisabled();
  await cdp.send("Input.insertText", { text: "按履历来源提取任职年月。" });
  await expect(prompt).toHaveValue("按履历来源提取任职年月。");
  await expect(prompt).toBeFocused();
  await commit(cdp, model, "hechengmoxing", "合成模型");
  await save.click();
  await expect(page.getByText("设置已保存")).toBeVisible();
  expect(await (await page.request.get("/api/settings")).json()).toMatchObject({
    extraction_prompt: "按履历来源提取任职年月。", llm_model: "合成模型",
  });
  await model.fill(previousModel);
  await prompt.fill(previous);
  await save.click();
  await expect(page.getByText("设置已保存")).toBeVisible();
});

test("图谱按中文姓名缩小中心人物下拉范围并可切换", async ({ page }) => {
  await signIn(page);
  const original = await page.request.post("/api/officials", { data: { name: "林和川" } });
  expect(original.ok()).toBeTruthy();
  const created = await page.request.post("/api/officials", { data: { name: "乔临桥" } });
  expect(created.ok()).toBeTruthy();
  const person: { id: string } = await created.json();
  await page.goto(`/graph?focus=${(await original.json()).id}`);
  const center = page.getByRole("combobox", { name: "中心人物" });
  await expect(center).toBeVisible();
  await page.getByText("按姓名筛选", { exact: true }).click({ timeout: 3000 });
  const cdp = await page.context().newCDPSession(page);
  await commit(cdp, page.getByRole("searchbox", { name: "筛选中心人物" }), "qiaolinqiao", "乔临桥");
  await expect.poll(() => center.locator("option").count()).toBeLessThanOrEqual(3);
  await center.selectOption(person.id);
  await expect(center).toHaveValue(person.id);
  await expect.poll(() => new URL(page.url()).searchParams.get("focus")).toBe(person.id);
});

test("采集队列首次收到入件时保留正在组合的批量名单，单人采集正常提交", async ({ page }) => {
  test.skip(Boolean(process.env.APP_E2E_BASE_URL), "会在隔离采集队列中创建任务");
  await signIn(page);
  await page.getByRole("link", { name: "线索核查" }).click();
  const cdp = await page.context().newCDPSession(page);
  const batch = page.getByRole("textbox", { name: "名单", exact: true });
  await expect(batch).toBeVisible();
  await commit(cdp, batch, "yulin", "余临");
  await page.getByRole("button", { name: "新建批次 / 粘贴名单" }).click();
  await expect(batch).toHaveValue("余临");
  await batch.press("End");
  await compose(cdp, batch, "wan");
  const incoming = await page.request.post("/api/ingestion/tasks", { data: { input_name: "并行进件" } });
  expect(incoming.status()).toBe(201);
  await expect(page.getByRole("button", { name: /^并行进件 ·/ })).toBeVisible();
  await expect(batch).toBeFocused();
  await expect(batch).toHaveValue("余临wan");
  await cdp.send("Input.insertText", { text: "湾" });
  await expect(batch).toHaveValue("余临湾");
  await page.keyboard.insertText("\n余临湾");
  await page.getByRole("button", { name: "预览去重名单" }).click();
  await expect(page.getByText("去重后 1 人")).toBeVisible();
  await page.getByRole("button", { name: "确认加入队列" }).click();
  await expect(page.getByRole("button", { name: /^余临湾 ·/ })).toBeVisible();

  await page.getByRole("button", { name: "单人姓名采集" }).click();
  await page.getByRole("button", { name: "新建批次 / 粘贴名单" }).click();
  await expect(batch).toBeVisible();
  await page.getByRole("button", { name: "单人姓名采集" }).click();
  await commit(cdp, page.getByRole("textbox", { name: "姓名", exact: true }), "luolinxi", "罗临溪");
  await page.getByRole("button", { name: "加入采集队列" }).click();
  await expect(page.getByRole("button", { name: /^罗临溪 ·/ })).toBeVisible();
});

test("桌面档案录入防止候选回车误提交，手机搜索与速记完整保存", async ({ page, browser }) => {
  await signIn(page, true);
  await page.getByRole("link", { name: "官员档案库" }).click();
  await page.getByRole("button", { name: "新建档案" }).click();
  const field = page.getByRole("textbox", { name: "姓名", exact: true });
  const cdp = await page.context().newCDPSession(page);
  const writes: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/api/officials") writes.push(request.url());
  });
  await compose(cdp, field, "shenmingyu");
  for (const type of ["rawKeyDown", "keyUp"] as const) {
    await cdp.send("Input.dispatchKeyEvent", { type, key: "Enter", code: "Enter", windowsVirtualKeyCode: 229 });
  }
  // Chrome DevTools 负责组合输入。额外覆盖旧版输入法只报告 229 并触发表单事件的情形。
  const legacyCandidateEnter = () => field.evaluate((element: HTMLInputElement) => {
    element.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 229, bubbles: true }));
    element.form?.requestSubmit();
  });
  await legacyCandidateEnter();
  await expect(field).toBeFocused();
  expect(writes).toHaveLength(0);
  await cdp.send("Input.insertText", { text: "沈明屿" });
  await expect(field).toHaveValue("沈明屿");
  await legacyCandidateEnter();
  await expect(field).toBeFocused();
  expect(writes).toHaveLength(0);
  await field.press("Enter");
  await expect(page.getByRole("heading", { name: "沈明屿", exact: true })).toBeVisible();
  expect(writes).toHaveLength(1);
  const profile = new URL(page.url()).pathname;

  await page.getByRole("button", { name: "编辑档案" }).click();
  await page.getByRole("button", { name: "添加曾用名" }).click();
  await commit(cdp, page.getByRole("textbox", { name: "曾用名 1" }), "shenmingyuan", "沈明远");
  await page.getByRole("button", { name: "保存画像" }).click();
  await expect(page.getByText("已保存", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "履历", exact: true }).click();
  await page.getByText("新增履历", { exact: true }).click();
  await commit(cdp, page.getByRole("textbox", { name: "职务或学习内容" }), "ziliaoyuan", "资料员");
  await commit(cdp, page.getByRole("textbox", { name: "原文摘录" }), "renziliaoyuan", "任资料员。");
  await page.getByRole("button", { name: "添加履历", exact: true }).click();
  await expect(page.getByText("资料员", { exact: true })).toBeVisible();

  const mobile = await browser.newContext({ storageState: await page.context().storageState(),
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  try {
    const phone = await mobile.newPage();
    await phone.goto(new URL("/", page.url()).href);
    const mobileCdp = await mobile.newCDPSession(phone);
    const search = phone.getByRole("searchbox", { name: "全局搜索" });
    await commit(mobileCdp, search, "shenmingyuan", "沈明远");
    await phone.getByRole("region", { name: "全局搜索结果" }).getByRole("link", { name: "沈明屿" }).click();
    await commit(mobileCdp, phone.getByRole("textbox", { name: "记一笔" }), "xuyaofuhenianfen", "需要复核年份");
    await phone.getByRole("button", { name: "保存笔记" }).click();
    await expect(phone.getByText("已记一笔")).toBeVisible();
    expect(await (await phone.request.get(`/api${profile}/notes`)).json()).toMatchObject({
      items: [{ content_md: "需要复核年份" }],
    });
    expect(await phone.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  } finally {
    await mobile.close();
  }
});

test("核对台在姓名选字时不查重，日期可在全角数字上屏后校验", async ({ page }) => {
  test.skip(Boolean(process.env.APP_E2E_BASE_URL), "需使用自带合成模型响应的隔离测试服务");
  test.setTimeout(75_000);
  await signIn(page);
  const settings = await page.request.patch("/api/settings", { data: {
    llm_base_url: "https://model.example.test/v1", llm_model: "offline-browser",
  } });
  expect(settings.ok()).toBeTruthy();
  await page.getByRole("link", { name: "线索核查" }).click();
  await page.getByRole("button", { name: "直接粘贴文本 / 上传文件" }).click();
  await page.getByRole("textbox", { name: "公开履历原文", exact: true }).fill("顾清沅。");
  await page.getByRole("button", { name: "加入采集队列" }).click();
  await expect(page.getByRole("button", { name: "顾清沅 · 待人工核对" })).toBeVisible({ timeout: 35_000 });
  await page.getByText("顾清沅 · 编辑资料", { exact: true }).click({ timeout: 15_000 });
  const cdp = await page.context().newCDPSession(page);
  const name = page.getByRole("textbox", { name: "人物姓名" });
  const checks: string[] = [];
  page.on("request", (request) => {
    const candidate = new URL(request.url()).searchParams.get("candidate_name");
    if (candidate) checks.push(candidate);
  });
  await compose(cdp, name, "guqingyuan", true);
  await expect(name).toHaveValue("guqingyuan");
  await page.waitForTimeout(350);
  expect.soft(checks).toEqual([]);
  await cdp.send("Input.insertText", { text: "顾清源" });
  await expect(name).toHaveValue("顾清源");
  await expect(name).toBeFocused();
  await expect.poll(() => checks).toEqual(["顾清源"]);

  const birth = page.getByRole("textbox", { name: "出生年月" });
  await compose(cdp, birth, "１９７１０８");
  await expect(birth).toHaveValue("１９７１０８");
  await cdp.send("Input.insertText", { text: "１９７１０８" });
  await expect(birth).toHaveValue("197108");
  await expect(birth).toBeFocused();
  await page.getByRole("button", { name: "添加履历段" }).click();
  await commit(cdp, page.getByRole("textbox", { name: "职务或学习内容" }), "danganyuan", "档案员");
  await commit(cdp, page.getByRole("textbox", { name: "原始机构名" }), "danganguan", "档案馆");
  await commit(cdp, page.getByRole("textbox", { name: "原文摘录" }), "rendanganyuan", "任档案员。");
  await page.getByRole("button", { name: "跳过此条" }).click();
  await expect(page.getByRole("button", { name: "顾清沅 · 已跳过" })).toBeVisible();
});
