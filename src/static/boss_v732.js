/* ==========================================================================
   AI 招聘平台 V7.3 —— BOSS 工作台（boss_v732.js）
   ES5 严格模式：仅使用 var 与 function 声明、字符串拼接；
   不使用箭头函数、块级作用域变量、模板字符串、异步语法与解构写法。
   兼容 Win7 旧版 Edge / IE11；不引入任何 CDN、外部库、图表库。
   零依赖：app.js 的 api()/toast()/esc() 是其 IIFE 私有函数，外部取不到，
   故本文件自封 v732Req(path, method, body, cb) 与本地 esc()/toast()。
   定位：展示 + 生成草稿 + 配置；界面不含「发送消息 / 打招呼」按钮；
   test_mode=1 时写接口返回 dry_run，界面明确显示「干跑，未执行」。
   ========================================================================== */
(function () {
  "use strict";

  /* ---------------- 接口清单（API 统一约定：{success, data|error}） ---------------- */
  var API = {
    guardState:    "/api/boss/guard/state",
    guardConfig:   "/api/boss/guard/config",
    guardStop:     "/api/boss/guard/stop",
    guardResume:   "/api/boss/guard/resume",
    guardReport:   "/api/boss/guard/report",
    jobsSync:      "/api/boss/jobs/sync",
    jobsPostings:  "/api/boss/jobs/postings",
    jobsConfirm:   "/api/boss/jobs/postings/",   // + <id> + /confirm
    inboxPending:  "/api/boss/inbox/pending",
    inboxMark:     "/api/boss/inbox/mark",
    inboxChannel:  "/api/boss/inbox/confirm-channel",
    reviveScan:    "/api/boss/revive/scan",
    revivePreview: "/api/boss/revive/preview",
    reviveExecute: "/api/boss/revive/execute",
    reviveExclude: "/api/boss/revive/exclude",
    channelsCfg:   "/api/boss/channels/config"
  };

  var state = {
    activeTab: "safe",
    loaded: {},
    guardState: null,
    postings: [],
    inbox: [],
    reviveRows: [],
    channelsConfig: null
  };

  /* ---------------- 基础工具 ---------------- */
  function $(id) { return document.getElementById(id); }

  function esc(s) {
    if (s === null || s === undefined) { return ""; }
    return String(s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function toast(msg, isError) {
    var t = $("toast");
    if (!t) { return; }
    t.innerHTML = "";
    t.appendChild(document.createTextNode(String(msg)));
    t.className = "toast show " + (isError ? "error" : "success");
    if (t._v732timer) { clearTimeout(t._v732timer); }
    t._v732timer = setTimeout(function () { t.className = "toast"; }, 2600);
  }

  /* 自封请求：ES5 + XMLHttpRequest，不依赖其它文件。
     cb(err, resp)：resp 为解析后的完整 {success, data, error} 对象。 */
  function v732Req(path, method, body, cb) {
    cb = cb || function () {};
    var xhr = new XMLHttpRequest();
    try { xhr.open(method || "GET", path, true); }
    catch (e) { cb(new Error("请求地址无效")); return; }
    var payload = null;
    if (body !== undefined && body !== null) {
      xhr.setRequestHeader("Content-Type", "application/json; charset=utf-8");
      try { payload = JSON.stringify(body); }
      catch (e2) { cb(new Error("请求体序列化失败")); return; }
    }
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) { return; }
      var resp = null;
      try { resp = JSON.parse(xhr.responseText); } catch (e) { resp = null; }
      if (xhr.status >= 200 && xhr.status < 300 && resp) {
        if (resp.success === false) { cb(new Error(resp.error || "请求失败")); return; }
        cb(null, resp);
      } else {
        cb(new Error((resp && resp.error) || ("服务返回 " + xhr.status)));
      }
    };
    xhr.onerror = function () { cb(new Error("无法连接本地服务，请确认平台 EXE 正在运行")); };
    try { xhr.send(payload); } catch (e3) { cb(e3); }
  }

  function req(path, cb) { v732Req(path, "GET", null, cb); }
  function post(path, body, cb) { v732Req(path, "POST", body || {}, cb); }

  function val(id) { var e = $(id); return e ? e.value : ""; }
  function setVal(id, v) { var e = $(id); if (e) { e.value = (v === null || v === undefined) ? "" : String(v); } }
  function numVal(id, d) { var e = $(id); if (!e) { return d; } var n = parseInt(e.value, 10); return isNaN(n) ? d : n; }

  function pick(o, names, def) {
    for (var i = 0; i < names.length; i++) {
      if (o && o[names[i]] !== undefined && o[names[i]] !== null && o[names[i]] !== "") { return o[names[i]]; }
    }
    return def;
  }

  function listOf(d, keys) {
    if (!d) { return []; }
    if (typeof d.length === "number" && typeof d !== "string") { return d; }
    for (var i = 0; i < keys.length; i++) {
      if (d[keys[i]] && typeof d[keys[i]].length === "number") { return d[keys[i]]; }
    }
    return [];
  }

  function parseRatio(s) {
    s = String(s || "").replace(/^\s+|\s+$/g, "");
    if (!s) { return []; }
    var parts = s.split(","), out = [];
    for (var i = 0; i < parts.length; i++) {
      var n = parseFloat(parts[i]);
      if (!isNaN(n)) { out.push(n); }
    }
    return out;
  }

  function ratioText(v, def) {
    if (v && typeof v.join === "function") { return v.join(","); }
    if (v !== undefined && v !== null && v !== "") { return String(v); }
    return def;
  }

  /* 每个 Tab 的「加载中 / 空态 / 错误」 */
  function setState(key, type, msg) {
    var e = $("v732-state-" + key);
    if (!e) { return; }
    e.className = "v732-state " + type;
    e.innerHTML = esc(msg || "");
  }

  function setResult(key, html, cls) {
    var e = $("v732-result-" + key);
    if (e) { e.innerHTML = html; e.className = "v732-result" + (cls ? " " + cls : ""); }
  }

  /* 统一的写操作反馈：dry_run 显示黄色「干跑：未执行，仅记录」 */
  function writeFeedback(key, resp, label) {
    var d = (resp && resp.data) || {};
    if (d.dry_run === true) {
      var ia = pick(d, ["intended_action", "action"], label);
      var bb = pick(d, ["blocked_by", "blocker"], "test_mode");
      setResult(key,
        '<span class="v732-dry">干跑：未执行，仅记录</span> ｜ 拟执行动作：' + esc(ia) +
        ' ｜ 拦截来源：' + esc(bb) + '<div class="v732-note">test_mode=1，未发送、未点击、未写入。</div>', "dry");
      toast("干跑，未执行：" + label, false);
      return true;
    }
    setResult(key, '<span class="v732-ok">' + esc(label) + " 已执行</span>", "ok");
    toast(label + " 已执行", false);
    return false;
  }

  /* 表单控件生成（HTML 属性用双引号，JS 字符串用单引号） */
  function inputField(id, label, type, def, note) {
    return '<div class="v732-field"><label>' + esc(label) + '</label>' +
      '<input class="v732-input" id="' + id + '" type="' + type + '" value="' + esc(def) + '">' +
      (note ? '<span class="v732-note">' + esc(note) + "</span>" : "") + "</div>";
  }
  function selectField(id, label, opts, def, note) {
    var s = '<div class="v732-field"><label>' + esc(label) + '</label>' +
      '<select class="v732-input" id="' + id + '">';
    for (var i = 0; i < opts.length; i++) {
      s += '<option value="' + esc(opts[i][0]) + '"' +
        (String(opts[i][0]) === String(def) ? " selected" : "") + ">" + esc(opts[i][1]) + "</option>";
    }
    s += "</select>" + (note ? '<span class="v732-note">' + esc(note) + "</span>" : "") + "</div>";
    return s;
  }
  function kvItem(k, vHtml) {
    return '<span class="kv-item"><span class="k">' + esc(k) + '</span><span class="v">' + vHtml + "</span></span>";
  }

  /* 给容器内带指定 data 属性的按钮绑定 onclick（渲染后调用） */
  function bindAttr(containerId, attr, handler) {
    var box = $(containerId);
    if (!box) { return; }
    var btns = box.getElementsByTagName("button");
    for (var i = 0; i < btns.length; i++) {
      if (btns[i].getAttribute(attr) !== null) {
        (function (b) { b.onclick = function () { handler(b); }; })(btns[i]);
      }
    }
  }
  function checkedIds(containerId, cls) {
    var box = $(containerId), out = [];
    if (!box) { return out; }
    var els = box.getElementsByTagName("input");
    for (var i = 0; i < els.length; i++) {
      if (els[i].type === "checkbox" && els[i].checked &&
          (" " + els[i].className + " ").indexOf(" " + cls + " ") >= 0) {
        out.push(els[i].getAttribute("data-id"));
      }
    }
    return out;
  }

  function tagForChannel(ch) {
    if (ch === "unknown") { return '<span class="tag tag-red">unknown（来源待确认）</span>'; }
    if (ch === "delivered") { return '<span class="tag tag-blue">delivered 已投递</span>'; }
    if (ch === "recommend") { return '<span class="tag tag-green">recommend 推荐</span>'; }
    if (ch === "revived") { return '<span class="tag tag-orange">revived 已恢复</span>'; }
    return '<span class="tag tag-gray">' + esc(ch || "—") + "</span>";
  }
  function tagForMapping(m) {
    if (m === "conflict") { return '<span class="tag tag-red">conflict 冲突</span>'; }
    if (m === "confirmed") { return '<span class="tag tag-green">confirmed 已确认</span>'; }
    if (m === "auto") { return '<span class="tag tag-blue">auto 自动</span>'; }
    return '<span class="tag tag-gray">' + esc(m || "—") + "</span>";
  }

  /* =====================================================================
     6 个 Tab 面板骨架（填入 index.html 预留的 #v732-body-xxx 容器）
     ===================================================================== */
  function guardFieldsHtml() {
    var h = "";
    h += selectField("v732g-test_mode", "test_mode（默认 1）",
      [["1", "开（只读测试）"], ["0", "关"]], "1", "只读测试模式：零发送零点击");
    h += selectField("v732g-allow_resume_read", "allow_resume_read（默认 0）",
      [["0", "关"], ["1", "开"]], "0", "D12 二级开关");
    h += inputField("v732g-min_interval_sec", "min_interval_sec", "number", "45");
    h += inputField("v732g-max_interval_sec", "max_interval_sec", "number", "180");
    h += inputField("v732g-resume_cap", "resume_cap", "number", "3");
    h += inputField("v732g-daily_cap", "daily_cap", "number", "20");
    h += inputField("v732g-daily_action_cap", "daily_action_cap", "number", "60");
    h += inputField("v732g-work_start", "work_start", "time", "09:00");
    h += inputField("v732g-work_end", "work_end", "time", "18:00");
    h += inputField("v732g-risk_cooldown_min", "risk_cooldown_min", "number", "60");
    h += inputField("v732g-gray_ratio", "gray_ratio 阶梯", "text", "10,30,50,100",
      "逗号分隔的灰度放量阶梯（%）");
    return h;
  }

  function safeHtml() {
    return "" +
      '<div class="panel">' +
        '<div class="panel-header"><span>运行状态（GET /api/boss/guard/state）</span>' +
          '<button class="btn btn-sm" id="v732-safe-refresh">刷新状态</button></div>' +
        '<div class="panel-body"><div class="v732-kv" id="v732-safe-statekv">' +
          '<span class="v732-note">加载中…</span></div></div>' +
      "</div>" +
      '<div class="v732-banner">只读测试模式：零发送零点击。test_mode 默认开启；所有写操作在 ' +
        'test_mode=1 时返回干跑（dry_run），界面明确显示「干跑，未执行」。</div>' +
      '<div class="panel">' +
        '<div class="panel-header"><span>安全底座配置（POST /api/boss/guard/config）</span></div>' +
        '<div class="panel-body">' +
          '<div class="v732-form">' + guardFieldsHtml() + "</div>" +
          '<div class="v732-split"></div>' +
          '<div class="toolbar">' +
            '<button class="btn btn-primary" id="v732-safe-save">保存配置</button>' +
            '<button class="btn btn-danger" id="v732-safe-stop">一键停止</button>' +
            '<button class="btn" id="v732-safe-resume">解除急停</button>' +
            '<span class="v732-note">一键停止 body：{"reason":"用户手动停止","cooldown_min":60}</span>' +
          "</div>" +
        "</div>" +
      "</div>";
  }

  function jobsHtml() {
    return "" +
      '<div class="panel">' +
        '<div class="panel-header"><span>岗位同步</span></div>' +
        '<div class="panel-body">' +
          '<div class="toolbar">' +
            '<button class="btn btn-primary" id="v732-jobs-sync">读取插件缓存并同步</button>' +
            '<button class="btn btn-sm" id="v732-jobs-refresh">刷新列表</button>' +
          "</div>" +
          '<div class="v732-note">以 {"postings":[]} 空数组提交，从平台侧缓存读取；同步报告在下方表格展示。</div>' +
        "</div>" +
      "</div>" +
      '<div class="panel">' +
        '<div class="panel-header"><span>BOSS 职位列表（GET /api/boss/jobs/postings）</span></div>' +
        '<div class="table-wrap"><table class="table"><thead><tr>' +
          "<th>BOSS 职位 ID</th><th>标题</th><th>薪资</th><th>城市</th><th>状态</th>" +
          "<th>字段完整度</th><th>映射状态</th><th>同步时间</th><th>操作</th>" +
        "</tr></thead><tbody id=\"v732-jobs-tbody\"></tbody></table></div>" +
      "</div>" +
      '<div class="panel">' +
        '<div class="panel-header"><span>同步报告（created / updated / skipped / conflict / failed）</span></div>' +
        '<div class="panel-body" id="v732-jobs-report"><div class="v732-note">尚未同步</div></div>' +
      "</div>";
  }

  function inboxHtml() {
    return "" +
      '<div class="panel">' +
        '<div class="panel-header"><span>已投递 / 待处理（GET /api/boss/inbox/pending）</span>' +
          "<span>" +
            '<button class="btn btn-sm btn-primary" id="v732-inbox-mark">标记已处理（红点清零）</button> ' +
            '<button class="btn btn-sm" id="v732-inbox-refresh">刷新</button>' +
          "</span></div>" +
        '<div class="panel-body"><div class="v732-note">「标记已处理」仅写本地台账，不代替点击 BOSS 按钮；' +
          "不会向 zhipin.com 发送任何请求。</div></div>" +
        '<div class="table-wrap"><table class="table"><thead><tr>' +
          "<th>选择</th><th>姓名</th><th>沟通职位</th><th>投递时间</th><th>未读</th>" +
          "<th>简历已在手</th><th>渠道 source_channel</th><th>评分</th><th>分流建议</th><th>操作</th>" +
        "</tr></thead><tbody id=\"v732-inbox-tbody\"></tbody></table></div>" +
      "</div>" +
      '<div class="panel">' +
        '<div class="panel-header"><span>待确认来源（unknown）</span></div>' +
        '<div class="panel-body" id="v732-inbox-unknown"><div class="v732-note">暂无待确认来源</div></div>' +
      "</div>";
  }

  function reviveHtml() {
    var layerOpts = "";
    var layers = ["R1", "R2", "R3", "R4", "R5"];
    for (var i = 0; i < layers.length; i++) {
      layerOpts += '<option value="' + layers[i] + '"' + (layers[i] === "R3" ? " selected" : "") +
        ">" + layers[i] + "</option>";
    }
    return "" +
      '<div class="panel">' +
        '<div class="panel-header"><span>分层扫描（GET /api/boss/revive/scan）</span>' +
          '<button class="btn btn-sm" id="v732-revive-scan">刷新</button></div>' +
        '<div class="panel-body"><div class="v732-stat-cards" id="v732-revive-cards"></div>' +
          '<div class="v732-note">R5 标注「永久排除」。</div></div>' +
      "</div>" +
      '<div class="panel">' +
        '<div class="panel-header"><span>预览（重新评分）与执行</span></div>' +
        '<div class="panel-body">' +
          '<div class="toolbar">' +
            "<label>层级</label>" +
            '<select class="v732-input" id="v732-revive-layer" style="width:110px">' + layerOpts + "</select>" +
            '<button class="btn btn-primary" id="v732-revive-preview">预览（重新评分）</button>' +
            '<button class="btn btn-danger" id="v732-revive-execute">执行</button>' +
          "</div>" +
          '<div class="v732-warn">test_mode 下「预览」不落任何状态变更；「执行」在 test_mode=1 时返回干跑（dry_run），' +
            "仅记录、不发送、不点击 BOSS 按钮。</div>" +
          '<div class="table-wrap"><table class="table"><thead><tr>' +
            "<th>选择</th><th>候选人</th><th>层级</th><th>旧分</th><th>新分</th>" +
            "<th>拟用话术草稿</th><th>冷却 / 上限校验</th><th>操作</th>" +
          "</tr></thead><tbody id=\"v732-revive-tbody\"></tbody></table></div>" +
        "</div>" +
      "</div>";
  }

  function strategyBlock(prefix, title, firstTouch) {
    var h = "" +
      '<div class="panel">' +
        '<div class="panel-header"><span>' + esc(title) + "</span></div>" +
        '<div class="panel-body">' +
          '<div class="v732-note">' + esc(firstTouch) + "</div>" +
          '<div class="v732-split"></div>' +
          '<div class="v732-form">' +
            inputField(prefix + "-score_threshold", "score_threshold", "number", "60") +
            inputField(prefix + "-per_run_cap", "per_run_cap", "number", "3") +
            inputField(prefix + "-daily_cap", "daily_cap", "number", "20") +
            inputField(prefix + "-resume_cap", "resume_cap", "number", "3") +
            inputField(prefix + "-reply_sla_minutes", "reply_sla_minutes", "number", "30") +
            selectField(prefix + "-greeting_mode", "greeting_mode",
              [["default", "默认"], ["custom", "自定义"], ["responsive", "响应型"]], "default") +
            '<div class="v732-field"><label>auto_send</label>' +
              '<span class="v732-check"><input type="checkbox" disabled> 固定 false，禁止编辑</span></div>' +
          "</div>" +
        "</div>" +
      "</div>";
    return h;
  }

  function channelsHtml() {
    return "" +
      '<div class="v732-banner">首触动作：推荐 = 打招呼破冰话术（草稿）；已投递 = 响应型话术（草稿）。' +
        "回复不占招呼额度。本页只生成草稿 / 配置，界面不含任何发送按钮。</div>" +
      '<div class="panel">' +
        '<div class="panel-header"><span>策略配置（GET / POST /api/boss/channels/config）</span>' +
          "<span>" +
            '<button class="btn btn-sm" id="v732-channels-refresh">重新读取</button> ' +
            '<button class="btn btn-sm btn-primary" id="v732-channels-save">保存策略配置</button>' +
          "</span></div>" +
        '<div class="panel-body"><div class="v732-note">recommend 与 delivered 为两套独立策略档；' +
          "auto_send 恒为 false 且不可编辑。</div></div>" +
      "</div>" +
      strategyBlock("v732c-recommend", "策略档：recommend（推荐）",
        "首触动作：打招呼破冰话术（草稿）；回复不占招呼额度。") +
      strategyBlock("v732c-delivered", "策略档：delivered（已投递）",
        "首触动作：响应型话术（草稿）；回复不占招呼额度。");
  }

  function reportHtml() {
    return "" +
      '<div class="v732-banner">真实账号验收标准：连跑 30 分钟，零发送 / 零写入 / 零 POST 到 zhipin.com。</div>' +
      '<div class="panel">' +
        '<div class="panel-header"><span>干跑汇总（GET /api/boss/guard/report）</span>' +
          '<button class="btn btn-sm" id="v732-report-refresh">刷新</button></div>' +
        '<div class="panel-body">' +
          '<div class="v732-stat-cards" id="v732-report-cards"></div>' +
          '<div class="v732-groups" id="v732-report-groups"></div>' +
        "</div>" +
      "</div>" +
      '<div class="panel">' +
        '<div class="panel-header"><span>最近 100 条 boss_guard_log</span></div>' +
        '<div class="table-wrap"><table class="table"><thead><tr>' +
          "<th>时间</th><th>拟执行动作</th><th>拦截原因</th><th>详情</th>" +
        "</tr></thead><tbody id=\"v732-report-tbody\"></tbody></table></div>" +
      "</div>";
  }

  function renderPanes() {
    $("v732-body-safe").innerHTML = safeHtml();
    $("v732-body-jobs").innerHTML = jobsHtml();
    $("v732-body-inbox").innerHTML = inboxHtml();
    $("v732-body-revive").innerHTML = reviveHtml();
    $("v732-body-channels").innerHTML = channelsHtml();
    $("v732-body-report").innerHTML = reportHtml();
  }

  /* =====================================================================
     Tab 1 安全底座
     ===================================================================== */
  function renderGuardState(s) {
    var kv = $("v732-safe-statekv");
    if (!kv) { return; }
    var html = "";
    html += kvItem("test_mode", s.test_mode
      ? '<span class="v732-pill danger">开（只读测试）</span>'
      : '<span class="v732-pill off">关</span>');
    html += kvItem("allow_resume_read", s.allow_resume_read
      ? '<span class="v732-pill on">开</span>'
      : '<span class="v732-pill off">关（D12 二级开关）</span>');
    html += kvItem("stopped", s.stopped
      ? '<span class="v732-pill danger">已急停</span>'
      : '<span class="v732-pill on">未急停</span>');
    html += kvItem("reason", esc(s.reason || "—"));
    html += kvItem("cooldown_until", esc(s.cooldown_until || "—"));
    kv.innerHTML = html;
  }

  function fillGuardForm(s) {
    var g = s.guard_config || s.config || {};
    setVal("v732g-test_mode", s.test_mode === undefined ? 1 : s.test_mode);
    setVal("v732g-allow_resume_read", s.allow_resume_read === undefined ? 0 : s.allow_resume_read);
    setVal("v732g-min_interval_sec", g.min_interval_sec === undefined ? 45 : g.min_interval_sec);
    setVal("v732g-max_interval_sec", g.max_interval_sec === undefined ? 180 : g.max_interval_sec);
    setVal("v732g-resume_cap", g.resume_cap === undefined ? 3 : g.resume_cap);
    setVal("v732g-daily_cap", g.daily_cap === undefined ? 20 : g.daily_cap);
    setVal("v732g-daily_action_cap", g.daily_action_cap === undefined ? 60 : g.daily_action_cap);
    setVal("v732g-work_start", g.work_start || "09:00");
    setVal("v732g-work_end", g.work_end || "18:00");
    setVal("v732g-risk_cooldown_min", g.risk_cooldown_min === undefined ? 60 : g.risk_cooldown_min);
    setVal("v732g-gray_ratio", ratioText(g.gray_ratio, "10,30,50,100"));
  }

  function collectGuardConfig() {
    return {
      test_mode: numVal("v732g-test_mode", 1),
      allow_resume_read: numVal("v732g-allow_resume_read", 0),
      guard_config: {
        min_interval_sec: numVal("v732g-min_interval_sec", 45),
        max_interval_sec: numVal("v732g-max_interval_sec", 180),
        resume_cap: numVal("v732g-resume_cap", 3),
        daily_cap: numVal("v732g-daily_cap", 20),
        daily_action_cap: numVal("v732g-daily_action_cap", 60),
        work_start: val("v732g-work_start") || "09:00",
        work_end: val("v732g-work_end") || "18:00",
        risk_cooldown_min: numVal("v732g-risk_cooldown_min", 60),
        gray_ratio: parseRatio(val("v732g-gray_ratio"))
      }
    };
  }

  function loadSafe() {
    setState("safe", "loading", "正在读取安全底座状态…");
    req(API.guardState, function (err, resp) {
      if (err) { setState("safe", "err", "读取失败：" + err.message); return; }
      var s = (resp && resp.data) || {};
      state.guardState = s;
      renderGuardState(s);
      fillGuardForm(s);
      setState("safe", "ok", "");
    });
  }

  function bindSafe() {
    $("v732-safe-refresh").onclick = loadSafe;
    $("v732-safe-save").onclick = function () {
      post(API.guardConfig, collectGuardConfig(), function (err, resp) {
        if (err) { setResult("safe", '<span class="v732-err">保存失败：' + esc(err.message) + "</span>", "err"); return; }
        writeFeedback("safe", resp, "保存配置");
        loadSafe();
      });
    };
    $("v732-safe-stop").onclick = function () {
      post(API.guardStop, { reason: "用户手动停止", cooldown_min: 60 }, function (err, resp) {
        if (err) { setResult("safe", '<span class="v732-err">停止失败：' + esc(err.message) + "</span>", "err"); return; }
        writeFeedback("safe", resp, "一键停止");
        loadSafe();
      });
    };
    $("v732-safe-resume").onclick = function () {
      post(API.guardResume, {}, function (err, resp) {
        if (err) { setResult("safe", '<span class="v732-err">解除急停失败：' + esc(err.message) + "</span>", "err"); return; }
        writeFeedback("safe", resp, "解除急停");
        loadSafe();
      });
    };
  }

  /* =====================================================================
     Tab 2 岗位同步
     ===================================================================== */
  function renderPostings(rows) {
    var tb = $("v732-jobs-tbody"), html = "", i;
    if (!rows.length) {
      tb.innerHTML = '<tr><td colspan="9" style="color:#909399;text-align:center;padding:22px">暂无职位数据</td></tr>';
      return;
    }
    for (i = 0; i < rows.length; i++) {
      var p = rows[i];
      var pid = pick(p, ["boss_job_id", "posting_id", "id"], "");
      var mapping = pick(p, ["mapping_status", "map_status"], "");
      var op = "—";
      if (mapping === "conflict") {
        op = '<div class="v732-actions">' +
          '<input class="v732-mini" id="v732-jobid-' + esc(pid) + '" placeholder="岗位ID">' +
          '<button class="btn btn-sm" data-job-link="' + esc(pid) + '">关联到此岗位</button>' +
          '<button class="btn btn-sm" data-job-new="' + esc(pid) + '">新建岗位</button>' +
          "</div>";
      }
      var comp = pick(p, ["field_completeness", "completeness", "complete_rate"], "—");
      html += "<tr>" +
        "<td>" + esc(pid) + "</td>" +
        "<td>" + esc(pick(p, ["title", "job_title"], "—")) + "</td>" +
        "<td>" + esc(pick(p, ["salary", "salary_text"], "—")) + "</td>" +
        "<td>" + esc(pick(p, ["city", "location"], "—")) + "</td>" +
        "<td>" + esc(pick(p, ["status", "state"], "—")) + "</td>" +
        "<td>" + esc(comp) + "</td>" +
        "<td>" + tagForMapping(mapping) + "</td>" +
        "<td>" + esc(pick(p, ["synced_at", "sync_time", "updated_at"], "—")) + "</td>" +
        "<td>" + op + "</td>" +
        "</tr>";
    }
    tb.innerHTML = html;

    bindAttr("v732-jobs-tbody", "data-job-link", function (b) {
      var id = b.getAttribute("data-job-link");
      var raw = val("v732-jobid-" + id);
      var jid = parseInt(raw, 10);
      if (isNaN(jid)) { toast("请先填写要关联的岗位 ID", true); return; }
      post(API.jobsConfirm + encodeURIComponent(id) + "/confirm", { job_id: jid }, function (err, resp) {
        if (err) { toast(err.message, true); return; }
        writeFeedback("jobs", resp, "关联到此岗位");
        loadPostings();
      });
    });
    bindAttr("v732-jobs-tbody", "data-job-new", function (b) {
      var id = b.getAttribute("data-job-new");
      post(API.jobsConfirm + encodeURIComponent(id) + "/confirm", { create_new: true }, function (err, resp) {
        if (err) { toast(err.message, true); return; }
        writeFeedback("jobs", resp, "新建岗位");
        loadPostings();
      });
    });
  }

  function renderSyncReport(rep) {
    var box = $("v732-jobs-report");
    if (!box) { return; }
    if (!rep) { box.innerHTML = '<div class="v732-note">尚未同步</div>'; return; }
    var created = pick(rep, ["created"], 0), updated = pick(rep, ["updated"], 0);
    var skipped = pick(rep, ["skipped"], 0), conflict = pick(rep, ["conflict"], 0);
    var failed = pick(rep, ["failed"], 0);
    var html = '<div class="v732-stat-cards">' +
      '<div class="stat-card"><div class="num">' + esc(created) + '</div><div class="label">created 新建</div></div>' +
      '<div class="stat-card blue"><div class="num">' + esc(updated) + '</div><div class="label">updated 更新</div></div>' +
      '<div class="stat-card gray"><div class="num">' + esc(skipped) + '</div><div class="label">skipped 跳过</div></div>' +
      '<div class="stat-card orange"><div class="num">' + esc(conflict) + '</div><div class="label">conflict 冲突</div></div>' +
      '<div class="stat-card red"><div class="num">' + esc(failed) + '</div><div class="label">failed 失败</div></div>' +
      "</div>";
    var details = listOf(rep, ["details", "items", "rows", "reasons", "records"]);
    if (details.length) {
      html += '<div class="v732-split"></div><div class="table-wrap"><table class="table"><thead><tr>' +
        "<th>条目 / BOSS 职位 ID</th><th>标题</th><th>结果</th><th>原因 reason</th>" +
        "</tr></thead><tbody>";
      for (var i = 0; i < details.length; i++) {
        var d = details[i];
        html += "<tr><td>" + esc(pick(d, ["boss_job_id", "id", "posting_id"], "—")) + "</td>" +
          "<td>" + esc(pick(d, ["title", "job_title"], "—")) + "</td>" +
          "<td>" + esc(pick(d, ["result", "status", "action"], "—")) + "</td>" +
          "<td>" + esc(pick(d, ["reason", "message", "detail"], "—")) + "</td></tr>";
      }
      html += "</tbody></table></div>";
    }
    box.innerHTML = html;
  }

  function loadPostings() {
    setState("jobs", "loading", "正在读取 BOSS 职位列表…");
    req(API.jobsPostings, function (err, resp) {
      if (err) { setState("jobs", "err", "读取失败：" + err.message); return; }
      var d = (resp && resp.data) || {};
      state.postings = listOf(d, ["postings", "items", "list", "rows"]);
      renderPostings(state.postings);
      setState("jobs", state.postings.length ? "ok" : "empty",
        state.postings.length ? "" : "暂无职位数据");
    });
  }

  function doSync() {
    setResult("jobs", "正在同步…", "");
    post(API.jobsSync, { postings: [] }, function (err, resp) {
      if (err) { setResult("jobs", '<span class="v732-err">同步失败：' + esc(err.message) + "</span>", "err"); return; }
      var d = (resp && resp.data) || {};
      var rep = d.report || d;
      renderSyncReport(rep);
      writeFeedback("jobs", resp, "读取插件缓存并同步");
      loadPostings();
    });
  }

  function bindJobs() {
    $("v732-jobs-sync").onclick = doSync;
    $("v732-jobs-refresh").onclick = loadPostings;
  }

  /* =====================================================================
     Tab 3 已投递
     ===================================================================== */
  function channelBtns(id) {
    return '<div class="v732-actions">' +
      '<button class="btn btn-sm v732-ch-btn" data-id="' + esc(id) + '" data-ch="delivered">确认为已投递</button>' +
      '<button class="btn btn-sm v732-ch-btn" data-id="' + esc(id) + '" data-ch="recommend">推荐</button>' +
      '<button class="btn btn-sm v732-ch-btn" data-id="' + esc(id) + '" data-ch="ignored">忽略</button>' +
      "</div>";
  }

  function renderInbox(rows) {
    var tb = $("v732-inbox-tbody"), html = "", unknownHtml = "", i, un = 0;
    if (!rows.length) {
      tb.innerHTML = '<tr><td colspan="10" style="color:#909399;text-align:center;padding:22px">暂无待处理投递</td></tr>';
    } else {
      for (i = 0; i < rows.length; i++) {
        var c = rows[i];
        var id = pick(c, ["id"], "");
        var ch = pick(c, ["source_channel", "channel"], "unknown");
        var name = pick(c, ["name", "candidate_name"], "—");
        var job = pick(c, ["communicate_job", "job_title", "position"], "—");
        var resume = pick(c, ["resume_in_hand", "has_resume", "resume_received"], false);
        var op = ch === "unknown" ? channelBtns(id) : "—";
        html += "<tr>" +
          '<td><input type="checkbox" class="v732-inbox-ck" data-id="' + esc(id) + '"></td>' +
          "<td>" + esc(name) + "</td>" +
          "<td>" + esc(job) + "</td>" +
          "<td>" + esc(pick(c, ["delivered_at", "apply_time", "created_at"], "—")) + "</td>" +
          "<td>" + esc(pick(c, ["unread", "unread_count"], 0)) + "</td>" +
          "<td>" + (resume ? '<span class="tag tag-green">已在手</span>' : '<span class="tag tag-gray">未在手</span>') + "</td>" +
          "<td>" + tagForChannel(ch) + "</td>" +
          "<td>" + esc(pick(c, ["score", "match_score"], "—")) + "</td>" +
          "<td>" + esc(pick(c, ["routing_suggestion", "suggestion", "split_advice"], "—")) + "</td>" +
          "<td>" + op + "</td>" +
          "</tr>";
        if (ch === "unknown") {
          un++;
          unknownHtml += '<div class="v732-split"></div><div class="v732-actions">' +
            '<b>' + esc(name) + "</b><span class=\"v732-note\"> · " + esc(job) + " · " +
            tagForChannel(ch) + "</span>" + channelBtns(id) + "</div>";
        }
      }
      tb.innerHTML = html;
    }
    $("v732-inbox-unknown").innerHTML = un
      ? '<div class="v732-warn">以下 ' + esc(un) + " 条来源待确认（unknown），禁止自动批量操作，请先确认渠道。</div>" + unknownHtml
      : '<div class="v732-note">暂无待确认来源</div>';

    bindAttr("v732-body-inbox", "data-ch", function (b) {
      var id = b.getAttribute("data-id"), ch = b.getAttribute("data-ch");
      post(API.inboxChannel, { id: id, channel: ch }, function (err, resp) {
        if (err) { toast(err.message, true); return; }
        writeFeedback("inbox", resp, "确认渠道为 " + ch);
        loadInbox();
      });
    });
  }

  function loadInbox() {
    setState("inbox", "loading", "正在读取已投递 / 待处理列表…");
    req(API.inboxPending, function (err, resp) {
      if (err) { setState("inbox", "err", "读取失败：" + err.message); return; }
      var d = (resp && resp.data) || {};
      state.inbox = listOf(d, ["pending", "items", "list", "rows", "candidates"]);
      renderInbox(state.inbox);
      setState("inbox", state.inbox.length ? "ok" : "empty",
        state.inbox.length ? "" : "暂无待处理投递");
    });
  }

  function bindInbox() {
    $("v732-inbox-refresh").onclick = loadInbox;
    $("v732-inbox-mark").onclick = function () {
      var ids = checkedIds("v732-inbox-tbody", "v732-inbox-ck");
      if (!ids.length) { toast("请先勾选要标记的行", true); return; }
      post(API.inboxMark, { ids: ids }, function (err, resp) {
        if (err) { toast(err.message, true); return; }
        writeFeedback("inbox", resp, "标记已处理（红点清零）");
        loadInbox();
      });
    };
  }

  /* =====================================================================
     Tab 4 待恢复
     ===================================================================== */
  function renderReviveScan(d) {
    var box = $("v732-revive-cards");
    if (!box) { return; }
    var layers = ["R1", "R2", "R3", "R4", "R5"], html = "", i;
    var counts = d.counts || d.layers_by_name || d || {};
    var layerArr = d.layers;
    for (i = 0; i < layers.length; i++) {
      var n = 0;
      if (layerArr && typeof layerArr.length === "number") {
        for (var j = 0; j < layerArr.length; j++) {
          if (pick(layerArr[j], ["layer", "name"], "") === layers[i]) {
            n = pick(layerArr[j], ["count", "total", "num"], 0); break;
          }
        }
      } else {
        n = counts[layers[i]] === undefined ? 0 : counts[layers[i]];
      }
      var extra = layers[i] === "R5" ? "（永久排除）" : "";
      var cls = layers[i] === "R5" ? "red" : (layers[i] === "R1" ? "" : "blue");
      html += '<div class="stat-card ' + cls + '"><div class="num">' + esc(n) +
        '</div><div class="label">' + layers[i] + esc(extra) + "</div></div>";
    }
    box.innerHTML = html;
  }

  function renderReviveRows(rows, layer) {
    var tb = $("v732-revive-tbody"), html = "", i;
    state.reviveRows = rows;
    if (!rows.length) {
      tb.innerHTML = '<tr><td colspan="8" style="color:#909399;text-align:center;padding:22px">该层级暂无可预览候选人</td></tr>';
      return;
    }
    for (i = 0; i < rows.length; i++) {
      var r = rows[i];
      var id = pick(r, ["id", "candidate_id"], "");
      var check = pick(r, ["guard_check", "cooldown_check", "limit_check", "check_result"], "—");
      if (check && typeof check === "object") { check = check.ok + " / " + (check.reason || ""); }
      html += "<tr>" +
        '<td><input type="checkbox" class="v732-revive-ck" data-id="' + esc(id) + '"></td>' +
        "<td>" + esc(pick(r, ["name", "candidate_name"], "—")) + "</td>" +
        "<td>" + esc(pick(r, ["layer"], layer)) + "</td>" +
        "<td>" + esc(pick(r, ["old_score", "score_old"], "—")) + "</td>" +
        "<td>" + esc(pick(r, ["new_score", "score_new"], "—")) + "</td>" +
        "<td>" + esc(pick(r, ["draft", "greeting_draft", "script_draft"], "—")) + "</td>" +
        "<td>" + esc(check) + "</td>" +
        '<td><div class="v732-actions">' +
          '<input class="v732-mini" id="v732-revive-reason-' + esc(id) + '" placeholder="原因" style="width:110px">' +
          '<button class="btn btn-sm" data-exclude="' + esc(id) + '">加入不恢复名单</button>' +
        "</div></td>" +
        "</tr>";
    }
    tb.innerHTML = html;

    bindAttr("v732-revive-tbody", "data-exclude", function (b) {
      var id = b.getAttribute("data-exclude");
      var reason = val("v732-revive-reason-" + id) || "用户手动排除";
      post(API.reviveExclude, { id: id, reason: reason }, function (err, resp) {
        if (err) { toast(err.message, true); return; }
        writeFeedback("revive", resp, "加入不恢复名单");
      });
    });
  }

  function loadReviveScan() {
    req(API.reviveScan, function (err, resp) {
      if (err) { setResult("revive", '<span class="v732-err">扫描读取失败：' + esc(err.message) + "</span>", "err"); return; }
      renderReviveScan((resp && resp.data) || {});
    });
  }

  function loadRevive() {
    setState("revive", "loading", "正在扫描待恢复分层…");
    loadReviveScan();
    doPreview();
  }

  function doPreview() {
    var layer = val("v732-revive-layer") || "R3";
    setState("revive", "loading", "正在预览 " + layer + "（重新评分，不落任何状态变更）…");
    req(API.revivePreview + "?layer=" + encodeURIComponent(layer), function (err, resp) {
      if (err) { setState("revive", "err", "预览失败：" + err.message); return; }
      var d = (resp && resp.data) || {};
      var rows = listOf(d, ["items", "preview", "candidates", "rows", "list"]);
      renderReviveRows(rows, layer);
      setState("revive", rows.length ? "ok" : "empty",
        rows.length ? "预览不落任何状态变更（test_mode）" : "该层级暂无可预览候选人");
      setResult("revive", '<span class="v732-ok">预览完成：' + esc(rows.length) +
        " 条；预览不落任何状态变更。</span>", "ok");
    });
  }

  function bindRevive() {
    $("v732-revive-scan").onclick = loadRevive;
    $("v732-revive-preview").onclick = doPreview;
    $("v732-revive-execute").onclick = function () {
      var ids = checkedIds("v732-revive-tbody", "v732-revive-ck");
      if (!ids.length) { toast("请先勾选要执行的候选人", true); return; }
      var layer = val("v732-revive-layer") || "R3";
      post(API.reviveExecute, { ids: ids, layer: layer }, function (err, resp) {
        if (err) { toast(err.message, true); return; }
        writeFeedback("revive", resp, "执行待恢复（" + layer + "）");
      });
    };
  }

  /* =====================================================================
     Tab 5 策略配置
     ===================================================================== */
  function fillStrategy(prefix, cfg) {
    cfg = cfg || {};
    setVal(prefix + "-score_threshold", cfg.score_threshold === undefined ? 60 : cfg.score_threshold);
    setVal(prefix + "-per_run_cap", cfg.per_run_cap === undefined ? 3 : cfg.per_run_cap);
    setVal(prefix + "-daily_cap", cfg.daily_cap === undefined ? 20 : cfg.daily_cap);
    setVal(prefix + "-resume_cap", cfg.resume_cap === undefined ? 3 : cfg.resume_cap);
    setVal(prefix + "-reply_sla_minutes", cfg.reply_sla_minutes === undefined ? 30 : cfg.reply_sla_minutes);
    setVal(prefix + "-greeting_mode", cfg.greeting_mode || "default");
  }
  function collectStrategy(prefix) {
    return {
      score_threshold: numVal(prefix + "-score_threshold", 60),
      per_run_cap: numVal(prefix + "-per_run_cap", 3),
      daily_cap: numVal(prefix + "-daily_cap", 20),
      resume_cap: numVal(prefix + "-resume_cap", 3),
      reply_sla_minutes: numVal(prefix + "-reply_sla_minutes", 30),
      greeting_mode: val(prefix + "-greeting_mode") || "default",
      auto_send: false
    };
  }
  function loadChannels() {
    setState("channels", "loading", "正在读取策略配置…");
    req(API.channelsCfg, function (err, resp) {
      if (err) { setState("channels", "err", "读取失败：" + err.message); return; }
      var d = (resp && resp.data) || {};
      var cfg = d.config || d;
      state.channelsConfig = cfg;
      fillStrategy("v732c-recommend", cfg.recommend || {});
      fillStrategy("v732c-delivered", cfg.delivered || {});
      setState("channels", "ok", "");
    });
  }
  function bindChannels() {
    $("v732-channels-refresh").onclick = loadChannels;
    $("v732-channels-save").onclick = function () {
      var body = {
        recommend: collectStrategy("v732c-recommend"),
        delivered: collectStrategy("v732c-delivered")
      };
      post(API.channelsCfg, body, function (err, resp) {
        if (err) { setResult("channels", '<span class="v732-err">保存失败：' + esc(err.message) + "</span>", "err"); return; }
        writeFeedback("channels", resp, "保存策略配置");
      });
    };
  }

  /* =====================================================================
     Tab 6 干跑报告
     ===================================================================== */
  function renderReport(d) {
    var logs = listOf(d, ["logs", "records", "items", "rows"]).slice(0, 100);
    var byGroup = d.by_blocked_by || d.blocked_by_groups || null;
    var groups = {}, i;
    if (!byGroup) {
      for (i = 0; i < logs.length; i++) {
        var k = pick(logs[i], ["blocked_by", "blocker"], "unknown");
        groups[k] = (groups[k] || 0) + 1;
      }
      byGroup = groups;
    }
    var total = pick(d, ["total", "total_blocked", "blocked_total"], logs.length);
    var zero = d.zero_send_assert;
    var zeroHtml;
    if (zero === true || zero === "true" || zero === 1) {
      zeroHtml = '<span class="v732-pill on">零发送断言：通过</span>';
    } else if (zero === false || zero === "false" || zero === 0) {
      zeroHtml = '<span class="v732-pill danger">零发送断言：未通过</span>';
    } else {
      zeroHtml = '<span class="v732-pill off">零发送断言：未上报</span>';
    }
    $("v732-report-cards").innerHTML =
      '<div class="stat-card red"><div class="num">' + esc(total) + '</div><div class="label">拦截总数</div></div>' +
      '<div class="stat-card blue"><div class="num">' + esc(logs.length) + '</div><div class="label">日志条数（最近 100）</div></div>' +
      '<div class="stat-card"><div class="num" style="font-size:16px;padding:6px 0">' + zeroHtml + '</div><div class="label">零发送 / 零写入 / 零 POST</div></div>';
    var gh = "按 blocked_by 分组计数：";
    var any = false;
    for (var key in byGroup) {
      if (byGroup.hasOwnProperty(key)) {
        any = true;
        gh += '<span class="grp">' + esc(key) + "：<b>" + esc(byGroup[key]) + "</b></span>";
      }
    }
    if (!any) { gh += '<span class="grp">暂无分组数据</span>'; }
    $("v732-report-groups").innerHTML = gh;

    var tb = $("v732-report-tbody"), html = "";
    if (!logs.length) {
      tb.innerHTML = '<tr><td colspan="4" style="color:#909399;text-align:center;padding:22px">暂无 boss_guard_log 记录</td></tr>';
      return;
    }
    for (i = 0; i < logs.length; i++) {
      var r = logs[i];
      html += "<tr>" +
        "<td>" + esc(pick(r, ["ts", "time", "created_at", "logged_at"], "—")) + "</td>" +
        "<td>" + esc(pick(r, ["intended_action", "action", "action_type"], "—")) + "</td>" +
        "<td>" + esc(pick(r, ["blocked_by", "block_reason", "reason"], "—")) + "</td>" +
        "<td>" + esc(pick(r, ["detail", "message", "context"], "—")) + "</td>" +
        "</tr>";
    }
    tb.innerHTML = html;
  }
  function loadReport() {
    setState("report", "loading", "正在读取干跑报告…");
    req(API.guardReport, function (err, resp) {
      if (err) { setState("report", "err", "读取失败：" + err.message); return; }
      renderReport((resp && resp.data) || {});
      setState("report", "ok", "");
    });
  }
  function bindReport() { $("v732-report-refresh").onclick = loadReport; }

  /* =====================================================================
     Tab 切换 / 导航 / 初始化
     ===================================================================== */
  var loaders = {
    safe: loadSafe,
    jobs: loadPostings,
    inbox: loadInbox,
    revive: loadRevive,
    channels: loadChannels,
    report: loadReport
  };

  function loadCurrent() {
    var f = loaders[state.activeTab];
    if (f) { f(); state.loaded[state.activeTab] = true; }
  }

  function switchV732Tab(key) {
    if (!loaders[key]) { return; }
    state.activeTab = key;
    var tabs = $("v732Tabs").getElementsByTagName("button"), i;
    for (i = 0; i < tabs.length; i++) {
      tabs[i].className = tabs[i].getAttribute("data-tab") === key ? "v732-tab active" : "v732-tab";
    }
    var panes = document.querySelectorAll(".v732-pane");
    for (i = 0; i < panes.length; i++) {
      panes[i].className = panes[i].id === "v732-pane-" + key ? "v732-pane active" : "v732-pane";
    }
    if (!state.loaded[key]) { loadCurrent(); }
  }

  function bindTabs() {
    var tabs = $("v732Tabs").getElementsByTagName("button"), i;
    for (i = 0; i < tabs.length; i++) {
      (function (t) {
        t.onclick = function () { switchV732Tab(t.getAttribute("data-tab")); };
      })(tabs[i]);
    }
  }

  function isPageActive() {
    var p = $("page-boss732");
    return !!(p && (" " + p.className + " ").indexOf(" active ") >= 0);
  }

  function bindNav() {
    var tabs = document.querySelectorAll(".nav-tab"), i;
    for (i = 0; i < tabs.length; i++) {
      if (tabs[i].getAttribute("data-page") === "boss732") {
        tabs[i].addEventListener("click", function () {
          if (!state.loaded[state.activeTab]) { loadCurrent(); }
        });
      }
    }
  }

  function bindStatic() {
    bindSafe();
    bindJobs();
    bindInbox();
    bindRevive();
    bindChannels();
    bindReport();
  }

  function init() {
    if (!$("page-boss732") || !$("v732Tabs")) { return; }
    renderPanes();
    bindStatic();
    bindTabs();
    bindNav();
    // 默认选中 Tab 1「安全底座」
    switchV732Tab("safe");
    // 若通过 #boss732 直接进入，或页面已处于激活态，则立即加载数据
    if (isPageActive() || window.location.hash === "#boss732") {
      if (!state.loaded[state.activeTab]) { loadCurrent(); }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
