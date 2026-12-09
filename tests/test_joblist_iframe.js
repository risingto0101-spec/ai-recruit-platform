/* V7.3.2 patch3 - 岗位页同源 iframe 采集回归测试（Node 原生，无第三方依赖）
 *
 * 证据：tests/fixtures/probe-joblist-v2.json（真实账号 /web/chat/job/list，扩展 0.9.2 导出）。
 * 该报告确认职位列表不在顶层 document，而在同源 iframe /web/frame/job_v2/list 内：
 *   ul.job-list-content（20 项） > li.job-item-container（childCount=2）
 *
 * 锁定：
 *   1) 报告证据链：iframe 存在、同源、含职位容器与职位项；顶层无职位项；
 *   2) AI732_PARSE_JOB / AI732_DERIVE_JOB_ID 是确定性纯函数，规则显式可复现；
 *   3) JOBS_SCAN 能只读遍历 document + 同源 iframe，产出可同步职位，
 *      派生 ID 稳定、字段来源逐条标注、零点击零发送；
 *   4) 沟通页职位筛选下拉 li.job-item 不得混入岗位同步；跨域 iframe 不得抛异常；
 *   5) 急停时采集被拦，但 PROBE_EXPORT 仍可导出（patch1 死锁不复发）。
 *
 * 用法：node tests/test_joblist_iframe.js
 */
"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.join(__dirname, "..");
const EXT = path.join(ROOT, "extension");
const C = JSON.parse(fs.readFileSync(
  path.join(__dirname, "fixtures", "probe-joblist-v2.json"), "utf8"));

const selectorsSrc = fs.readFileSync(path.join(EXT, "config", "selectors.js"), "utf8");
const jobsSrc = fs.readFileSync(path.join(EXT, "content", "jobs_inbox.js"), "utf8");

let passed = 0, failed = 0;
function test(name, fn) {
  try { fn(); console.log("  [OK]   " + name); passed++; }
  catch (e) { console.log("  [FAIL] " + name + " → " + e.message); failed++; }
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
    textContent: o.innerText || "",
    children: o.children || [],
    _attrs: o.attrs || {},
    _map: o.map || {},
    style: {},
    getAttribute: function (k) {
      return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null;
    },
    querySelectorAll: function (sel) { return this._map[String(sel).trim()] || []; },
    querySelector: function (sel) { return this.querySelectorAll(sel)[0] || null; }
  };
  return n;
}

/* 用真实 C 报告里的职位文本做第一条，其余构造不同职位名，验证去重与稳定 ID */
const REAL_TEXT = "人力行政副经理 竞 惠州 10年以上 本科 16-22K·13薪 全职 304 看过我 142 沟通过 7 感兴趣 开放";
const SAMPLE_TEXTS = [
  REAL_TEXT,
  "物料平衡监控员 竞 惠州 1-3年 大专 6-7K 全职 12 看过我 3 沟通过 开放",
  "TD专员（人才发展） 竞 惠州 3-5年 本科 8-10K 全职 20 看过我 5 沟通过 开放中",
  "软件工程师 深圳 3-5年 本科 20-30K 全职 88 看过我 30 沟通过 开放",
  "行政专员 惠州 经验不限 学历不限 面议 全职 0 看过我 0 沟通过 已关闭"
];

function buildEnv(opts) {
  opts = opts || {};
  const listeners = [];
  const liNodes = [];
  const jobMap = {};

  for (let i = 0; i < SAMPLE_TEXTS.length; i++) {
    const li = makeNode({ tagName: "LI", className: "job-item-container", innerText: SAMPLE_TEXTS[i] });
    liNodes.push(li);
  }
  /* 报告里 ul.job-list-content 有 20 个子项，这里补足到 20 条验证批量遍历 */
  for (let i = SAMPLE_TEXTS.length; i < 20; i++) {
    liNodes.push(makeNode({
      tagName: "LI", className: "job-item-container",
      innerText: "测试岗位" + i + " 惠州 1-3年 本科 5-8K 开放"
    }));
  }
  const ul = makeNode({ tagName: "UL", className: "job-list-content", children: liNodes });
  jobMap["ul.job-list-content > li.job-item-container"] = liNodes;
  jobMap["li.job-item-container"] = liNodes;
  jobMap[".job-item-container"] = liNodes;
  jobMap["ul.job-list-content"] = [ul];
  jobMap[".job-list-content"] = [ul];
  const jobDoc = {
    readyState: "complete",
    body: { innerText: "全部 开放中 待开放 审核未通过 已关闭" },
    querySelectorAll: function (sel) { return jobMap[String(sel).trim()] || []; },
    querySelector: function (sel) { return this.querySelectorAll(sel)[0] || null; }
  };

  /* 沟通页职位筛选下拉：li.job-item，绝不能被当成职位管理列表项 */
  const recMap = {
    ".job-item": [makeNode({ tagName: "LI", className: "job-item curr", innerText: "人力行政副经理 _ 惠州 16-22K" })],
    "ul.job-list": [makeNode({ tagName: "UL", className: "job-list", innerText: "职位筛选" })]
  };
  const recDoc = {
    querySelectorAll: function (sel) { return recMap[String(sel).trim()] || []; },
    querySelector: function (sel) { return this.querySelectorAll(sel)[0] || null; }
  };

  const jobFrame = makeNode({
    tagName: "IFRAME", name: "jobListFrame",
    attrs: { src: "/web/frame/job_v2/list?jobversion=11734" }
  });
  jobFrame.contentDocument = opts.noJobFrame ? null : jobDoc;
  const recFrame = makeNode({
    tagName: "IFRAME", name: "recommendFrame",
    attrs: { src: "/web/frame/recommend/?jobid=null&status=null" }
  });
  recFrame.contentDocument = recDoc;
  const crossFrame = makeNode({ tagName: "IFRAME", name: "cross", attrs: { src: "https://other.example/x" } });
  Object.defineProperty(crossFrame, "contentDocument", {
    get: function () { throw new Error("cross-origin"); }
  });

  const docMap = {
    "iframe,frame": opts.noFrames ? [] : [jobFrame, recFrame, crossFrame],
    iframe: opts.noFrames ? [] : [jobFrame, recFrame, crossFrame]
  };
  /* 沟通页顶层可能有职位筛选下拉（父容器 class 含 job-list）；
     泛化 candidates 曾会把 inbox 误判成 joblist */
  if (opts.fakeJobList) {
    const fake = makeNode({ tagName: "UL", className: "job-list", innerText: "职位筛选" });
    docMap[".job-list"] = [fake];
    docMap["[class*='job-list']"] = [fake];
  }
  if (opts.inboxLike) {
    docMap[".geek-item"] = [makeNode({
      tagName: "DIV", className: "geek-item", id: "_123-0", innerText: "张三 岗位A 10:30"
    })];
  }
  const body = makeNode({ tagName: "BODY", innerText: "职位管理 推荐牛人 搜索 沟通" });
  const document = {
    title: "BOSS直聘",
    readyState: "complete",
    body: body,
    getElementById: function () { return null; },
    createElement: function (tag) { return makeNode({ tagName: String(tag).toUpperCase() }); },
    querySelectorAll: function (sel) { return docMap[String(sel).trim()] || []; },
    querySelector: function (sel) { return this.querySelectorAll(sel)[0] || null; }
  };

  let stopped = !!opts.stopped;
  const pathname = opts.pathname || "/web/chat/job/list";
  const sandbox = {
    console: console,
    document: document,
    location: {
      href: "https://www.zhipin.com" + pathname,
      pathname: pathname,
      hostname: "www.zhipin.com",
      protocol: "https:"
    },
    chrome: { runtime: { onMessage: { addListener: function (fn) { listeners.push(fn); } } } },
    AI732_GUARD: {
      state: function () {
        return { test_mode: 1, allow_resume_read: 0, stopped: stopped, reason: stopped ? "test" : "" };
      },
      diagnostics: function () {
        return { stopped: stopped, verdict: { stop: false, hits: [], warnings: [] } };
      }
    }
  };
  sandbox.window = sandbox;
  sandbox.top = sandbox;
  sandbox.frames = opts.noFrames ? [] : [{}, {}, {}];
  const ctx = vm.createContext(sandbox);
  vm.runInContext(selectorsSrc, ctx, { filename: "selectors.js" });
  vm.runInContext(jobsSrc, ctx, { filename: "jobs_inbox.js" });
  return {
    sandbox: sandbox,
    S: sandbox.AI732_SELECTORS,
    setStopped: function (v) { stopped = !!v; },
    dispatch: function (msg) {
      let answered = false, result = null;
      listeners.forEach(function (fn) {
        fn(msg, {}, function (r) { if (!answered) { answered = true; result = r; } });
      });
      return { answered: answered, result: result };
    }
  };
}

console.log("V7.3.2 岗位页同源 iframe 采集回归测试（patch3）");
console.log("=".repeat(58));

/* ---------------- 1. 报告证据链 ---------------- */
test("1.1 C 报告是真实账号岗位页 v2 / 扩展 0.9.2，且未急停、可导出", function () {
  assert.strictEqual(C.probe_version, 2);
  assert.strictEqual(C.extension_version, "0.9.2");
  assert.strictEqual(C.pathname, "/web/chat/job/list");
  assert.strictEqual(C.page, "joblist");
  assert.strictEqual(C.guard.stopped, false);
  assert.strictEqual(C.guard.test_mode, 1);
  assert.strictEqual(C.risk_diagnostics.verdict.stop, false);
  assert.strictEqual(C.risk_diagnostics.verdict.warnings[0].dialog, false);
});

test("1.2 顶层 document 只有导航与角标，没有职位项", function () {
  assert.strictEqual(C.counts.total_matched, 18);
  assert.strictEqual(C.counts.truncated, false);
  assert.strictEqual(C.doc.body_text_length, 176);
  assert.ok(C.candidates.every(function (c) {
    return String(c.className).indexOf("job-item-container") < 0;
  }));
});

test("1.3 第 1 个同源 iframe 含真实职位容器 / 职位项", function () {
  assert.strictEqual(C.frame.is_top, true);
  assert.strictEqual(C.frame.frame_count, 3);
  const f = C.frame.frames[0];
  assert.ok(String(f.src).indexOf("/web/frame/job_v2/list") >= 0);
  assert.strictEqual(f.same_origin, true);
  assert.strictEqual(f.inner_nodes, 293);
  const names = f.sample.map(function (s) { return s.className; });
  assert.ok(names.indexOf("job-list-container") >= 0);
  assert.ok(names.indexOf("job-list-warp") >= 0);
  assert.ok(names.indexOf("job-list-content") >= 0);
  assert.ok(names.indexOf("job-item-container") >= 0);
  const ul = f.sample.filter(function (s) { return s.className === "job-list-content"; })[0];
  const li = f.sample.filter(function (s) { return s.className === "job-item-container"; })[0];
  assert.strictEqual(ul.childCount, 20);
  assert.strictEqual(li.childCount, 2);
  assert.ok(String(li.text).indexOf("16-22K") >= 0);
});

test("1.4 职位项无官方 ID 属性，且第 2 个 iframe 是职位筛选而非职位管理", function () {
  const li = C.frame.frames[0].sample.filter(function (s) {
    return s.className === "job-item-container";
  })[0];
  assert.ok(li.attrs.every(function (a) {
    return String(a.k).indexOf("data-v-") === 0 || String(a.k).indexOf("data-vA") === 0;
  }), "职位项只有 Vue 作用域属性，没有 data-job-id");
  const rec = C.frame.frames[1];
  assert.strictEqual(rec.name, "recommendFrame");
  assert.ok(rec.sample.some(function (s) {
    return String(s.className).indexOf("job-item") >= 0 && String(s.text).indexOf(" _ ") >= 0;
  }), "沟通页职位筛选 li.job-item 存在，必须排除");
});

/* ---------------- 2. 纯函数 ---------------- */
test("2.1 AI732_PARSE_JOB 按显式规则解析真实职位文本", function () {
  const env = buildEnv({ noFrames: true });
  const o = env.sandbox.AI732_PARSE_JOB(REAL_TEXT);
  assert.strictEqual(o.title, "人力行政副经理");
  assert.strictEqual(o.city, "惠州");
  assert.strictEqual(o.salary_text, "16-22K·13薪");
  assert.strictEqual(o.exp_text, "10年以上");
  assert.strictEqual(o.edu_text, "本科");
  assert.strictEqual(o.status, "开放");
  assert.strictEqual(o.source, "text-rules");
});

test("2.2 经验区间「3-5年」不会被误判成薪资，薪资取 20-30K", function () {
  const env = buildEnv({ noFrames: true });
  const o = env.sandbox.AI732_PARSE_JOB("软件工程师 深圳 3-5年 本科 20-30K 开放中");
  assert.strictEqual(o.title, "软件工程师");
  assert.strictEqual(o.city, "深圳");
  assert.strictEqual(o.salary_text, "20-30K");
  assert.strictEqual(o.exp_text, "3-5年");
});

test("2.3 沟通页筛选格式「职位 _ 城市 薪资」也能解析", function () {
  const env = buildEnv({ noFrames: true });
  const o = env.sandbox.AI732_PARSE_JOB("TD专员（人才发展） _ 惠州 8-10K");
  assert.strictEqual(o.title, "TD专员（人才发展）");
  assert.strictEqual(o.city, "惠州");
  assert.strictEqual(o.salary_text, "8-10K");
});

test("2.4 无定界词时状态词不混入职位名，且给出明确 warning", function () {
  const env = buildEnv({ noFrames: true });
  const o = env.sandbox.AI732_PARSE_JOB("单岗位 开放中");
  assert.strictEqual(o.title, "单岗位");
  assert.ok(o.warnings.some(function (w) { return w.indexOf("未找到经验/学历/薪资定界词") >= 0; }));
});

test("2.5 派生 ID 稳定、格式固定、空标题返回空", function () {
  const env = buildEnv({ noFrames: true });
  const f = env.sandbox.AI732_DERIVE_JOB_ID;
  const a = f({ title: "人力行政副经理", city: "惠州", salary_text: "16-22K·13薪" });
  const b = f({ title: "人力行政副经理", city: "惠州", salary_text: "16-22K·13薪" });
  const c = f({ title: "物料平衡监控员", city: "惠州", salary_text: "6-7K" });
  assert.strictEqual(a, b);
  assert.ok(/^derived-[0-9a-f]{8}$/.test(a));
  assert.notStrictEqual(a, c);
  assert.strictEqual(f({ title: "", city: "", salary_text: "" }), "");
});

/* ---------------- 3. JOBS_SCAN 采集链路 ---------------- */
test("3.1 顶层无职位项时，JOBS_SCAN 从同源 iframe 读出 20 条职位", function () {
  const env = buildEnv({});
  const r = env.dispatch({ type: "JOBS_SCAN" }).result;
  assert.strictEqual(r.ok, true, r.error);
  assert.strictEqual(r.page, "joblist");
  assert.strictEqual(r.postings.length, 20);
  assert.strictEqual(r.zero_click, true);
  assert.ok(r.frame_sources.some(function (s) { return s.indexOf("/web/frame/job_v2/list") >= 0; }));
});

test("3.2 职位字段正确，来源逐条标注，派生 ID 唯一", function () {
  const env = buildEnv({});
  const r = env.dispatch({ type: "JOBS_SCAN" }).result;
  const p = r.postings[0];
  assert.strictEqual(p.title, "人力行政副经理");
  assert.strictEqual(p.city, "惠州");
  assert.strictEqual(p.salary_text, "16-22K·13薪");
  assert.strictEqual(p.exp_text, "10年以上");
  assert.strictEqual(p.edu_text, "本科");
  assert.strictEqual(p.status, "开放");
  assert.strictEqual(p.field_source.title, "text-rules");
  assert.strictEqual(p.boss_job_id_source, "derived");
  const ids = r.postings.map(function (x) { return x.boss_job_id; });
  assert.strictEqual(new Set(ids).size, ids.length);
});

test("3.3 重复扫描得到同一批派生 ID（后端 map_job 幂等 update，不新建重复岗位）", function () {
  const env = buildEnv({});
  const a = env.dispatch({ type: "JOBS_SCAN" }).result.postings.map(function (x) { return x.boss_job_id; });
  const b = env.dispatch({ type: "JOBS_SCAN" }).result.postings.map(function (x) { return x.boss_job_id; });
  assert.deepStrictEqual(a, b);
});

test("3.4 沟通页筛选 li.job-item 不混入，跨域 iframe 读取不抛异常", function () {
  const env = buildEnv({});
  const r = env.dispatch({ type: "JOBS_SCAN" }).result;
  assert.ok(r.postings.every(function (p) {
    return String(p.title).indexOf(" _ ") < 0;
  }), "职位筛选下拉文本不得出现在岗位同步结果里");
  assert.strictEqual(r.postings.length, 20);
});

test("3.5 warnings 明示 iframe / 派生 ID / 文本规则 / JD 缺失", function () {
  const env = buildEnv({});
  const w = env.dispatch({ type: "JOBS_SCAN" }).result.warnings.join("\n");
  assert.ok(w.indexOf("同源 iframe") >= 0);
  assert.ok(w.indexOf("本地稳定派生 ID") >= 0);
  assert.ok(w.indexOf("按显式规则解析") >= 0);
  assert.ok(w.indexOf("jd_raw 留空") >= 0);
  assert.ok(w.indexOf("未点击") >= 0);
});

test("3.6 无 iframe 时只读降级，不产生任何岗位、不猜测点击", function () {
  const env = buildEnv({ noFrames: true });
  const r = env.dispatch({ type: "JOBS_SCAN" }).result;
  assert.strictEqual(r.ok, true);
  assert.strictEqual(r.postings.length, 0);
  assert.strictEqual(r.zero_click, true);
  assert.ok(r.warnings.some(function (x) { return x.indexOf("probe 报告") >= 0; }));
});

test("3.8 沟通页顶层的职位筛选下拉不会把页面误判成 joblist", function () {
  const env = buildEnv({
    pathname: "/web/chat/index", fakeJobList: true, inboxLike: true, noFrames: true
  });
  const r = env.dispatch({ type: "INBOX_SCAN" }).result;
  assert.strictEqual(r.page, "inbox");
  assert.strictEqual(r.ok, true);
  assert.strictEqual(r.items.length, 1);
  /* 同一环境下误点「同步已发布岗位」应被 notTarget 拒绝，不会去扫职位 */
  const j = env.dispatch({ type: "JOBS_SCAN" }).result;
  assert.strictEqual(j.ok, false);
  assert.strictEqual(j.page, "inbox");
});

test("3.7 DOM 里出现真实 data-job-id 时优先用官方 ID", function () {
  const env = buildEnv({});
  const r = env.dispatch({ type: "JOBS_SCAN" }).result;
  /* 直接改写桩：给第一个职位项加官方 ID 再扫一次 */
  const frames = env.sandbox.document.querySelectorAll("iframe,frame");
  const doc = frames[0].contentDocument;
  const li = doc.querySelectorAll("li.job-item-container")[0];
  li._attrs["data-job-id"] = "987654321";
  const r2 = env.dispatch({ type: "JOBS_SCAN" }).result;
  assert.strictEqual(r2.postings[0].boss_job_id, "987654321");
  assert.strictEqual(r2.postings[0].boss_job_id_source, "dom");
  assert.strictEqual(r.postings.length, r2.postings.length);
});

/* ---------------- 4. 急停与诊断 ---------------- */
test("4.1 急停时 JOBS_SCAN 被拦，PROBE_EXPORT 仍可导出（patch1 死锁不复发）", function () {
  const env = buildEnv({ stopped: true });
  assert.strictEqual(env.dispatch({ type: "JOBS_SCAN" }).result.ok, false);
  const p = env.dispatch({ type: "PROBE_EXPORT" }).result;
  assert.strictEqual(p.probe_version, 3);
  assert.strictEqual(p.extension_version, "0.9.3");
  env.setStopped(false);
  assert.strictEqual(env.dispatch({ type: "JOBS_SCAN" }).result.ok, true);
});

test("4.2 v3 报告 iframe 样本带完整子节点，可据以定位官方 ID / JD 链接", function () {
  const env = buildEnv({});
  const p = env.dispatch({ type: "PROBE_EXPORT" }).result;
  assert.strictEqual(p.frame_detail.sample_limit, 20);
  assert.strictEqual(p.frame_detail.with_children, true);
  assert.ok(p.frame.frames.length >= 2);
  const f = p.frame.frames[0];
  assert.strictEqual(f.same_origin, true);
  assert.ok(f.sample.length > 0);
  assert.ok(Array.isArray(f.sample[0].children));
});

console.log("=".repeat(58));
console.log("结果：" + passed + " 通过 / " + failed + " 失败（共 " + (passed + failed) + " 项）");
if (failed > 0) process.exit(1);
