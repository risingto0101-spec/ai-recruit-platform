/* V7.3.2 扩展守卫回归测试（Node 原生，无第三方依赖）
 *
 * 复现并锁定用户报告的缺陷：
 *   A. 已登录页面的静态文字（「验证码登录」「账号安全验证」）触发全局急停 —— 误报
 *   B. 隐藏的登录弹窗模板被当成「登录失效」 —— 误报
 *   C. 急停后 PROBE_EXPORT 被一并拦掉，用户既不能恢复也不能导出报告 —— 死锁
 *   D. 急停写入 chrome.storage 后刷新页面仍然继承 —— 死锁
 * 同时守住红线：真实可见验证弹窗仍急停、写按钮仍拦截、zhipin.com 非 GET 仍拒绝。
 *
 * 用法：node tests/test_guard_false_positive.js
 */
"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const EXT = path.join(__dirname, "..", "extension");
const SRC = {
  riskCore: path.join(EXT, "config", "risk_core.js"),
  selectors: path.join(EXT, "config", "selectors.js"),
  guard: path.join(EXT, "content", "guard.js"),
  jobsInbox: path.join(EXT, "content", "jobs_inbox.js")
};

function readSrc(p) {
  return fs.existsSync(p) ? fs.readFileSync(p, "utf8") : "";
}

/* ---------------- DOM / Chrome 桩 ---------------- */

function makeNode(o) {
  o = o || {};
  const n = {
    nodeType: o.nodeType === 3 ? 3 : 1,
    tagName: o.tagName || "DIV",
    id: o.id || "",
    className: o.className || "",
    innerText: o.innerText || "",
    textContent: o.textContent !== undefined ? o.textContent : (o.innerText || ""),
    nodeValue: o.nodeValue || "",
    children: o.children || [],
    parentNode: o.parentNode || null,
    _visible: o.visible !== false,
    _attrs: o.attrs || {},
    offsetWidth: o.visible === false ? 0 : 400,
    offsetHeight: o.visible === false ? 0 : 300,
    style: {},
    getAttribute: function (k) { return Object.prototype.hasOwnProperty.call(this._attrs, k) ? this._attrs[k] : null; },
    setAttribute: function (k, v) { this._attrs[k] = v; },
    appendChild: function (c) { c.parentNode = this; this.children.push(c); return c; },
    removeChild: function (c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); return c; },
    querySelector: function (sel) { const r = this.owner ? this.owner.querySelectorAll(sel) : []; return r[0] || null; },
    querySelectorAll: function (sel) { return this.owner ? this.owner.querySelectorAll(sel) : []; },
    getBoundingClientRect: function () {
      return { width: this._visible ? 400 : 0, height: this._visible ? 300 : 0, top: 0, left: 0 };
    },
    getClientRects: function () { return this._visible ? [{ width: 400, height: 300 }] : []; },
    isContentEditable: false
  };
  return n;
}

/* 选择器模糊映射：让测试与最终实现采用的具体选择器字符串解耦。
 * 含 dialog/modal/mask/popup/verify/captcha/validate → 验证弹窗候选
 * 含 login → 登录弹窗候选
 * 其余（职位/会话等）→ 普通页面节点
 */
function queryBySelector(sel, opts) {
  const out = [];
  const parts = String(sel).split(",");
  for (const raw of parts) {
    const s = raw.trim().toLowerCase();
    if (/dialog|modal|mask|popup|verify|captcha|validate/.test(s)) {
      for (const d of (opts.dialogs || [])) out.push(d);
    } else if (/login|signin/.test(s)) {
      for (const d of (opts.loginNodes || [])) out.push(d);
    }
  }
  return out;
}

function makeEnv(opts) {
  opts = opts || {};
  const listeners = [];
  const storage = Object.assign({}, opts.storage || {});
  const storageListeners = [];
  const posts = [];
  let mutationCb = null;
  const body = makeNode({ innerText: opts.bodyText || "", tagName: "BODY" });
  const html = makeNode({ tagName: "HTML" });
  const docListeners = {};

  const document = {
    body: body,
    documentElement: html,
    title: opts.title || "BOSS直聘",
    readyState: "complete",
    addEventListener: function (t, fn) { (docListeners[t] = docListeners[t] || []).push(fn); },
    createElement: function (tag) { const n = makeNode({ tagName: String(tag).toUpperCase() }); n.owner = document; return n; },
    querySelectorAll: function (sel) {
      if (/geek-item|job-item|card-item|list-item|conversation|^li\[class\]|tab/.test(String(sel))) {
        return opts.pageNodes || [];
      }
      return queryBySelector(sel, opts);
    },
    querySelector: function (sel) { return this.querySelectorAll(sel)[0] || null; }
  };
  body.owner = document;
  html.owner = document;
  for (const d of (opts.dialogs || [])) d.owner = document;
  for (const d of (opts.loginNodes || [])) d.owner = document;
  for (const p of (opts.pageNodes || [])) p.owner = document;

  const chrome = {
    storage: {
      local: {
        get: function (keys, cb) {
          const r = {};
          (Array.isArray(keys) ? keys : [keys]).forEach(function (k) { if (k in storage) r[k] = storage[k]; });
          if (cb) cb(r);
        },
        set: function (obj, cb) { Object.assign(storage, obj); if (cb) cb(); }
      },
      onChanged: { addListener: function (fn) { storageListeners.push(fn); } }
    },
    runtime: {
      lastError: null,
      sendMessage: function (msg, cb) {
        if (msg && msg.type === "BOSS_API" && msg.url &&
            msg.url.indexOf("/api/boss/guard/event") >= 0) posts.push(msg.body || {});
        if (!cb) return;
        if (msg && msg.type === "AI_PROBE") cb({ ok: true, base: "http://127.0.0.1:8000" });
        else cb({ ok: true });
      },
      onMessage: { addListener: function (fn) { listeners.push(fn); } }
    }
  };

  const sandbox = {
    console: console,
    document: document,
    chrome: chrome,
    location: {
      href: opts.url || "https://www.zhipin.com/web/chat/index",
      hostname: "www.zhipin.com",
      pathname: opts.pathname || "/web/chat/index",
      protocol: "https:"
    },
    getComputedStyle: function (n) {
      return { display: n._visible ? "block" : "none", visibility: n._visible ? "visible" : "hidden", opacity: n._visible ? "1" : "0" };
    },
    MutationObserver: function (cb) { mutationCb = cb; this.observe = function () {}; this.disconnect = function () {}; },
    setInterval: function () { return 1; },
    clearInterval: function () {},
    setTimeout: function (fn) { if (typeof fn === "function") fn(); return 1; },
    clearTimeout: function () {},
    fetch: function () { return Promise.resolve({ ok: true, json: function () { return Promise.resolve({ success: true }); } }); },
    XMLHttpRequest: function () {},
    Blob: function () {},
    URL: { createObjectURL: function () { return "blob:x"; }, revokeObjectURL: function () {} }
  };
  sandbox.XMLHttpRequest.prototype.open = function () {};
  sandbox.window = sandbox;
  const ctx = vm.createContext(sandbox);

  return {
    ctx: ctx,
    sandbox: sandbox,
    chrome: chrome,
    document: document,
    storage: storage,
    listeners: listeners,
    posts: posts,
    fireMutation: function (records) { if (mutationCb) mutationCb(records); },
    dispatch: function (msg) {
      let answered = false, result = null;
      for (const fn of listeners) {
        fn(msg, {}, function (r) { if (!answered) { answered = true; result = r; } });
      }
      return { answered: answered, result: result };
    },
    load: function (src) { if (src) vm.runInContext(src, ctx, { filename: "extension" }); }
  };
}

/* ---------------- 测试主体 ---------------- */

const guardSrc = readSrc(SRC.guard);
const jobsSrc = readSrc(SRC.jobsInbox);
const selectorsSrc = readSrc(SRC.selectors);
const riskCoreSrc = readSrc(SRC.riskCore);

let passed = 0, failed = 0;
function test(name, fn) {
  try { fn(); console.log("  [OK]   " + name); passed++; }
  catch (e) { console.log("  [FAIL] " + name + " → " + e.message); failed++; }
}

function loadAll(env, withCore) {
  if (withCore && riskCoreSrc) env.load(riskCoreSrc);
  if (selectorsSrc) env.load(selectorsSrc);
  env.load(guardSrc);
  env.load(jobsSrc);
  return env.sandbox;
}

console.log("V7.3.2 守卫误报 / 导出死锁回归测试");
console.log("=".repeat(58));

/* --- A. 已登录静态文案不得急停 --- */
test("A1 已登录页含「验证码登录 / 账号安全验证」静态文字：不得急停", function () {
  const env = makeEnv({
    bodyText: "首页 职位管理 沟通 新招呼 验证码登录 密码登录 账号安全验证中心 帮助与反馈"
  });
  const w = loadAll(env, true);
  assert.ok(w.AI732_GUARD, "守卫未加载");
  assert.strictEqual(w.AI732_GUARD.state().stopped, false,
    "静态导航文字被误判为风险，导致全局急停");
});

test("A2 页面正文含「查看简历上限」说明性文字：不得急停", function () {
  const env = makeEnv({ bodyText: "套餐说明：今日查看简历上限 100 份，请合理使用。" });
  const w = loadAll(env, true);
  assert.strictEqual(w.AI732_GUARD.state().stopped, false);
});

test("A3 隐藏的登录弹窗模板（display:none）：不得急停", function () {
  const hidden = makeNode({ className: "login-dialog", innerText: "请登录", visible: false });
  const env = makeEnv({ bodyText: "沟通列表", loginNodes: [hidden] });
  const w = loadAll(env, true);
  assert.strictEqual(w.AI732_GUARD.state().stopped, false,
    "隐藏的登录模板被当成登录失效");
});

/* --- B. 真实验证仍须急停（红线） --- */
test("B1 可见验证弹窗含「请完成验证」：必须急停", function () {
  const dlg = makeNode({ className: "verify-dialog", innerText: "请完成验证 拖动滑块", visible: true });
  const env = makeEnv({ bodyText: "沟通列表", dialogs: [dlg] });
  const w = loadAll(env, true);
  assert.strictEqual(w.AI732_GUARD.state().stopped, true, "真实验证未被拦截");
});

test("B2 可见登录失效弹窗：必须急停", function () {
  const dlg = makeNode({ className: "login-dialog", innerText: "请登录后查看", visible: true });
  const env = makeEnv({ bodyText: "沟通列表", loginNodes: [dlg], dialogs: [dlg] });
  const w = loadAll(env, true);
  assert.strictEqual(w.AI732_GUARD.state().stopped, true, "登录失效未被拦截");
});

/* --- C. 急停后探测导出必须仍可用 --- */
test("C1 急停状态下 PROBE_EXPORT 仍返回页面结构（不形成死锁）", function () {
  const dlg = makeNode({ className: "verify-dialog", innerText: "请完成验证", visible: true });
  const nodes = [makeNode({ className: "geek-item", innerText: "候选人A", children: [makeNode({ tagName: "SPAN" })] })];
  const env = makeEnv({ bodyText: "沟通列表", dialogs: [dlg], pageNodes: nodes });
  const w = loadAll(env, true);
  assert.strictEqual(w.AI732_GUARD.state().stopped, true, "前置条件：应处于急停");
  const r = env.dispatch({ type: "PROBE_EXPORT" });
  assert.strictEqual(r.answered, true, "PROBE_EXPORT 无人应答");
  assert.ok(r.result && r.result.candidates, "急停后 probe 报告被拦截：" + JSON.stringify(r.result));
  assert.ok(r.result.candidates.length > 0, "probe 报告为空");
});

test("C2 probe 报告附带守卫状态与误报诊断", function () {
  const dlg = makeNode({ className: "verify-dialog", innerText: "请完成验证", visible: true });
  const env = makeEnv({ bodyText: "沟通列表", dialogs: [dlg] });
  loadAll(env, true);
  const r = env.dispatch({ type: "PROBE_EXPORT" });
  assert.ok(r.result && r.result.guard, "报告缺少 guard 状态，无法诊断误报");
  assert.strictEqual(r.result.guard.stopped, true);
});

test("C3 未急停时 PROBE_EXPORT 正常返回（回归）", function () {
  const nodes = [makeNode({ className: "job-item", innerText: "岗位A" })];
  const env = makeEnv({ bodyText: "职位管理", pageNodes: nodes });
  loadAll(env, true);
  const r = env.dispatch({ type: "PROBE_EXPORT" });
  assert.ok(r.result && Array.isArray(r.result.candidates));
});

/* --- D. 急停不得跨刷新持久化 --- */
test("D1 storage 中残留急停标记时，刷新页面应回到正常只读", function () {
  const env = makeEnv({
    bodyText: "沟通列表",
    storage: { ai732_global_stop: { reason: "命中 BOSS 风险文案：验证码", ts: Date.now() } }
  });
  const w = loadAll(env, true);
  assert.strictEqual(w.AI732_GUARD.state().stopped, false,
    "刷新后仍继承旧急停，用户无法自行恢复");
});

test("D2 GUARD_RESUME 可人工解除急停", function () {
  const dlg = makeNode({ className: "verify-dialog", innerText: "请完成验证", visible: true });
  const env = makeEnv({ bodyText: "沟通列表", dialogs: [dlg] });
  const w = loadAll(env, true);
  assert.strictEqual(w.AI732_GUARD.state().stopped, true);
  env.dispatch({ type: "GUARD_RESUME" });
  assert.strictEqual(w.AI732_GUARD.state().stopped, false, "人工解除未生效");
});

/* --- E. 红线不得因修复而放宽 --- */
test("E1 含「打招呼」的点击仍判为写动作", function () {
  const env = makeEnv({ bodyText: "推荐牛人" });
  const w = loadAll(env, true);
  const btn = makeNode({ tagName: "BUTTON", innerText: "打招呼" });
  btn.owner = env.document;
  assert.strictEqual(w.AI732_GUARD.isWriteAction({ type: "click", target: btn }), true);
});

test("E2 zhipin.com 的 POST 仍被判为网络写入", function () {
  const env = makeEnv({ bodyText: "推荐牛人" });
  const w = loadAll(env, true);
  assert.strictEqual(w.AI732_GUARD.isNetworkWrite("POST", "https://www.zhipin.com/wapi/zpgeek/send"), true);
  assert.strictEqual(w.AI732_GUARD.isNetworkWrite("GET", "https://www.zhipin.com/web/chat/index"), false);
});

test("E3 本地平台通信仍放行（多端口）", function () {
  const env = makeEnv({ bodyText: "推荐牛人" });
  const w = loadAll(env, true);
  assert.strictEqual(w.AI732_GUARD.isNetworkWrite("POST", "http://127.0.0.1:8132/api/boss/guard/event"), false);
});

/* --- F. 纯函数层可独立判定（若已抽出） --- */
test("F1 risk_core 对「可见弹窗命中」返回 stop=true，对静态文字返回 stop=false", function () {
  if (!riskCoreSrc) { console.log("       （risk_core.js 尚未创建，本项由 A/B 项覆盖）"); return; }
  const env = makeEnv({});
  env.load(riskCoreSrc);
  const core = env.sandbox.AI732_RISK_CORE;
  assert.ok(core && core.classify, "risk_core.classify 不存在");
  const hit = core.classify([{ text: "请完成验证", visible: true, dialog: true, selector: ".verify-dialog" }]);
  assert.strictEqual(hit.stop, true);
  const miss = core.classify([{ text: "验证码登录", visible: true, dialog: false, selector: "body" }]);
  assert.strictEqual(miss.stop, false);
  const hidden = core.classify([{ text: "请完成验证", visible: false, dialog: true, selector: ".verify-dialog" }]);
  assert.strictEqual(hidden.stop, false);
});

/* --- G. 导出兜底主世界函数必须能独立执行 --- */
const popupSrc = readSrc(path.join(EXT, "popup.js"));

test("G1 主世界兜底探测函数可脱离扩展环境独立执行并产出报告", function () {
  const start = popupSrc.indexOf("function wbMainWorldProbe()");
  const next = popupSrc.indexOf("function wbFallbackProbe()", start);
  assert.ok(start > 0 && next > start, "popup.js 中未找到 wbMainWorldProbe");
  const fnSrc = popupSrc.slice(start, next).trim();
  const nodes = [makeNode({ className: "geek-item", innerText: "候选人A" })];
  const sandbox = {
    location: { href: "https://www.zhipin.com/web/chat/index", pathname: "/web/chat/index" },
    document: {
      title: "BOSS直聘",
      getElementById: function () { return null; },
      querySelectorAll: function (sel) { return /geek-item/.test(String(sel)) ? nodes : []; }
    }
  };
  sandbox.window = sandbox;
  const ctx = vm.createContext(sandbox);
  const r = vm.runInContext("(" + fnSrc + ")()", ctx);
  assert.strictEqual(r.source, "main-world-fallback");
  assert.ok(Array.isArray(r.candidates) && r.candidates.length > 0, "兜底报告没有候选节点");
  assert.strictEqual(r.candidates[0].text, "候选人A");
  assert.ok(r.candidates[0].text.length <= 60, "兜底报告未脱敏");
  assert.strictEqual(r.guard.stopped, false);
  assert.ok(r.warnings.length > 0, "兜底报告缺少来源说明");
});

test("G2 popup.js 新增段落保持 ES5 语法", function () {
  const start = popupSrc.indexOf("/* 导出页面结构：PROBE_EXPORT");
  assert.ok(start > 0, "未找到新增段落起点");
  const seg = popupSrc.slice(start);
  assert.strictEqual(/=>|\bconst \b|\blet \b|`/.test(seg), false,
    "新增段落混入了 ES6 语法，旧 Edge 会加载失败");
});

test("G3 popup 提供解除急停入口且同时调用平台 resume", function () {
  assert.ok(popupSrc.indexOf("btnGuardResume") > 0, "缺少解除急停按钮逻辑");
  assert.ok(popupSrc.indexOf("/api/boss/guard/resume") > 0, "未同步解除平台侧冷却");
  assert.ok(popupSrc.indexOf("ai732_global_stop") > 0, "未清理旧版持久急停残留");
});

/* --- H. MutationObserver 不得删除页面 DOM / 不得刷屏（实机日志暴露的缺陷） --- */
test("H1 页面正常渲染的 input 不得被守卫删除，也不得刷屏上报", function () {
  const env = makeEnv({ bodyText: "沟通列表" });
  loadAll(env, true);
  const parent = makeNode({ tagName: "DIV", className: "chat-wrap" });
  const input = makeNode({ tagName: "INPUT", attrs: { type: "text" } });
  input.value = "bpc_chat";
  parent.appendChild(input);
  env.fireMutation([{ type: "childList", addedNodes: [input] }]);
  assert.ok(parent.children.indexOf(input) >= 0,
    "守卫删除了页面正常渲染的 input（守卫自己写 DOM，违反只读原则）");
  const hits = env.posts.filter(function (p) {
    return p.intended_action === "mutation:editable-write";
  });
  assert.strictEqual(hits.length, 0, "正常输入框仍被当成程序注入刷屏上报");
});

test("H2 contenteditable 文本只记低频诊断，不删 DOM", function () {
  const env = makeEnv({ bodyText: "沟通列表" });
  loadAll(env, true);
  const parent = makeNode({ tagName: "DIV" });
  const ce = makeNode({
    tagName: "DIV", attrs: { contenteditable: "true" },
    innerText: "这是一段较长的正常输入内容，用于验证守卫不会删除页面节点"
  });
  parent.appendChild(ce);
  env.fireMutation([{ type: "childList", addedNodes: [ce] }]);
  assert.ok(parent.children.indexOf(ce) >= 0, "守卫删除了 contenteditable 节点");
});

test("H3 新增含「验证」字样的普通文本不得直接急停", function () {
  const env = makeEnv({ bodyText: "沟通列表" });
  const w = loadAll(env, true);
  const span = makeNode({ tagName: "SPAN", innerText: "账号安全验证中心" });
  env.fireMutation([{ type: "childList", addedNodes: [span] }]);
  assert.strictEqual(w.AI732_GUARD.state().stopped, false);
});

console.log("=".repeat(58));
console.log("结果：" + passed + " 通过 / " + failed + " 失败（共 " + (passed + failed) + " 项）");
process.exit(failed ? 1 : 0);
