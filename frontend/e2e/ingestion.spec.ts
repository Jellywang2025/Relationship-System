import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

const text = "贺澄仪，1971年8月生，青岚澄屿人。\n\n" +
  "2011年至2013年任澄屿市委办综合科科长；2013年5月至2016年9月任澄屿市委办副主任；" +
  "2016年9月至2020年4月任白岚县委书记；2020年4月至今任临杉市政府常务副市长。\n" +
  "2009年1月至2010年12月任澄屿档案局档案员。";

test.use({ viewport: { width: 1280, height: 1024 }, deviceScaleFactor: 2 });

test("从公开原文采集到同名档案增量核对并切到下一位", async ({ page, browser }) => {
  test.skip(Boolean(process.env.APP_E2E_BASE_URL), "需使用自带合成模型响应的隔离测试服务");
  test.setTimeout(90_000);
  await page.goto("/ingestion");
  await page.getByLabel("管理员账号").fill(process.env.APP_E2E_USERNAME ?? "");
  await page.getByLabel("密码", { exact: true }).fill(process.env.APP_E2E_PASSWORD ?? "");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "采集方式" })).toBeVisible();

  async function create(path: string, data: object) {
    const response = await page.request.post("/api/" + path, { data });
    expect(response.ok(), path + " " + response.status()).toBeTruthy();
    return (await response.json()).id as string;
  }

  const city = await create("orgs", { name: "青岚澄屿市", node_type: "region", region_level: "city" });
  const office = await create("orgs", { name: "澄屿市委办公室", node_type: "org", parent_id: city, region_id: city });
  const profile = await create("officials", {
    name: "贺澄仪", birth_ym: 197110, hometown_region_id: city, tags: ["继续核对"],
  });
  await create("officials/" + profile + "/notes", { content_md: "待核实两项地方志来源。" });
  await create("officials/" + profile + "/tenures", {
    title: "书记", raw_org_name: "白岚县委", start_ym: 201609, end_ym: 202004,
  });
  const settings = await page.request.patch("/api/settings", {
    data: { llm_base_url: "https://model.example.test/v1", llm_model: "offline-browser" },
  });
  expect(settings.ok()).toBeTruthy();

  await page.getByRole("button", { name: "直接粘贴文本 / 上传文件" }).click();
  await page.getByLabel("公开履历原文", { exact: true }).fill(text);
  await page.getByRole("button", { name: "加入采集队列" }).click();
  await expect(page.getByRole("heading", { name: /疑似重名/ })).toBeVisible({ timeout: 35_000 });
  await create("ingestion/tasks", { input_raw_text: "陆绮湉。" });
  await expect(page.getByRole("button", { name: "陆绮湉 · 待人工核对" })).toBeVisible({ timeout: 35_000 });

  const out = process.env.APP_E2E_SCREENSHOT_DIR;
  if (out) {
    await mkdir(out, { recursive: true });
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: join(out, "04-ingest-review.png"), animations: "disabled" });
    await page.screenshot({ path: join(out, "04-ingest-review-full.png"), fullPage: true, animations: "disabled" });
  }
  const phone = await browser.newPage({
    storageState: await page.context().storageState(),
    viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
  });
  try {
    await phone.goto(new URL("/ingestion", page.url()).href);
    await phone.getByRole("button", { name: "贺澄仪 · 待人工核对" }).click();
    await expect(phone.getByRole("heading", { name: /疑似重名/ })).toBeVisible();
    expect(await phone.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    const original = phone.getByText("查看只读原文");
    await expect(original.locator("..")).not.toHaveAttribute("open", "");
    if (out) await phone.screenshot({ path: join(out, "04-ingest-review-mobile.png"), animations: "disabled" });
  } finally {
    await phone.close();
  }

  await page.getByRole("button", { name: "添加履历段", exact: true }).click();
  const blankEditor = page.getByText("编辑 新增履历", { exact: true }).locator("..");
  await blankEditor.getByLabel("职务或学习内容", { exact: true }).fill("档案员");
  const addedEditor = page.getByText("编辑 档案员", { exact: true }).locator("..");
  await addedEditor.getByLabel("原始机构名", { exact: true }).fill("澄屿档案局");
  await addedEditor.getByLabel("开始年月", { exact: true }).fill("200901");
  await addedEditor.getByLabel("结束年月", { exact: true }).fill("201012");
  await addedEditor.getByLabel("人工级别", { exact: true }).fill("5");
  await page.getByRole("radio", { name: /合并至 贺澄仪/ }).check();
  await expect(addedEditor.getByLabel("人工级别", { exact: true })).toHaveValue("5");
  await addedEditor.getByLabel("原文摘录", { exact: true }).fill("2009年1月至2010年12月任澄屿档案局档案员。");
  await expect(page.getByRole("cell", { name: "无变动" })).toBeVisible();
  await page.getByRole("checkbox", { name: /更新出生年月/ }).check();
  await page.getByText("贺澄仪 · 编辑资料").click();
  await page.getByLabel("出生年月", { exact: true }).fill("197109");
  await expect(page.getByRole("checkbox", { name: /更新出生年月/ })).not.toBeChecked();
  const tenureEditor = page.getByText("逐条编辑履历", { exact: true });
  if (!await tenureEditor.locator("..").evaluate((element: HTMLDetailsElement) => element.open)) await tenureEditor.click();
  const roleEditor = page.getByText("编辑 综合科科长", { exact: true });
  await roleEditor.click();
  const rowEditor = roleEditor.locator("..");
  const dateApproval = rowEditor.getByRole("checkbox", { name: "已人工核对这段履历的日期与出处" });
  await dateApproval.check();
  const start = rowEditor.getByLabel("开始年月", { exact: true });
  await start.fill("2012");
  await expect(dateApproval).not.toBeChecked();
  const cdp = await page.context().newCDPSession(page);
  await start.selectText();
  await cdp.send("Input.imeSetComposition", { text: "２０１１", selectionStart: 4, selectionEnd: 4 });
  await cdp.send("Input.insertText", { text: "２０１１" });
  await expect(start).toHaveValue("2011");
  await expect(start).toBeFocused();
  await rowEditor.getByLabel("人工级别", { exact: true }).fill("5");
  await rowEditor.getByRole("combobox", { name: "任职角色", exact: true }).selectOption("dept_head");
  await expect(rowEditor.getByLabel("人工级别", { exact: true })).toHaveValue("5");
  await page.getByRole("button", { name: /采纳并记住别名 · 澄屿市委办公室/ }).first().click();
  await page.getByRole("button", { name: /确认入库 · 下一条 陆绮湉/ }).click();
  await expect(page.getByRole("button", { name: "陆绮湉 · 待人工核对" })).toHaveAttribute("aria-pressed", "true");
  const stored = await page.request.get("/api/officials/" + profile);
  const saved = await stored.json();
  expect(saved.tenures).toHaveLength(5);
  expect(saved.tenures.find((row: { title: string }) => row.title === "档案员").rank_level).toBe(5);
  expect(saved.tenures.find((row: { title: string }) => row.title === "综合科科长")).toMatchObject({
    rank_level: 5, start_ym: 201101, start_precision: "year",
  });
  expect(saved.birth_ym).toBe(197110);
  expect(saved.tenures.filter((row: { org_node_id: string }) => row.org_node_id === office)).toHaveLength(2);
  expect(saved.tags).toEqual(["继续核对"]);
  const notes = await page.request.get("/api/officials/" + profile + "/notes");
  expect((await notes.json()).items[0].content_md).toBe("待核实两项地方志来源。");
});

test("在手机核对原文画像并选定籍贯后入库", async ({ page }) => {
  test.skip(Boolean(process.env.APP_E2E_BASE_URL), "需使用自带合成模型响应的隔离测试服务");
  test.setTimeout(75_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/ingestion");
  await page.getByLabel("管理员账号").fill(process.env.APP_E2E_USERNAME ?? "");
  await page.getByLabel("密码", { exact: true }).fill(process.env.APP_E2E_PASSWORD ?? "");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "采集方式" })).toBeVisible();
  const settings = await page.request.patch("/api/settings", {
    data: { llm_base_url: "https://model.example.test/v1", llm_model: "offline-browser" },
  });
  expect(settings.ok()).toBeTruthy();
  const region = await page.request.post("/api/orgs", {
    data: { name: "合成桐屿县", node_type: "region", region_level: "county" },
  });
  expect(region.ok()).toBeTruthy();
  const home = (await region.json()).id as string;
  await page.getByRole("button", { name: "直接粘贴文本 / 上传文件" }).click();
  await page.getByLabel("公开履历原文", { exact: true }).fill("许汀遥，女，侗族，合成桐屿县人。" +
    "毕业于合成听澜大学档案学专业，获本科学历。2018年1月至2021年6月任合成晴岫市档案馆副馆长。");
  await page.getByRole("button", { name: "加入采集队列" }).click();
  await expect(page.getByRole("button", { name: "许汀遥 · 待人工核对" })).toBeVisible({ timeout: 35_000 });
  await page.getByText("许汀遥 · 编辑资料 · 籍贯待选择", { exact: true }).click({ timeout: 15_000 });
  await expect(page.getByLabel("性别", { exact: true })).toHaveValue("女");
  await expect(page.getByLabel("民族", { exact: true })).toHaveValue("侗族");
  await expect(page.getByLabel("原文籍贯", { exact: true })).toHaveValue("合成桐屿县");
  const hometown = page.getByRole("combobox", { name: "标准籍贯", exact: true });
  await expect(hometown).toHaveValue("");
  await hometown.selectOption(home);
  await page.getByText("教育经历 · 1 项", { exact: true }).click();
  await expect(page.getByLabel("院校", { exact: true })).toHaveValue("合成听澜大学");
  await expect(page.getByLabel("专业", { exact: true })).toHaveValue("档案学");
  await expect(page.getByLabel("学历", { exact: true })).toHaveValue("本科");
  await expect(page.getByRole("textbox", { name: "教育原文", exact: true }))
    .toHaveValue("毕业于合成听澜大学档案学专业，获本科学历");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  const out = process.env.APP_E2E_SCREENSHOT_DIR;
  if (out) {
    await mkdir(out, { recursive: true });
    await page.screenshot({ path: join(out, "04-public-portrait-mobile.png"), fullPage: true, animations: "disabled" });
  }
  await page.getByRole("button", { name: /确认入库/ }).click();
  await expect(page.getByRole("button", { name: "许汀遥 · 已入库" })).toBeVisible();
  const response = await page.request.get("/api/officials");
  expect(response.ok()).toBeTruthy();
  const person = (await response.json()).items.find((item: { name: string }) => item.name === "许汀遥");
  const profile = await page.request.get("/api/officials/" + person.id);
  expect(await profile.json()).toMatchObject({
    gender: "女", ethnicity: "侗族", hometown_region_id: home,
    education: [{ school: "合成听澜大学", major: "档案学", degree: "本科" }],
    tenures: [{ title: "副馆长" }],
  });
});
