/* V7.3.2 patch2 - 实机 probe 报告 / 选择器校准回归测试（Node 原生，无第三方依赖）
 *
 * 锁定两件事：
 *   1) 写进 confirmed 的每个选择器都必须在真实账号 probe 报告里有证据（附录 B：禁止盲猜）；
 *      v2 岗位页报告确认了 container / item，其余 joblist 字段仍必须保持 confirmed 为空。
 *   2) 依据 probe 结构改造的 INBOX_SCAN 能正确读出 会话 ID / 姓名 / 应聘职位 / 时间，
 *      且全程只读（resume_text 为空、不点击、不赋值）。
 *   3) probe v3 报告必须带 属性 / 子节点 / iframe 深层样本 / readyState / 命中统计，
 *      主世界兜底函数同样产出 v3 字段。
 *   （岗位页 iframe 采集链路另见 tests/test_joblist_iframe.js）
 *
 * 用法：node tests/test_probe_selectors.js
 */
"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.join(__dirname, "..");
const EXT = path.join(ROOT, "extension");
const FIX = path.join(__dirname, "fixtures");
const A = JSON.parse(fs.readFileSync(path.join(FIX, "probe-joblist-v1.json"), "utf8"));
const B = JSON.parse(fs.readFileSync(path.join(FIX, "probe-inbox-v1.json"), "utf8"));

const selectorsSrc = fs.readFileSync(path.join(EXT, "config", "selectors.js"), "utf8");
const jobsSrc = fs.readFileSync(path.join(EXT, "content", "jobs_inbox.js"), "utf8");
const popupSrc = fs.readFileSync(path.join(EXT, "popup.js"), "utf8");
const manifest = JSON.parse(fs.readFileSync(path.join(EXT, "manifest.json"), "utf8"));

let passed = 0, failed = 0;
function test(name, fn) {
  try { fn(); console.log("  [OK]   " + name); passed++; }
  catch (e) { console.log("  [FAIL] " + name + " → " + e.message); failed++; }
}
function classes(probe) {
  const s = {};
  probe.candidates.forEach(function (c) { s[String(c.className || "")] = true; });
  return s;
}
function hasClass(probe, cls) {
  return probe.candidates.some(function (c) {
    return String(c.className || "").split(/\s+/).indexOf(cls) >= 0;
  });
}

/* ---------------- 最小 DOM 桩 ---------------- */

function makeNode(o) {
  o = o || {};
  const n = {
    tagName: o.tagName || "DIV",
    id: o.id || "",
    name: o.name || "",
    className: o.className || "",
    innerText: o.innerText || "",
    textContent: o.textContent !== undefined ? o.textContent : (o.innerText || ""),
    children: o.children || [],
    _attrs: o.attrs || {},
    _map: o.map || {},
    style: {},
    getAttribute: function (k) {
      return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null;
    },
    querySelectorAll: function (sel) {
      const key = String(sel).trim();
      return this._map[key] || [];
    },
    querySelector: function (sel) { return this.querySelectorAll(sel)[0] || null; }
  };
  n.children.forEach(function (c) { c.parentNode = n; });
  return n;
}

/* 用 probe B 的真实文本 / id 构造 3 条会话，验证解析链路 */
const sampleTops = B.candidates.filter(function (c) { return c.className === "geek-item-top"; });
const sampleItems = B.candidates.filter(function (c) { return c.className === "geek-item"; });

function buildEnv(opts) {
  opts = opts || {};
  const count = opts.count || 3;
  const items = [], tops = [], wraps = [];
  const docMap = {};
  const listeners = [];

  for (let i = 0; i < count; i++) {
    const topData = sampleTops[i];
    const itemData = sampleItems[i];
    const parts = String(topData.text).split(" ");
    const nameText = parts[0];
    const jobText = parts.slice(1).join(" ");
    const top = makeNode({ tagName: "SPAN", className: "geek-item-top", innerText: topData.text });
    const nameNode = makeNode({ tagName: "SPAN", className: "geek-name", innerText: nameText });
    const jobNode = makeNode({ tagName: "SPAN", className: "job-name", innerText: jobText });
    top.children = [nameNode, jobNode];
    top.childCount = 2;
    tops.push(top);

    const mid = makeNode({ tagName: "DIV", className: "geek-item-mid", innerText: itemData.text });
    const badge = makeNode({ tagName: "SPAN", className: "badge-count", innerText: "1" });
    const imap = {
      ".geek-item-top": [top],
      ".geek-item-top > *:first-child": [nameNode],
      ".geek-item-top > *:last-child": [jobNode],
      ".badge-count": i === 0 ? [badge] : []
    };
    const item = makeNode({
      tagName: "DIV",
      className: "geek-item",
      id: itemData.id,
      innerText: itemData.text,
      children: [top, mid],
      map: imap
    });
    item.childCount = 2;
    items.push(item);
    const wrap = makeNode({ tagName: "DIV", className: "geek-item-wrap", children: [item] });
    wraps.push(wrap);
  }

  const container = makeNode({
    tagName: "DIV", className: "user-list b-scroll-stable", children: wraps
  });
  const tab = makeNode({ tagName: "DIV", className: "tab-item active is-plain", innerText: "沟通" });
  const body = makeNode({ tagName: "BODY", innerText: "沟通 全部职位 新招呼 " + "列表内容 ".repeat(30) });

  /* v3 会按多个选择器扫同一个 iframe 并按节点引用去重；桩必须返回同一对象 */
  const iframeJobNode = makeNode({
    tagName: "LI", className: "job-list-item", innerText: "测试职位 _ 惠州 8-10K"
  });
  const iframeDoc = {
    querySelectorAll: function (sel) {
      if (String(sel).indexOf("[class*='job']") >= 0 || String(sel).indexOf(".geek-item") >= 0) {
        return [iframeJobNode];
      }
      return [];
    }
  };
  const iframe = makeNode({
    tagName: "IFRAME", id: "jobFrame", name: "jobFrame",
    attrs: { src: "https://www.zhipin.com/web/frame/job/list" }
  });
  iframe.contentDocument = opts.noIframe ? null : iframeDoc;

  docMap[".geek-item"] = items;
  docMap[".geek-item-wrap"] = wraps;
  docMap[".geek-item-top"] = tops;
  docMap[".user-list.b-scroll-stable"] = [container];
  docMap[".user-list"] = [container];
  docMap[".tab-item"] = [tab];
  docMap[".aisort-header-tabs"] = [makeNode({ tagName: "DIV", className: "aisort-header-tabs", innerText: "沟通" })];
  docMap[".badge-count"] = [makeNode({ tagName: "SPAN", className: "badge-count", innerText: "1" })];
  docMap["iframe,frame"] = opts.noIframe ? [] : [iframe];
  docMap["iframe"] = opts.noIframe ? [] : [iframe];

  const document = {
    title: "BOSS直聘",
    readyState: "complete",
    body: body,
    getElementById: function () { return null; },
    createElement: function (tag) { return makeNode({ tagName: String(tag).toUpperCase() }); },
    querySelectorAll: function (sel) { return docMap[String(sel).trim()] || []; },
    querySelector: function (sel) { return this.querySelectorAll(sel)[0] || null; }
  };

  const sandbox = {
    console: console,
    document: document,
    location: {
      href: "https://www.zhipin.com/web/chat/index",
      pathname: "/web/chat/index",
      hostname: "www.zhipin.com",
      protocol: "https:"
    },
    chrome: { runtime: { onMessage: { addListener: function (fn) { listeners.push(fn); } } } },
    AI732_GUARD: {
      state: function () { return { test_mode: 1, allow_resume_read: 0, stopped: false, reason: "" }; },
      diagnostics: function () { return { stopped: false, verdict: { stop: false, hits: [], warnings: [] } }; }
    }
  };
  sandbox.window = sandbox;
  sandbox.top = sandbox;
  sandbox.frames = opts.noIframe ? [] : [{}];
  const ctx = vm.createContext(sandbox);
  vm.runInContext(selectorsSrc, ctx, { filename: "selectors.js" });
  vm.runInContext(jobsSrc, ctx, { filename: "jobs_inbox.js" });
  return {
    sandbox: sandbox,
    S: sandbox.AI732_SELECTORS,
    dispatch: function (msg) {
      let answered = false, result = null;
      listeners.forEach(function (fn) {
        fn(msg, {}, function (r) { if (!answered) { answered = true; result = r; } });
      });
      return { answered: answered, result: result };
    }
  };
}

console.log("V7.3.2 实机探测报告 / 选择器校准回归测试（patch2）");
console.log("=".repeat(58));

/* ---------------- 1. 报告本身的可信度 ---------------- */
test("1.1 两份报告来自真实账号且扩展为 0.9.1，路径与页类型匹配", function () {
  assert.strictEqual(A.extension_version, "0.9.1");
  assert.strictEqual(B.extension_version, "0.9.1");
  assert.strictEqual(A.page, "joblist");
  assert.strictEqual(B.page, "inbox");
  assert.strictEqual(A.pathname, "/web/chat/job/list");
  assert.strictEqual(B.pathname, "/web/chat/index");
});

test("1.2 patch1 实机生效：已登录页静态「验证码」命中但不急停、报告可导出", function () {
  assert.strictEqual(A.guard.stopped, false);
  assert.strictEqual(B.guard.stopped, false);
  assert.strictEqual(A.guard.test_mode, 1);
  assert.strictEqual(A.guard.allow_resume_read, 0);
  assert.strictEqual(A.risk_diagnostics.verdict.stop, false);
  assert.strictEqual(A.risk_diagnostics.verdict.warnings[0].matched, "验证码");
  assert.strictEqual(A.risk_diagnostics.verdict.warnings[0].dialog, false);
  assert.strictEqual(B.risk_diagnostics.verdict.hits.length, 0);
});

test("1.3 v1 探测器上限 120 导致 B 报告截断，岗位页 A 只有 5 个角标", function () {
  assert.strictEqual(B.candidates.length, 120, "B 报告应恰好触到 v1 的 max=120");
  assert.strictEqual(A.candidates.length, 5);
  assert.ok(A.candidates.every(function (c) {
    return String(c.className).indexOf("badge-count") === 0;
  }), "岗位页除角标外没有任何职位 DOM");
});

test("1.4 A 报告正文含旧 V6.0 插件面板文字（需提示用户停用旧扩展）", function () {
  assert.ok(String(A.risk_diagnostics.verdict.warnings[0].text).indexOf("AI招聘助手 V6.0") >= 0);
});

test("1.5 B 报告含 16 个职位筛选 li（13 在招 + 3 已关闭，仅职位名，无 ID / JD）", function () {
  const jobs = B.candidates.filter(function (c) {
    return c.tag === "li" && String(c.text).indexOf(" _ ") >= 0;
  });
  assert.strictEqual(jobs.length, 16);
  assert.strictEqual(jobs.filter(function (c) { return c.text.indexOf("关闭") >= 0; }).length, 3);
});

/* ---------------- 2. 证据链：confirmed 必须来自报告 ---------------- */
test("2.1 已确认的会话页类名都能在 B 报告里找到", function () {
  [".geek-item", ".geek-item-wrap", ".geek-item-top", ".user-list",
    "b-scroll-stable", ".aisort-header-tabs", ".tab-item"].forEach(function (cls) {
    assert.ok(hasClass(B, cls.replace(/^\./, "")), "B 报告缺少 " + cls);
  });
  assert.ok(hasClass(A, "badge-count"), "A 报告缺少 .badge-count 证据");
});

test("2.2 .geek-item-top 均为 2 个子节点 → 结构性姓名/职位选择器成立", function () {
  const tops = B.candidates.filter(function (c) { return c.className === "geek-item-top"; });
  assert.ok(tops.length >= 30);
  assert.ok(tops.every(function (c) { return c.childCount === 2; }));
  assert.ok(tops.every(function (c) { return String(c.text).indexOf(" ") > 0; }));
});

test("2.3 .geek-item 的 id 形如 _数字-0 → readId 规则成立", function () {
  const items = B.candidates.filter(function (c) { return c.className === "geek-item"; });
  assert.ok(items.length >= 30);
  assert.ok(items.every(function (c) { return /^_\d+-\d+$/.test(c.id); }));
});

test("2.4 selectors.js 中只有证据支持的字段有 confirmed", function () {
  const env = buildEnv({ noIframe: true });
  const S = env.S;
  /* vm 沙箱里的数组与当前 realm 原型不同，用 JSON 比较内容 */
  function eqArray(actual, expected) {
    assert.strictEqual(JSON.stringify(Array.prototype.slice.call(actual)), JSON.stringify(expected));
  }
  eqArray(S.joblist.pathnames.confirmed, ["/web/chat/job/list"]);
  /* patch3：v2 岗位页报告确认职位列表在同源 iframe 内，容器与职位项已有证据 */
  eqArray(S.joblist.container.confirmed, ["ul.job-list-content", ".job-list-content"]);
  eqArray(S.joblist.item.confirmed, ["ul.job-list-content > li.job-item-container",
    "li.job-item-container", ".job-item-container"]);
  eqArray(S.inbox.pathnames.confirmed, ["/web/chat/index"]);
  eqArray(S.inbox.conversation_item.confirmed, [".geek-item"]);
  eqArray(S.inbox.header.confirmed, [".geek-item-top"]);
  eqArray(S.inbox.unread_dot.confirmed, [".badge-count"]);
  ["boss_job_id_attr", "title", "salary_text", "city", "status", "detail_link",
    "jd_raw", "responsibility", "requirement", "expand_all"].forEach(function (k) {
    assert.strictEqual(S.joblist[k].confirmed.length, 0,
      "岗位页 " + k + " 没有实机证据，不得写 confirmed");
  });
});

test("2.5 manifest 0.9.3、注入顺序与 all_frames 保持安全默认", function () {
  assert.strictEqual(manifest.version, "0.9.3");
  const groups = manifest.content_scripts;
  assert.ok(groups[0].js.indexOf("config/risk_core.js") < groups[0].js.indexOf("content/guard.js"));
  assert.strictEqual(groups[0].run_at, "document_start");
  assert.ok(groups[1].js.indexOf("config/selectors.js") < groups[1].js.indexOf("content/jobs_inbox.js"));
  assert.strictEqual(groups[1].run_at, "document_idle");
  assert.strictEqual(groups[1].all_frames, false, "采集脚本不应默认注入所有 frame");
});

/* ---------------- 3. INBOX_SCAN 解析链路 ---------------- */
test("3.1 INBOX_SCAN 识别为 inbox 并读出 3 条会话（只读）", function () {
  const env = buildEnv({ noIframe: true });
  const r = env.dispatch({ type: "INBOX_SCAN" });
  assert.strictEqual(r.answered, true);
  assert.strictEqual(r.result.ok, true, r.result.error);
  assert.strictEqual(r.result.page, "inbox");
  assert.strictEqual(r.result.items.length, 3);
});

test("3.2 会话 ID 取自真实 DOM id（去前导下划线）", function () {
  const env = buildEnv({ noIframe: true });
  const items = env.dispatch({ type: "INBOX_SCAN" }).result.items;
  assert.strictEqual(items[0].boss_id, String(sampleItems[0].id).replace(/^_/, ""));
  assert.ok(items.every(function (x) { return /^\d+-\d+$/.test(x.boss_id); }));
});

test("3.3 姓名与应聘职位从 geek-item-top 正确拆分", function () {
  const env = buildEnv({ noIframe: true });
  const items = env.dispatch({ type: "INBOX_SCAN" }).result.items;
  for (let i = 0; i < items.length; i++) {
    const parts = String(sampleTops[i].text).split(" ");
    assert.strictEqual(items[i].name, parts[0]);
    assert.strictEqual(items[i].applied_job, parts.slice(1).join(" "));
  }
});

test("3.4 时间兜底取自列表 HH:MM 且在 warnings 中明示来源", function () {
  const env = buildEnv({ noIframe: true });
  const r = env.dispatch({ type: "INBOX_SCAN" }).result;
  assert.ok(r.items.every(function (x) { return /^\d{1,2}:\d{2}$/.test(x.delivered_at); }));
  assert.ok(r.warnings.some(function (w) { return w.indexOf("取自会话列表时间戳") >= 0; }));
});

test("3.5 未读角标、D12 在线简历不读、零发送状态保持", function () {
  const env = buildEnv({ noIframe: true });
  const r = env.dispatch({ type: "INBOX_SCAN" }).result;
  assert.strictEqual(r.items[0].unread, true);
  assert.strictEqual(r.items[1].unread, false);
  assert.ok(r.items.every(function (x) { return x.resume_text === "" && !x.has_resume_card; }));
  assert.ok(r.warnings.some(function (w) { return w.indexOf("allow_resume_read=0") >= 0; }));
});

test("3.6 joblist 页未确认职位项时只读降级，不产生任何岗位", function () {
  const env = buildEnv({ noIframe: true });
  env.sandbox.location.pathname = "/web/chat/job/list";
  const r = env.dispatch({ type: "JOBS_SCAN" });
  assert.strictEqual(r.result.ok, true);
  assert.strictEqual(r.result.page, "joblist");
  assert.strictEqual(r.result.postings.length, 0);
  assert.ok(r.result.warnings.some(function (w) { return w.indexOf("probe 报告") >= 0; }));
});

/* ---------------- 4. probe v2 报告 ---------------- */
test("4.1 PROBE_EXPORT 产出 v3 字段与选择器校准清单", function () {
  const env = buildEnv({});
  const r = env.dispatch({ type: "PROBE_EXPORT" }).result;
  assert.strictEqual(r.probe_version, 3);
  assert.strictEqual(r.extension_version, "0.9.3");
  assert.strictEqual(r.page, "inbox");
  assert.ok(r.selector_calibration.inbox.indexOf("conversation_item") >= 0);
  assert.ok(r.selector_calibration.inbox.indexOf("header") >= 0);
  assert.strictEqual(r.selector_calibration.joblist.length, 3,
    "岗位页应确认 pathnames / container / item 三项");
  assert.ok(r.guard && r.guard.stopped === false);
});

test("4.2 v3 报告带属性、子节点、readyState、命中统计", function () {
  const env = buildEnv({});
  const r = env.dispatch({ type: "PROBE_EXPORT" }).result;
  assert.ok(r.candidates.length > 0);
  assert.ok(Array.isArray(r.candidates[0].attrs));
  assert.ok(Array.isArray(r.candidates[0].children));
  assert.strictEqual(r.doc.readyState, "complete");
  assert.ok(r.doc.body_text_length > 0);
  assert.ok(!Object.prototype.hasOwnProperty.call(r.doc, "body_text_sample"),
    "v2 报告不得写入正文样本（可能含候选人姓名 / 消息）");
  assert.ok(typeof r.doc.body_element_count === "number");
  assert.ok(r.counts.total_matched >= r.candidates.length);
  assert.strictEqual(r.counts.max, 240);
  assert.ok(r.candidates.every(function (c) { return c.text.length <= 60; }));
});

test("4.3 v3 报告能发现同源 iframe 内的职位节点，样本带子节点", function () {
  const env = buildEnv({});
  const r = env.dispatch({ type: "PROBE_EXPORT" }).result;
  assert.strictEqual(r.frame.frames.length, 1);
  const f = r.frame.frames[0];
  assert.strictEqual(f.same_origin, true);
  assert.strictEqual(f.inner_nodes, 1);
  assert.ok(String(f.src).indexOf("zhipin.com") >= 0);
  assert.ok(f.sample[0].text.indexOf("测试职位") >= 0);
  assert.ok(Array.isArray(f.sample[0].children), "v3 iframe 样本必须带 children");
  assert.strictEqual(r.frame_detail.sample_limit, 20);
  assert.strictEqual(r.frame_detail.with_children, true);
  assert.ok(r.frame_detail.selectors.indexOf("li.job-item-container") >= 0);
});

test("4.4 popup 主世界兜底探测同样产出 v3 字段（脱离扩展环境可执行）", function () {
  const start = popupSrc.indexOf("function wbMainWorldProbe()");
  const next = popupSrc.indexOf("function wbFallbackProbe()", start);
  assert.ok(start > 0 && next > start);
  const fnSrc = popupSrc.slice(start, next).trim();
  const node = makeNode({ className: "geek-item", innerText: "候选人A" });
  const sandbox = {
    location: { href: "https://www.zhipin.com/web/chat/index", pathname: "/web/chat/index" },
    document: {
      title: "BOSS直聘",
      readyState: "complete",
      body: { innerText: "沟通 列表" },
      getElementById: function () { return null; },
      querySelectorAll: function (sel) { return /geek-item/.test(String(sel)) ? [node] : []; }
    }
  };
  sandbox.window = sandbox;
  const ctx = vm.createContext(sandbox);
  const r = vm.runInContext("(" + fnSrc + ")()", ctx);
  assert.strictEqual(r.probe_version, 3);
  assert.strictEqual(r.frame_detail.sample_limit, 20);
  assert.strictEqual(r.source, "main-world-fallback");
  assert.ok(r.candidates.length > 0);
  assert.ok(Array.isArray(r.candidates[0].attrs));
  assert.ok(Array.isArray(r.candidates[0].children));
  assert.ok(r.warnings.length > 0);
  assert.ok(r.candidates[0].text.length <= 60);
  assert.ok(!Object.prototype.hasOwnProperty.call(r.doc, "body_text_sample"));
});

test("4.5 导出文件名带 v3，便于与旧报告区分", function () {
  assert.ok(popupSrc.indexOf('"probe-v3-" + ts + ".json"') > 0);
});

console.log("=".repeat(58));
console.log("结果：" + passed + " 通过 / " + failed + " 失败（共 " + (passed + failed) + " 项）");
if (failed > 0) process.exit(1);
