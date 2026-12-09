/* ==========================================================================
   AI 招聘助手 V7.3 —— 前端逻辑
   ES5 严格模式：无箭头函数 / let / const / 模板字符串 / fetch，
   兼容 Windows 7 上的旧版 Edge 与 IE11（不使用 Promise，统一回调）。
   依赖：无（app.js 的导航切换只需页面 id 为 page-ai）。
   ========================================================================== */
(function () {
  "use strict";

  var state = {
    jobKey: "通用",
    jobs: [],
    config: null,
    lastLogId: 0,
    timer: null,
    loaded: false,
    running: false
  };

  function $(id) { return document.getElementById(id); }
  function val(id) { var e = $(id); return e ? e.value : ""; }
  function setVal(id, v) { var e = $(id); if (e) { e.value = (v === null || v === undefined) ? "" : v; } }
  function ck(id) { var e = $(id); return !!(e && e.checked); }
  function setCk(id, v) { var e = $(id); if (e) { e.checked = !!v; } }
  function num(id, d) { var n = parseInt(val(id), 10); return isNaN(n) ? d : n; }

  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(msg, isError) {
    var t = $("aiToast");
    if (!t) { return; }
    t.innerHTML = esc(msg);
    t.className = "ai-toast is-show" + (isError ? " is-error" : "");
    if (t._timer) { clearTimeout(t._timer); }
    t._timer = setTimeout(function () { t.className = "ai-toast"; }, 2800);
  }

  /* ---------- 请求封装（回调式，零依赖） ---------- */
  function req(path, opts, cb) {
    opts = opts || {};
    cb = cb || function () {};
    var xhr = new XMLHttpRequest();
    try {
      xhr.open(opts.method || "GET", path, true);
    } catch (e) { cb(new Error("请求地址无效")); return; }
    if (opts.body !== undefined) {
      xhr.setRequestHeader("Content-Type", "application/json; charset=utf-8");
    }
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) { return; }
      var data = null;
      try { data = JSON.parse(xhr.responseText); } catch (e) { data = null; }
      if (xhr.status >= 200 && xhr.status < 300 && data) {
        if (data.success === false) { cb(new Error(data.error || "请求失败")); }
        else { cb(null, data); }
      } else {
        cb(new Error((data && data.error) || ("服务返回 " + xhr.status)));
      }
    };
    xhr.onerror = function () { cb(new Error("无法连接本地服务，请确认平台 EXE 正在运行")); };
    try { xhr.send(opts.body !== undefined ? opts.body : null); }
    catch (e) { cb(e); }
  }

  function post(path, obj, cb) {
    req(path, { method: "POST", body: JSON.stringify(obj || {}) }, cb);
  }

  function isActive() {
    var p = $("page-ai");
    return p && p.className.indexOf("active") >= 0;
  }

  /* ---------- 配置：DOM → 完整配置对象 ---------- */
  function collect() {
    var c = state.config || {};
    c.job_key = state.jobKey;
    c.requirements = {
      salary_min: val("aiSalaryMin"), salary_max: val("aiSalaryMax"),
      education: val("aiEducation"), gender: val("aiGender"),
      exp_min: val("aiExpMin"), exp_max: val("aiExpMax"),
      age_min: val("aiAgeMin"), age_max: val("aiAgeMax"),
      activity: val("aiActivity"), skills: val("aiSkills"), notes: val("aiNotes")
    };
    c.scoring = {
      enabled: ck("aiScoreEnabled"), threshold: num("aiThreshold", 60),
      greeting_mode: val("aiGreetingMode"),
      greeting_custom: val("aiGreetingCustom"), append_text: val("aiAppendText")
    };
    c.auto_reply = {
      enabled: ck("aiReplyEnabled"), auto_send: ck("aiAutoSend"),
      followup_enabled: ck("aiFollowupEnabled"),
      followup_hours: num("aiFollowupHours", 2), followup_text: val("aiFollowupText")
    };
    c.instructions = { extra: val("aiExtraRules"), miss: val("aiMissRules") };
    var want = [], stopKinds = [];
    if (ck("aiWantWechat")) { want.push("wechat"); }
    if (ck("aiWantPhone")) { want.push("phone"); }
    if (ck("aiWantResume")) { want.push("resume"); }
    if (ck("aiStopWechat")) { stopKinds.push("wechat"); }
    if (ck("aiStopPhone")) { stopKinds.push("phone"); }
    if (ck("aiStopResume")) { stopKinds.push("resume"); }
    c.exchange = {
      enabled: ck("aiExchangeEnabled"), want: want,
      threshold: val("aiExchangeThreshold"),
      stop_on_receive: val("aiStopOnReceive") === "1", stop_kinds: stopKinds
    };
    c.interview = { enabled: ck("aiInterviewEnabled") };
    if (!c.model) { c.model = { name: "deepseek-chat", max_tokens: 2000 }; }
    return c;
  }

  /* ---------- 配置：完整配置对象 → DOM ---------- */
  function fill(c) {
    state.config = c;
    var r = c.requirements || {}, s = c.scoring || {}, a = c.auto_reply || {},
        ins = c.instructions || {}, ex = c.exchange || {}, iv = c.interview || {};
    setVal("aiSalaryMin", r.salary_min); setVal("aiSalaryMax", r.salary_max);
    setVal("aiEducation", r.education || "不限"); setVal("aiGender", r.gender || "不限");
    setVal("aiExpMin", r.exp_min); setVal("aiExpMax", r.exp_max);
    setVal("aiAgeMin", r.age_min); setVal("aiAgeMax", r.age_max);
    setVal("aiActivity", r.activity || "不限");
    setVal("aiSkills", r.skills); setVal("aiNotes", r.notes);
    setCk("aiScoreEnabled", s.enabled !== false);
    setVal("aiThreshold", s.threshold === undefined ? 60 : s.threshold);
    setVal("aiGreetingMode", s.greeting_mode || "default");
    setVal("aiGreetingCustom", s.greeting_custom);
    setVal("aiAppendText", s.append_text);
    setCk("aiReplyEnabled", !!a.enabled);
    setCk("aiAutoSend", !!a.auto_send);
    setCk("aiFollowupEnabled", !!a.followup_enabled);
    setVal("aiFollowupHours", a.followup_hours || 2);
    setVal("aiFollowupText", a.followup_text);
    setVal("aiExtraRules", ins.extra);
    setVal("aiMissRules", ins.miss || "可以发一份简历，让我们领导看一下，合适会联系您。");
    setCk("aiExchangeEnabled", !!ex.enabled);
    var want = ex.want || [], stopKinds = ex.stop_kinds || ["wechat", "phone"];
    setCk("aiWantWechat", want.indexOf("wechat") >= 0);
    setCk("aiWantPhone", want.indexOf("phone") >= 0);
    setCk("aiWantResume", want.indexOf("resume") >= 0);
    setCk("aiStopWechat", stopKinds.indexOf("wechat") >= 0);
    setCk("aiStopPhone", stopKinds.indexOf("phone") >= 0);
    setCk("aiStopResume", stopKinds.indexOf("resume") >= 0);
    setVal("aiExchangeThreshold", ex.threshold || "asked");
    setVal("aiStopOnReceive", ex.stop_on_receive === false ? "0" : "1");
    setCk("aiInterviewEnabled", !!iv.enabled);
  }

  function fillJobs(jobs) {
    state.jobs = jobs || [];
    var html = "", i;
    for (i = 0; i < state.jobs.length; i++) {
      html += '<option value="' + esc(state.jobs[i]) + '">' + esc(state.jobs[i]) + "</option>";
    }
    $("aiJobSelect").innerHTML = html;
    $("aiKbJobSelect").innerHTML = html;
    $("aiJobSelect").value = state.jobKey;
    $("aiKbJobSelect").value = state.jobKey;
  }

  /* ---------- 状态 / 岗位配置 ---------- */
  function loadStatus(cb) {
    req("/api/ai/status", {}, function (err, d) {
      if (err) { toast(err.message, true); if (cb) { cb(err); } return; }
      var s = d.data || {};
      $("aiTodayCount").innerHTML = esc(s.today_count || 0);
      $("aiKbCount").innerHTML = esc(s.knowledge_docs || 0);
      $("aiContactCount").innerHTML = esc(s.contacts || 0);
      setVal("aiModelName", s.model_name);
      setVal("aiModelTokens", s.max_tokens);
      setVal("aiModelBase", s.model_base);
      var pill = $("aiModelState");
      pill.innerHTML = s.model_connected ? "智能模型服务（已连接）" : "本地规则话术（未配置 Key）";
      pill.className = "ai-pill" + (s.model_connected ? "" : " is-off");
      $("aiRunMeta").innerHTML = "今日 " + esc(s.today_count || 0) + " 人 · V" +
        esc(s.version) + " · 端口 " + esc(s.port);
      $("aiPortInfo").innerHTML = "当前服务端口 <b>" + esc(s.port) +
        "</b>（8000 被占用时自动切换）。Edge 插件会按顺序自动探测。";
      state.running = !!s.running;
      renderRunState();
      if (cb) { cb(null, s); }
    });
  }

  function renderRunState() {
    var el = $("aiRunState"), ls = $("aiLogState");
    el.innerHTML = state.running ? "● 自动运行中" : "○ 已停止";
    el.className = "ai-run-state" + (state.running ? " is-on" : "");
    ls.innerHTML = state.running ? "运行中" : "等待运行";
  }

  function loadJobs(cb) {
    req("/api/ai/jobs", {}, function (err, d) {
      if (err) { toast(err.message, true); return; }
      fillJobs((d.data || {}).jobs || []);
      if (cb) { cb(); }
    });
  }

  function loadConfig(cb) {
    req("/api/ai/config?job_key=" + encodeURIComponent(state.jobKey), {},
      function (err, d) {
        if (err) { toast(err.message, true); return; }
        fill((d.data || {}).config || {});
        loadKnowledge();
        if (cb) { cb(); }
      });
  }

  function saveConfig(label, cb) {
    var cfg = collect();
    post("/api/ai/config", { job_key: state.jobKey, config: cfg }, function (err, d) {
      if (err) { toast(label + "保存失败：" + err.message, true); return; }
      state.config = (d.data || {}).config || cfg;
      toast(label + "已保存");
      loadStatus();
      if (cb) { cb(); }
    });
  }

  /* ---------- 知识库 ---------- */
  function loadKnowledge() {
    req("/api/ai/knowledge?job_key=" + encodeURIComponent(state.jobKey), {},
      function (err, d) {
        if (err) { return; }
        var docs = (d.data || {}).docs || [], html = "", i, total = 0;
        for (i = 0; i < docs.length; i++) {
          total += (docs[i].chunks || 0);
          html += '<div class="ai-docitem"><span class="ai-docname">' + esc(docs[i].filename) +
            '</span><span class="ai-docmeta">' + esc(docs[i].chunks) + " 块 · " +
            esc(Math.round((docs[i].size || 0) / 1024)) + "KB · " + esc(docs[i].created_at) +
            '</span><button type="button" data-docid="' + esc(docs[i].id) +
            '">删除</button></div>';
        }
        if (!docs.length) {
          html = '<div class="ai-drop" style="margin-top:0">该岗位还没有上传知识库文档</div>';
        }
        $("aiKbDocs").innerHTML = html;
        $("aiKbChunkCount").innerHTML = total + " 块";
        var btns = $("aiKbDocs").getElementsByTagName("button"), j;
        for (j = 0; j < btns.length; j++) {
          btns[j].onclick = (function (id) {
            return function () { deleteDoc(id); };
          })(btns[j].getAttribute("data-docid"));
        }
      });
  }

  function deleteDoc(id) {
    post("/api/ai/knowledge/delete", { id: id }, function (err) {
      if (err) { toast("删除失败：" + err.message, true); return; }
      toast("知识库文档已删除");
      loadKnowledge(); loadStatus(); pollLogs();
    });
  }

  function uploadKb() {
    var f = $("aiKbFile"), msg = $("aiKbUploadMsg");
    if (!f || !f.files || !f.files.length) { toast("请先选择文件", true); return; }
    var file = f.files[0], jobKey = val("aiKbJobSelect") || "通用";
    if (file.size > 2 * 1024 * 1024) { toast("文件超过 2MB 上限", true); return; }
    var fd = new FormData();
    fd.append("file", file);
    fd.append("job_key", jobKey);
    msg.innerHTML = "正在上传并切分…";
    var xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/ai/knowledge/upload", true);
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) { return; }
      var d = null;
      try { d = JSON.parse(xhr.responseText); } catch (e) { d = null; }
      msg.innerHTML = "";
      if (d && d.success) {
        toast("上传成功，切分 " + d.data.chunks + " 块");
        f.value = "";
        if (jobKey === state.jobKey) { loadKnowledge(); }
        loadStatus(); pollLogs();
      } else {
        toast("上传失败：" + ((d && d.error) || ("服务返回 " + xhr.status)), true);
      }
    };
    xhr.onerror = function () { msg.innerHTML = ""; toast("无法连接本地服务", true); };
    xhr.send(fd);
  }

  function previewKb() {
    var q = val("aiKbQuery");
    if (!q) { toast("请输入测试问题", true); return; }
    post("/api/ai/knowledge/preview", { job_key: state.jobKey, query: q },
      function (err, d) {
        if (err) { toast(err.message, true); return; }
        var hits = (d.data || {}).hits || [], html = "", i;
        html += "<b>共 " + esc((d.data || {}).total_chunks || 0) + " 块，命中 " + hits.length + " 块</b>";
        for (i = 0; i < hits.length; i++) {
          html += '<div class="ai-hit">[' + esc(hits[i].score) + " 分] " + esc(hits[i].text) + "</div>";
        }
        if (!hits.length) { html += "<div>未命中，回复将使用「未命中指令」。</div>"; }
        var p = $("aiKbPreview");
        p.innerHTML = html;
        p.className = "ai-preview is-show";
      });
  }

  /* ---------- 联系方式 ---------- */
  function loadContacts() {
    var f = val("aiContactFilter"), url = "/api/ai/contacts?";
    if (f && f !== "全部") { url += "kind=" + encodeURIComponent(f) + "&"; }
    req(url, {}, function (err, d) {
      if (err) { return; }
      var rows = (d.data || {}).contacts || [], html = "", i;
      for (i = 0; i < rows.length; i++) {
        html += "<tr><td>" + esc(rows[i].name) + "</td><td>" + esc(rows[i].job_key) +
          "</td><td>" + esc(rows[i].kind_cn) + "</td><td>" + esc(rows[i].value) +
          "</td><td>" + esc(rows[i].created_at) + "</td></tr>";
      }
      if (!rows.length) { html = '<tr><td colspan="5" class="ai-empty">暂无记录</td></tr>'; }
      $("aiContactTable").innerHTML = html;
    });
  }

  /* ---------- 运行日志 ---------- */
  function appendLogs(logs) {
    var box = $("aiLogConsole"), html = "", i, r;
    for (i = 0; i < logs.length; i++) {
      r = logs[i];
      var cls = "ai-loglevel";
      if (r.level === "guard" || r.level === "error") { cls += " is-error"; }
      else if (r.level === "greet" || r.level === "reply") { cls += " is-greet"; }
      html += '<div class="ai-logrow"><span class="ai-logtime">[' + esc(r.ts) +
        ']</span> <span class="' + cls + '">' + esc(r.level) + "</span> " +
        esc(r.message) + (r.candidate ? " · " + esc(r.candidate) : "") + "</div>";
    }
    if (html) {
      if (box.innerHTML.indexOf("ai-logempty") >= 0) { box.innerHTML = ""; }
      var atBottom = (box.scrollHeight - box.scrollTop - box.clientHeight) < 40;
      box.innerHTML += html;
      if (atBottom) { box.scrollTop = box.scrollHeight; }
    }
  }

  function pollLogs() {
    if (!isActive()) { return; }
    req("/api/ai/logs?since_id=" + state.lastLogId + "&limit=120", {},
      function (err, d) {
        if (err) { return; }
        var logs = (d.data || {}).logs || [];
        if (logs.length) {
          appendLogs(logs);
          state.lastLogId = (d.data || {}).last_id || state.lastLogId;
        }
        state.running = !!(d.data || {}).running;
        renderRunState();
      });
  }

  function loadAll() {
    loadStatus(function () {
      if (!state.loaded) {
        state.loaded = true;
        $("aiLogConsole").innerHTML = '<div class="ai-logempty">等待运行日志…（点击右侧「开始运行」后，插件动作会实时写到这里）</div>';
        pollLogs();
      }
    });
    loadJobs();
    loadConfig();
    loadContacts();
    if (!state.timer) {
      state.timer = setInterval(function () {
        if (!isActive()) { return; }
        pollLogs();
        loadStatus();
      }, 3000);
    }
  }

  /* ---------- 事件绑定 ---------- */
  function bind() {
    var tab = null, tabs = document.querySelectorAll(".nav-tab"), i;
    for (i = 0; i < tabs.length; i++) {
      if (tabs[i].getAttribute("data-page") === "ai") { tab = tabs[i]; }
    }
    if (tab) {
      tab.addEventListener("click", function () { loadAll(); });
    }

    $("aiJobSelect").addEventListener("change", function () {
      state.jobKey = val("aiJobSelect");
      $("aiKbJobSelect").value = state.jobKey;
      loadConfig();
    });

    $("aiBtnSaveReq").addEventListener("click", function () { saveConfig("招聘要求"); });
    $("aiBtnSaveScore").addEventListener("click", function () { saveConfig("评分设置"); });
    $("aiBtnSaveReply").addEventListener("click", function () { saveConfig("自动回复设置"); });
    $("aiBtnSaveInstructions").addEventListener("click", function () { saveConfig("指令"); });
    $("aiBtnSaveExchange").addEventListener("click", function () { saveConfig("交换设置"); });
    $("aiBtnSaveInterview").addEventListener("click", function () { saveConfig("邀约设置"); });
    $("aiBtnSaveAll").addEventListener("click", function () { saveConfig("全部配置"); });

    $("aiBtnResetReq").addEventListener("click", function () {
      // 只清空招聘要求区块，其余设置保持当前表单值不变
      setVal("aiSalaryMin", ""); setVal("aiSalaryMax", "");
      setVal("aiEducation", "不限"); setVal("aiGender", "不限");
      setVal("aiExpMin", ""); setVal("aiExpMax", "");
      setVal("aiAgeMin", ""); setVal("aiAgeMax", "");
      setVal("aiActivity", "不限"); setVal("aiSkills", ""); setVal("aiNotes", "");
      toast("招聘要求已清空，点「保存招聘要求」后生效");
    });

    $("aiBtnDeleteConfig").addEventListener("click", function () {
      if (state.jobKey === "通用") { toast("通用配置不能删除", true); return; }
      post("/api/ai/config/delete", { job_key: state.jobKey }, function (err) {
        if (err) { toast(err.message, true); return; }
        toast("已删除该岗位配置");
        state.jobKey = "通用";
        $("aiJobSelect").value = "通用";
        loadConfig();
      });
    });

    $("aiBtnRecommended").addEventListener("click", function () {
      req("/api/ai/rules", {}, function (err, d) {
        if (err) { toast(err.message, true); return; }
        setVal("aiExtraRules", (d.data || {}).rules || "");
        toast("已填入推荐版 11 条补充指令，请点「保存指令」");
      });
    });
    $("aiBtnClearRules").addEventListener("click", function () {
      setVal("aiExtraRules", ""); toast("已清空，请点「保存指令」");
    });

    $("aiBtnUpload").addEventListener("click", uploadKb);
    $("aiBtnKbPreview").addEventListener("click", previewKb);
    var drop = $("aiKbDrop");
    if (drop) {
      drop.addEventListener("dragover", function (e) {
        e.preventDefault(); drop.className = "ai-drop is-over";
      });
      drop.addEventListener("dragleave", function () { drop.className = "ai-drop"; });
      drop.addEventListener("drop", function (e) {
        e.preventDefault(); drop.className = "ai-drop";
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
          $("aiKbFile").files = e.dataTransfer.files;
          uploadKb();
        }
      });
    }

    $("aiBtnRefreshContacts").addEventListener("click", loadContacts);
    $("aiContactFilter").addEventListener("change", loadContacts);
    $("aiBtnExportCsv").addEventListener("click", function () {
      window.location.href = "/api/ai/contacts/export";
      toast("CSV 已开始下载（Excel 可直接打开）");
    });

    $("aiBtnRun").addEventListener("click", function () {
      post("/api/ai/run", { action: "start", job_key: state.jobKey }, function (err) {
        if (err) { toast(err.message, true); return; }
        state.running = true; renderRunState();
        toast("已开始运行，Edge 插件会读取该状态");
        pollLogs(); loadStatus();
      });
    });
    $("aiBtnStop").addEventListener("click", function () {
      post("/api/ai/run", { action: "stop" }, function (err) {
        if (err) { toast(err.message, true); return; }
        state.running = false; renderRunState();
        toast("已停止");
        pollLogs(); loadStatus();
      });
    });

    // 刷新后若 URL 锚指向 AI 助手页，直接初始化
    if (window.location.hash === "#ai" || isActive()) { loadAll(); }
  }

  bind();
})();
