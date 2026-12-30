import { expect, test, type Page } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import { downloadBackup, followupText, inspectBackup, noOverflow, restoreBackup, sampleText, screenshot, tap } from "./explorationEvidence";

test.use({ viewport: { width: 1280, height: 1024 }, deviceScaleFactor: 2, actionTimeout: 8500 });

async function signIn(page: Page) {
  await page.getByLabel("管理员账号").fill(process.env.APP_E2E_USERNAME ?? "");
  await page.getByLabel("密码", { exact: true }).fill(process.env.APP_E2E_PASSWORD ?? "");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.getByRole("main").getByLabel("全局搜索")).toBeVisible();
}

async function create(page: Page, path: string, data: object) {
  const response = await page.request.post("/api/" + path, { data });
  expect(response.status(), path).toBe(201);
  return (await response.json()).id as string;
}

async function read(page: Page, path: string) {
  const response = await page.request.get("/api/" + path);
  expect(response.status(), path).toBe(200);
  return response.json();
}

test.afterEach(async ({ page }, info) => {
  const initial = info.outputPath("initial.sqlite");
  if (process.env.APP_E2E_BASE_URL || info.status === info.expectedStatus || !existsSync(initial)) return;
  await page.goto("/settings/backup");
  const login = page.getByRole("heading", { name: "登录脉络" });
  await expect(login.or(page.getByRole("heading", { name: "从备份恢复" }))).toBeVisible();
  if (await login.isVisible()) await signIn(page);
  await restoreBackup(page, initial);
});

test("同库探索 · 桌面泳道、图谱、路径与手机研判及恢复", async ({ page, browser }, info) => {
  test.skip(Boolean(process.env.APP_E2E_BASE_URL), "本用例会恢复整库，只允许自带合成响应的隔离服务。");
  test.setTimeout(process.env.APP_E2E_SCALE === "1" ? 600_000 : 150_000);
  await page.goto("/");
  await signIn(page);
  await read(page, "relations/summary");
  await page.goto("/settings/backup");
  const empty = await downloadBackup(page, info, "initial");
  const province = await create(page, "orgs", { name: "栖云省", node_type: "region", region_level: "province" });
  const city = await create(page, "orgs", { name: "洛汀市", node_type: "region", region_level: "city", parent_id: province });
  const destination = await create(page, "orgs", { name: "临浦市", node_type: "region", region_level: "city", parent_id: province });
  const office = await create(page, "orgs", {
    name: "洛汀市委办公室", node_type: "org", parent_id: city, region_id: city,
    org_category: "hub_office", aliases: ["市党务办公室"], lineage_group_id: "洛汀市委办公机构沿革",
  });
  await create(page, "orgs", {
    name: "原洛汀市委秘书处", node_type: "org", parent_id: city, region_id: city,
    lineage_group_id: "洛汀市委办公机构沿革",
  });
  const oldCommittee = await create(page, "orgs", { name: "洛汀市委", node_type: "org", parent_id: city, region_id: city });
  const nextCommittee = await create(page, "orgs", {
    name: "临浦市委常委会", node_type: "leadership_body", parent_id: destination, region_id: destination,
  });
  const a = await create(page, "officials", {
    name: "周谨宁", gender: "女", birth_ym: 197108, hometown_region_id: city,
    current_title: "临浦市委常委、秘书长", current_status: "active", tags: ["重点跟踪", "办公厅出身"],
  });
  const b = await create(page, "officials", {
    name: "林向衡", gender: "男", birth_ym: 196504,
    current_title: "临浦市委书记", current_status: "active", tags: ["重点跟踪"],
  });
  const c = await create(page, "officials", {
    name: "杜文舒", gender: "女", birth_ym: 196811,
    current_title: "栖云省档案馆原馆长", current_status: "retired", tags: ["重点跟踪"],
  });
  const d = await create(page, "officials", {
    name: "沈怀舟", gender: "男", birth_ym: 197202,
    current_title: "洛汀市委办公室副主任", current_status: "active", tags: ["重点跟踪"],
  });
  await create(page, "orgs", { name: "白沙县委", node_type: "org", parent_id: city, region_id: city });
  await create(page, "orgs", { name: "临浦市政府", node_type: "org", parent_id: destination, region_id: destination });
  const archive = await create(page, "orgs", { name: "栖云省档案馆", node_type: "org", parent_id: province, region_id: province });
  const quote = "2014年4月至2017年6月任洛汀市委办公室副主任兼秘书。";
  const source = await create(page, `officials/${a}/sources`, { raw_text: quote, source_type: "manual_paste", source_note: "干部任免资料摘录" });
  async function tenure(id: string, orgId: string, title: string, start: number, end: number, rank: number, role?: string, evidence?: object) {
    await create(page, `officials/${id}/tenures`, {
      org_node_id: orgId, title, start_ym: start, end_ym: end, rank_level: rank, ...(role ? { role_type: role } : {}), ...evidence,
    });
  }
  await tenure(a, office, "市委办公室副主任兼秘书", 201404, 201706, 4, "secretary",
    { source_doc_id: source, source_quote: quote });
  await tenure(b, oldCommittee, "市委书记", 201401, 201805, 7, "top_leader");
  await tenure(b, nextCommittee, "市委书记", 201806, 202110, 7, "top_leader");
  await tenure(a, nextCommittee, "市委常委、秘书长", 201905, 202208, 6, "committee_member");
  await tenure(d, office, "市委办公室副主任", 201501, 201612, 4, "hub_staff");
  await tenure(c, archive, "馆长", 199501, 200112, 6, "top_leader");
  await tenure(c, archive, "兼任编研处主任", 199501, 200112, 4, "dept_head", { is_concurrent: true });
  await create(page, "manual-relations", {
    official_a_id: b, official_b_id: c, relation_type: "colleague_team", status: "confirmed", direction: "undirected",
  });
  expect((await page.request.patch("/api/settings", { data: {
    llm_base_url: "https://model.example.test/v1", llm_model: "archive-extractor", llm_api_key: randomBytes(24).toString("base64url"),
  } })).ok()).toBeTruthy();

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "重点跟踪官员" })).toBeVisible();
  await expect(page.getByRole("region", { name: "高分强关联线索" }).getByText(/周谨宁 ↔ 林向衡|林向衡 ↔ 周谨宁/)).toBeVisible();
  await page.goto(`/officials/${a}`);
  await expect(page.getByRole("heading", { name: "周谨宁", level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "双人并排履历泳道时间轴" })).toBeVisible({ timeout: 3000 });
  await expect(page.getByText("间隔 11 个月", { exact: true }).filter({ visible: true }).first()).toBeVisible();
  await expect(page.getByRole("region", { name: "双人履历比较" }).getByText(/重合 39 个月/).first()).toBeVisible();
  const transfer = page.getByRole("region", { name: "双人履历比较" }).getByRole("list", { name: "异地跟随调动" });
  await expect.soft(transfer.getByText("林向衡先调任", { exact: true })).toBeVisible({ timeout: 1600 });
  await expect.soft(transfer.getByText("栖云省 / 洛汀市 / 洛汀市委 → 栖云省 / 临浦市 / 临浦市委常委会", { exact: true }))
    .toBeVisible({ timeout: 1600 });
  const related = page.getByRole("region", { name: "关联人物" });
  await related.getByRole("link", { name: /沈怀舟/ }).click();
  await expect(page.getByRole("heading", { name: "周谨宁 ↔ 沈怀舟" })).toBeVisible();
  await expect(page.getByText("间隔 11 个月", { exact: true }).filter({ visible: true })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "双人履历比较" }).getByText(/重合 24 个月/).first()).toBeVisible();
  await related.getByRole("link", { name: /林向衡/ }).click();
  await screenshot(page, "02-profile-timeline");
  await page.getByText("周谨宁的履历出处", { exact: true }).first().click();
  await page.getByRole("link", { name: "查看原始资料" }).first().click();
  await expect(page).toHaveURL(new RegExp(`view=sources#source-${source}$`));
  await expect(page.locator("#source-" + source).getByText(quote, { exact: true })).toBeVisible();

  await page.goto("/graph?" + new URLSearchParams({ focus: a, compare: b }));
  await page.getByRole("button", { name: "2 跳扩展" }).click();
  const canvas = page.getByRole("img", { name: "关系网络画布" });
  const proof = page.getByRole("complementary", { name: "关系证据" });
  await expect(canvas).toHaveAttribute("aria-busy", "false");
  const picker = page.getByText("按人物对查看证据", { exact: true });
  async function openPicker() {
    if (!(await picker.evaluate((element) => (element.parentElement as HTMLDetailsElement).open))) await picker.click();
  }
  await openPicker();
  await page.getByRole("button", { name: /杜文舒 ↔ 林向衡|林向衡 ↔ 杜文舒/ }).click();
  await expect(proof.getByText("已确认", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "1 跳直连" }).click();
  await expect(canvas).toHaveAttribute("aria-busy", "false");
  await openPicker();
  await page.getByRole("button", { name: /周谨宁 ↔ 沈怀舟|沈怀舟 ↔ 周谨宁/ }).click();
  const network = await read(page, `graph?focus_id=${a}&depth=1&max_tier=1`);
  const box = (await canvas.boundingBox())!;
  expect(network.nodes).toHaveLength(3);
  const first = network.edges[0];
  const angle = [first.official_a_id, first.official_b_id].includes(b) ? -2.42 : -.37;
  const radius = Math.min(box.width / 2 - 29, box.height / 2 - 48) * .88;
  const position = (fraction: number) => ({
    x: box.width / 2 + Math.cos(angle) * radius * fraction,
    y: box.height / 2 + Math.sin(angle) * radius * fraction,
  });
  await canvas.click({ position: position(.45) });
  await expect(proof.getByRole("heading", { name: "周谨宁 ↔ 林向衡" })).toBeVisible();
  await canvas.click({ position: position(1) });
  const center = page.getByRole("combobox", { name: "中心人物" });
  await expect(center).toHaveValue(b);
  await center.selectOption(a);
  await page.getByRole("button", { name: "2 跳扩展" }).click();
  await expect(canvas).toHaveAttribute("aria-busy", "false");
  await openPicker();
  await page.getByRole("button", { name: /周谨宁 ↔ 林向衡|林向衡 ↔ 周谨宁/ }).click();
  await picker.click();
  await canvas.scrollIntoViewIfNeeded();
  const viewport = (await canvas.boundingBox())!;
  const beforeZoom = await canvas.screenshot();
  await page.mouse.move(viewport.x + viewport.width / 2, viewport.y + viewport.height / 2);
  await page.mouse.wheel(0, -180);
  await expect.poll(async () => !(await canvas.screenshot()).equals(beforeZoom)).toBe(true);
  const beforePan = await canvas.screenshot();
  await page.mouse.move(viewport.x + 24, viewport.y + viewport.height / 2);
  await page.mouse.down();
  // G6 5.1.1 只在按住超过 100 ms 后识别拖拽手势。
  await new Promise((resolve) => setTimeout(resolve, 125));
  await page.mouse.move(viewport.x + 72, viewport.y + viewport.height / 2 + 32, { steps: 5 });
  await page.mouse.up();
  await expect.poll(async () => !(await canvas.screenshot()).equals(beforePan)).toBe(true);
  await page.getByRole("button", { name: "重置布局" }).click();
  await expect(canvas).toHaveAttribute("aria-busy", "false");
  await screenshot(page, "03-graph");
  const start = page.getByRole("slider", { name: /起始年份/ });
  const end = page.getByRole("slider", { name: /结束年份/ });
  await start.scrollIntoViewIfNeeded();
  const slider = (await start.boundingBox())!;
  await page.mouse.move(slider.x + 7, slider.y + slider.height / 2);
  await page.mouse.down();
  await page.mouse.move(slider.x + slider.width - 1, slider.y + slider.height / 2, { steps: 8 });
  await page.mouse.up();
  await expect(start).toHaveValue(await end.inputValue());
  await expect(page.getByText(/有效连线 0 条 · 人物 1 人/)).toBeVisible();
  await expect(page.getByText("当前范围没有可查看的连线。")).toBeVisible();
  await page.getByRole("button", { name: "重置为全时段" }).click();
  await expect(proof.getByRole("link", { name: "并排时间轴对比" })).toBeVisible();
  await proof.getByRole("link", { name: "并排时间轴对比" }).click();
  await expect(page.getByRole("heading", { name: "周谨宁 ↔ 林向衡" })).toBeVisible();

  await page.goto("/timeline");
  await page.getByLabel("机构或行政区划").selectOption(city);
  await page.getByLabel("包含下辖机构").check();
  await page.getByLabel("起始年月").fill("2015-01");
  await page.getByLabel("结束年月").fill("2017-12");
  await page.getByRole("button", { name: "查询任职" }).click();
  await expect(page.getByRole("heading", { name: "3 位任职人员" })).toBeVisible();
  const snapshotCheck = page.getByRole("checkbox", { name: "将周谨宁加入对比" }).locator("..");
  for (const width of [390, 761, 768]) {
    await page.setViewportSize({ width, height: 1024 });
    const hitArea = await snapshotCheck.boundingBox();
    expect.soft(hitArea?.height, `时光机勾选高度 ${width}px`).toBeGreaterThanOrEqual(44);
    expect.soft(hitArea?.width, `时光机勾选宽度 ${width}px`).toBeGreaterThanOrEqual(44);
    await snapshotCheck.click({ position: { x: 5, y: 5 } });
    await expect(snapshotCheck.getByRole("checkbox")).toBeChecked();
    await snapshotCheck.click({ position: { x: 5, y: 5 } });
  }
  await page.setViewportSize({ width: 1280, height: 1024 });
  await expect(page.getByText(/2015.01–2017.06 · 30个月/)).toBeVisible();
  const minimumRank = page.getByRole("combobox", { name: /最低在岗职级|至少一段任职达到/ });
  await minimumRank.selectOption("7");
  await expect(page.getByRole("heading", { name: "1 位任职人员" })).toBeVisible();
  await expect.soft(page.getByRole("combobox", { name: "至少一段任职达到", exact: true })).toBeVisible({ timeout: 1600 });
  await expect.soft(page.getByText(/切片内全部任职 36 个月/)).toBeVisible({ timeout: 1600 });
  await minimumRank.selectOption("0");
  await page.getByRole("combobox", { name: "起点人物", exact: true }).selectOption(a);
  await page.getByRole("combobox", { name: "终点人物", exact: true }).selectOption(c);
  await page.getByRole("button", { name: "查找最短路径" }).click();
  await expect(page.getByRole("heading", { name: "路径 1 · 2 跳" })).toBeVisible();
  await page.getByText("第 1 跳证据 · 周谨宁 ↔ 林向衡").click();
  await expect(page.getByText("间隔 11 个月", { exact: true })).toBeVisible();
  const secondProof = page.getByText("第 2 跳证据 · 林向衡 ↔ 杜文舒");
  await secondProof.click();
  await expect(secondProof.locator("..").getByText("已确认 · 搭班子", { exact: true })).toBeVisible();
  await screenshot(page, "05-timemachine-path");
  const nextContact = await create(page, "officials", { name: "何循远" });
  await create(page, "manual-relations", {
    official_a_id: c, official_b_id: nextContact, relation_type: "colleague_team", status: "confirmed", direction: "undirected",
  });
  await page.goto("/timeline");
  await page.getByRole("combobox", { name: "起点人物", exact: true }).selectOption(a);
  await page.getByRole("combobox", { name: "终点人物", exact: true }).selectOption(nextContact);
  await page.getByLabel("最大跳数").selectOption("2");
  await page.getByRole("button", { name: "查找最短路径" }).click();
  await expect(page.getByText("此范围内没有可用的关系路径。")).toBeVisible();
  await page.getByLabel("最大跳数").selectOption("3");
  await page.getByRole("button", { name: "查找最短路径" }).click();
  await expect(page.getByRole("heading", { name: "路径 1 · 3 跳" })).toBeVisible();
  const thirdProof = page.getByText("第 3 跳证据 · 杜文舒 ↔ 何循远");
  await thirdProof.click();
  await expect(thirdProof.locator("..").getByText("已确认 · 搭班子", { exact: true })).toBeVisible();
  await page.goto("/orgs");
  await page.getByRole("button", { name: /洛汀市委办公室/ }).click();
  await expect(page.getByText("市党务办公室", { exact: true }).filter({ visible: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "关联任职记录" })).toBeVisible();
  await expect(page.getByText("洛汀市委办公机构沿革", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "原洛汀市委秘书处", exact: true })).toBeVisible();
  await screenshot(page, "06-org-tree");
  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "账号安全与全库备份" })).toBeVisible();
  const key = page.getByLabel("API Key");
  await expect(key).toHaveAttribute("placeholder", "已保存");
  await expect(key).toHaveAttribute("type", "password");
  await expect(key).toHaveValue("");
  const rankTemplate = page.getByLabel("行政级别参考");
  const defaultTemplate = await rankTemplate.inputValue();
  expect(JSON.parse(defaultTemplate).description.length).toBeGreaterThan(0);
  await rankTemplate.fill("{}");
  await page.getByRole("button", { name: "保存设置" }).click();
  await expect(page.getByText("设置已保存", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "恢复默认", exact: true }).click();
  await expect(rankTemplate).toHaveValue(defaultTemplate);
  await screenshot(page, "07-settings-backup");

  const phone = await browser.newPage({
    viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
  });
  phone.setDefaultTimeout(8500);
  const note = "核对两次调动的任免时间，并保留办公室原文。";
  try {
    await phone.goto(new URL("/", page.url()).href);
    await signIn(phone);
    await noOverflow(phone);
    const compareShortcut = phone.getByRole("region", { name: "高分强关联线索" }).getByRole("link", { name: "时间轴核验" }).first();
    await expect(compareShortcut).toBeVisible();
    expect.soft((await compareShortcut.boundingBox())?.height).toBeGreaterThanOrEqual(44);
    const searchStart = performance.now();
    await phone.getByLabel("全局搜索").fill("周谨宁");
    await tap(phone.getByRole("region", { name: "全局搜索结果" }).getByRole("link", { name: "周谨宁" }));
    const mobileClues = phone.getByRole("region", { name: "关联人物" });
    await expect(mobileClues.getByText("Tier 1 强关联", { exact: true }).filter({ visible: true }).first()).toBeVisible();
    await expect(mobileClues.getByText("间隔 11 个月", { exact: true }).filter({ visible: true }).first()).toBeVisible();
    await expect(mobileClues.getByRole("button", { name: "确认关系", exact: true })).toBeInViewport();
    const elapsed = performance.now() - searchStart;
    await info.attach("手机检索至强关联证据", { body: JSON.stringify({ clicks: 1, ms: elapsed }), contentType: "application/json" });
    expect(elapsed).toBeLessThanOrEqual(5000);
    await noOverflow(phone);
    await screenshot(phone, "08-mobile-quick");
    await phone.getByLabel("记一笔", { exact: true }).fill(note);
    await tap(phone.getByRole("button", { name: "保存笔记" }));
    await expect(phone.getByText("已记一笔")).toBeVisible();
    await tap(phone.getByRole("link", { name: "粘贴", exact: true }));
    await phone.getByLabel("公开履历原文", { exact: true }).fill(sampleText);
    await tap(phone.getByRole("button", { name: "加入采集队列" }));
    await expect(phone.getByRole("button", { name: "周谨宁 · 待人工核对" })).toBeVisible({ timeout: 12000 });
    await noOverflow(phone);
    const origin = new URL("/", page.url());
    const routes = [
      ["/officials", phone.getByRole("region", { name: "检索结果" })],
      ["/orgs", phone.getByRole("region", { name: "标准机构与行政区划" })],
      ["/timeline", phone.getByLabel("机构或行政区划")],
      ["/graph?focus=" + a, phone.getByRole("img", { name: "关系网络画布" })],
      ["/settings", phone.getByRole("heading", { name: "履历解析模型" })],
      ["/settings/security", phone.getByRole("heading", { name: "账号安全", exact: true })],
      ["/settings/backup", phone.getByRole("heading", { name: "从备份恢复" })],
    ] as const;
    for (const [route, ready] of routes) {
      await phone.goto(new URL(route, origin).href);
      await expect(ready).toBeVisible();
      await noOverflow(phone);
      if (route === "/timeline") {
        await phone.getByLabel("机构或行政区划").selectOption(city);
        await phone.getByLabel("包含下辖机构").check();
        await phone.getByLabel("起始年月").fill("2015-01");
        await phone.getByLabel("结束年月").fill("2017-12");
        await tap(phone.getByRole("button", { name: "查询任职" }));
        await expect(phone.getByRole("heading", { name: "3 位任职人员" })).toBeVisible();
        await screenshot(phone, "05-timemachine-mobile");
      }
    }
    await page.goto("/");
    await expect(page.getByText("待人工核对队列", { exact: true }).locator("..").getByText("1", { exact: true })).toBeVisible();
    await screenshot(page, "01-home");
    await page.goto(`/officials/${a}?view=research`);
    await expect(page.getByRole("paragraph").filter({ hasText: note })).toBeVisible();
    await page.goto("/ingestion");
    await expect(page.getByRole("heading", { name: "疑似重名，请选择档案" })).toBeVisible();
    await page.getByRole("radio", { name: /合并至 周谨宁/ }).check();
    await expect(page.getByRole("heading", { name: "履历预览" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "日期核对", exact: true })).toHaveCount(1);
    await screenshot(page, "04-ingest-review");
    await page.getByRole("button", { name: /采纳并记住别名 · 洛汀市委办公室/ }).click();
    await page.getByRole("button", { name: "确认入库", exact: true }).click();
    const receipt = page.getByRole("complementary", { name: "入库回执" });
    await expect(receipt.getByText("周谨宁已入库")).toBeVisible();
    await expect(receipt.getByText(/当前强关联线索 [1-9][0-9]* 条/)).toBeVisible();
    const count = Number(await receipt.locator("strong").textContent());
    const chronicle = await create(page, "orgs", { name: "栖云省地方志馆", node_type: "org", parent_id: province, region_id: province });
    const colleague = await create(page, "officials", { name: "方景舟", current_title: "栖云省地方志馆馆员" });
    await tenure(colleague, chronicle, "馆员", 199801, 199912, 3, "staff");
    await page.getByRole("button", { name: "直接粘贴文本 / 上传文件" }).click();
    await page.getByLabel("公开履历原文", { exact: true }).fill(followupText);
    await page.getByRole("button", { name: "加入采集队列" }).click();
    await expect(page.getByRole("button", { name: "周谨宁 · 待人工核对" })).toHaveAttribute("aria-pressed", "true", { timeout: 12000 });
    await page.getByRole("radio", { name: /合并至 周谨宁/ }).check();
    await page.getByRole("button", { name: "确认入库", exact: true }).click();
    await expect(page.getByRole("button", { name: "周谨宁 · 待人工核对" })).toHaveCount(0);
    await expect.soft(receipt.locator("strong")).toHaveText(String(count + 1), { timeout: 1600 });
    await receipt.getByRole("link", { name: "查看档案与证据" }).click();
    await expect(page.getByRole("heading", { name: "周谨宁", level: 1 })).toBeVisible();
    await page.goto(`/graph?focus=${a}&compare=${d}`);
    await expect(proof.getByRole("heading", { name: "周谨宁 ↔ 沈怀舟" })).toBeVisible();
    await proof.getByRole("button", { name: "确认关系" }).click();
    await expect(proof.getByText("已确认", { exact: true })).toBeVisible();
    page.once("dialog", (dialog) => dialog.accept());
    await proof.getByRole("button", { name: "排除误报" }).click();
    await expect(proof.getByRole("heading", { name: "周谨宁 ↔ 沈怀舟" })).toHaveCount(0);
    await page.goto(`/officials/${a}`);
    await expect(related.getByRole("link", { name: /林向衡/ })).toBeVisible();
    await expect(related.getByRole("link", { name: /沈怀舟/ })).toHaveCount(0);

    const oldDept = await create(page, "orgs", {
      name: "组织部", node_type: "org", region_id: city, parent_id: province, org_category: "org_dept",
    });
    const nextDept = await create(page, "orgs", {
      name: "组织部", node_type: "org", region_id: destination, parent_id: province, org_category: "org_dept",
    });
    const lead = await create(page, "officials", { name: "简宁舟" });
    const peer = await create(page, "officials", { name: "温以澜" });
    await tenure(lead, oldDept, "部长", 200801, 201012, 7, "top_leader");
    await tenure(lead, nextDept, "部长", 201101, 201312, 7, "top_leader");
    await tenure(peer, oldDept, "副部长", 200801, 201012, 5, "deputy_leader");
    await tenure(peer, nextDept, "副部长", 201101, 201312, 5, "deputy_leader");
    await page.goto(`/officials/${lead}?compare=${peer}`);
    const sameMonth = page.getByRole("region", { name: "双人履历比较" }).getByRole("list", { name: "异地跟随调动" });
    await expect(sameMonth).toBeVisible();
    await expect.soft(sameMonth.getByText("同月调任，月内先后待核实", { exact: true })).toBeVisible({ timeout: 1600 });
    await expect.soft(sameMonth.getByText(/先调任|随后调入/)).toHaveCount(0, { timeout: 1600 });
    await expect.soft(sameMonth.getByText("栖云省 / 洛汀市 / 组织部 → 栖云省 / 临浦市 / 组织部", { exact: true }))
      .toHaveCount(2, { timeout: 1600 });

    const before = {
      evidence: await read(page, `officials/${a}/relations`),
      paths: await read(page, `paths?from_id=${a}&to_id=${c}`),
      facts: await read(page, `officials/${a}`),
      sources: await read(page, `officials/${a}/sources`),
      notes: await read(page, `officials/${a}/notes`),
    };
    expect(before.evidence.items.length).toBeGreaterThan(0);
    expect(before.paths.paths[0].edges).toHaveLength(2);
    expect(before.sources.items.map((item: { raw_text: string }) => item.raw_text)).toContain(sampleText);
    expect(before.notes.items[0].content_md).toBe(note);
    await page.goto("/settings/backup");
    const saved = await downloadBackup(page, info, "exploration");
    const full = inspectBackup(saved);
    for (const [table, rows] of Object.entries(full)) expect(rows.count, table).toBeGreaterThan(0);
    await restoreBackup(page, empty);
    await expect.poll(async () => (await phone.request.get("/api/auth/me")).status()).toBe(401);
    await signIn(page);
    expect((await read(page, "officials")).items.some((item: { id: string }) => item.id === a)).toBe(false);
    await page.goto("/settings/backup");
    const cleared = await downloadBackup(page, info, "cleared");
    expect(inspectBackup(cleared)).toEqual(inspectBackup(empty));
    await restoreBackup(page, saved);
    await signIn(page);
    expect(await read(page, `officials/${a}`)).toEqual(before.facts);
    expect(await read(page, `officials/${a}/sources`)).toEqual(before.sources);
    expect(await read(page, `officials/${a}/notes`)).toEqual(before.notes);
    expect(await read(page, `officials/${a}/relations`)).toEqual(before.evidence);
    expect(await read(page, `paths?from_id=${a}&to_id=${c}`)).toEqual(before.paths);
    await page.goto("/settings/backup");
    expect(inspectBackup(await downloadBackup(page, info, "restored"))).toEqual(full);

    const taskId = await test.step("队列第 101 条并发进件时保留正在核对的任务和焦点", async () => {
      await create(page, "ingestion/tasks", { input_raw_text: "顾清沅。" });
      await create(page, "ingestion/tasks", { input_raw_text: "用于验证手工核对的合成原文。" });
      await create(page, "ingestion/tasks", { input_raw_text: followupText });
      const skipId = await create(page, "ingestion/tasks", { input_raw_text: "陆绮湉。" });
      await page.goto("/ingestion");
      const selected = page.getByRole("button", { name: "顾清沅 · 待人工核对" });
      const failed = page.getByRole("button", { name: "履历原文 · 处理失败", exact: true });
      await expect(selected).toBeVisible({ timeout: 35_000 });
      await expect(failed).toBeVisible({ timeout: 35_000 });
      await expect(page.getByRole("button", { name: "陆绮湉 · 待人工核对", exact: true })).toBeVisible({ timeout: 35_000 });
      await selected.click();
      await page.getByText("顾清沅 · 编辑资料", { exact: true }).click();
      const name = page.getByRole("textbox", { name: "人物姓名", exact: true });
      await name.fill("顾清源");
      const names = Array.from({ length: 96 }, (_, index) => `跨页来件${index + 1}`).join("\n");
      await create(page, "ingestion/batches", { names });
      await expect(selected).toBeVisible();
      await create(page, "ingestion/tasks", { input_name: "最后到达的来件" });
      await expect(page.getByRole("button", { name: /^最后到达的来件 ·/ })).toBeVisible();
      await expect(selected).toHaveCount(0);
      await expect(name).toHaveValue("顾清源");
      await expect(name).toBeFocused();
      await page.getByRole("button", { name: "下一页", exact: true }).click();
      await expect(selected).toHaveAttribute("aria-pressed", "true");
      await expect(name).toHaveValue("顾清源");

      await page.getByRole("button", { name: "上一页", exact: true }).click();
      await failed.click();
      await page.getByRole("button", { name: "手工核对入库", exact: true }).click();
      await name.fill("手工核对草稿");
      await create(page, "ingestion/tasks", { input_name: "接续入件" });
      await expect(page.getByRole("button", { name: /^接续入件 ·/ })).toBeVisible();
      await expect(failed).toHaveCount(0);
      await expect(name).toHaveValue("手工核对草稿");
      await expect(name).toBeFocused();
      await page.getByRole("button", { name: "下一页", exact: true }).click();
      await expect(failed).toHaveAttribute("aria-pressed", "true");
      await expect(name).toHaveValue("手工核对草稿");
      await failed.click();
      await expect(name).toHaveValue("手工核对草稿");
      return skipId;
    });

    await test.step("过期的跳过响应不改变翻页后的选中任务", async () => {
      await page.getByRole("button", { name: "上一页", exact: true }).click();
      await expect(page.getByRole("button", { name: "周谨宁 · 待人工核对", exact: true })).toBeVisible({ timeout: 35_000 });
      await page.getByRole("button", { name: "陆绮湉 · 待人工核对", exact: true }).click({ timeout: 35_000 });
      const latest = page.getByRole("button", { name: "顾清沅 · 待人工核对", exact: true });
      const skipPath = `/api/ingestion/tasks/${taskId}/skip`;
      // 控制真实请求到达页面的先后，保留浏览器原有会话和服务端写入。
      const gates = await page.evaluateHandle((skip) => {
        const original = window.fetch;
        let releasePage = () => {};
        let releaseSkip = () => {};
        let pageRequested = false;
        let pageStatus: number | undefined;
        let skipStatus: number | undefined;
        const pageGate = new Promise<void>((resolve) => { releasePage = resolve; });
        const skipGate = new Promise<void>((resolve) => { releaseSkip = resolve; });
        window.fetch = async (input, init) => {
          const url = new URL(input instanceof Request ? input.url : String(input), location.href);
          const nextPage = url.pathname === "/api/ingestion/tasks" && url.searchParams.get("offset") === "100";
          const holdNextPage = nextPage && !pageRequested;
          if (nextPage && pageRequested) await skipGate;
          if (holdNextPage) pageRequested = true;
          const response = await original.call(window, input, init);
          if (holdNextPage) {
            pageStatus = response.status;
            await pageGate;
          }
          if (url.pathname === skip) {
            skipStatus = response.status;
            await skipGate;
          }
          return response;
        };
        return {
          releasePage, releaseSkip,
          pageStatus: () => pageStatus, skipStatus: () => skipStatus,
          restore: () => { window.fetch = original; },
        };
      }, skipPath);
      try {
        await page.getByRole("button", { name: "下一页", exact: true }).click();
        // 跳过会改变跨页排序。先拿到跳过前的分页快照，再暂扣两条响应。
        await expect.poll(() => gates.evaluate((pending) => pending.pageStatus())).toBe(200);
        await page.getByRole("button", { name: "跳过此条", exact: true }).click();
        await expect.poll(() => gates.evaluate((pending) => pending.skipStatus())).toBe(200);
        expect(await read(page, `ingestion/tasks/${taskId}`)).toMatchObject({ id: taskId, status: "skipped" });
        await gates.evaluate((pending) => pending.releasePage());
        await expect(latest).toHaveAttribute("aria-pressed", "true");
        await gates.evaluate((pending) => pending.releaseSkip());
        await expect(page.getByRole("button", { name: "上一页", exact: true })).toBeEnabled();
        await expect(latest).toHaveAttribute("aria-pressed", "true");
      } finally {
        await gates.evaluate((pending) => { pending.releasePage(); pending.releaseSkip(); pending.restore(); });
        await gates.dispose();
      }
    });

    await restoreBackup(page, empty);
  } finally {
    await phone.close();
  }
});
