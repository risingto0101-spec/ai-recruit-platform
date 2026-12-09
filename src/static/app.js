/* AI 招聘平台 V7.2 - 前端逻辑（ES5 兼容版，支持 Win7 旧版 Edge / IE11） */
(function () {
  "use strict";

  // ---------- Promise polyfill（IE11 及以下没有 Promise） ----------
  if (typeof Promise === "undefined") {
    window.Promise = function (executor) {
      var state = "pending", value, handlers = [];
      function fulfill(v) { if (state === "pending") { state = "fulfilled"; value = v; for (var i = 0; i < handlers.length; i++) run(handlers[i]); handlers = []; } }
      function rejectFn(e) { if (state === "pending") { state = "rejected"; value = e; for (var i = 0; i < handlers.length; i++) run(handlers[i]); handlers = []; } }
      function resolve(v) {
        if (v && typeof v.then === "function") { v.then(fulfill, rejectFn); return; }
        fulfill(v);
      }
      function run(h) {
        if (state === "pending") { handlers.push(h); return; }
        setTimeout(function () {
          var cb = state === "fulfilled" ? h.onOk : h.onErr;
          try {
            if (typeof cb !== "function") {
              if (state === "fulfilled") h.resolve(value); else h.reject(value);
            } else {
              h.resolve(cb(value));
            }
          } catch (e) { h.reject(e); }
        }, 0);
      }
      this.then = function (onOk, onErr) {
        return new window.Promise(function (res, rej) {
          run({ onOk: onOk, onErr: onErr, resolve: res, reject: rej });
        });
      };
      this["catch"] = function (onErr) { return this.then(null, onErr); };
      try { executor(resolve, rejectFn); } catch (e) { rejectFn(e); }
    };
  }

  // ---------- 兼容工具 ----------
  function $(id) { return document.getElementById(id); }

  function each(nodeList, fn) {
    var arr = Array.prototype.slice.call(nodeList);
    for (var i = 0; i < arr.length; i++) fn(arr[i], i);
  }

  function addClass(el, cls) {
    if ((" " + el.className + " ").indexOf(" " + cls + " ") < 0) {
      el.className = el.className ? el.className + " " + cls : cls;
    }
  }
  function removeClass(el, cls) {
    el.className = (" " + el.className + " ").replace(" " + cls + " ", " ").replace(/^\s+|\s+$/g, "");
  }

  function extend(target, src) {
    for (var k in src) {
      if (src.hasOwnProperty(k) && src[k] !== null && src[k] !== "" && src[k] !== "未知") target[k] = src[k];
    }
    return target;
  }

  function findIn(arr, fn) {
    for (var i = 0; i < arr.length; i++) { if (fn(arr[i])) return arr[i]; }
    return null;
  }

  // ---------- V5.2 状态常量（9 状态 + 颜色） ----------
  var STATUS_LIST = ["待联系", "待推荐", "待部门反馈", "待面试", "面试中", "待录用", "已录用", "已拒绝", "不通过"];
  var STATUS_COLOR = {
    "待联系": "", "待推荐": "blue", "待部门反馈": "amber", "待面试": "purple",
    "面试中": "cyan", "待录用": "lime", "已录用": "green", "已拒绝": "red",
    "不通过": "dark"
  };

  // 学历选项：在途候选人与岗位管理共用同一份，保证两处完全一致
  var EDU_LIST = ["初中", "中专", "高中", "大专", "本科", "硕士", "博士", "其他", "未知"];

  function fillEduSelect(el, emptyText) {
    if (!el) return;
    el.innerHTML = "";
    if (emptyText !== null) {
      var o0 = document.createElement("option");
      o0.value = "";
      o0.appendChild(document.createTextNode(emptyText));
      el.appendChild(o0);
    }
    for (var i = 0; i < EDU_LIST.length; i++) {
      var o = document.createElement("option");
      o.value = EDU_LIST[i];
      o.appendChild(document.createTextNode(EDU_LIST[i]));
      el.appendChild(o);
    }
  }

  // ---------- XHR 封装（替代 fetch，返回 Promise） ----------
  function xhrRequest(method, path, body, raw) {
    return new Promise(function (resolve, reject) {
      var xhr = new XMLHttpRequest();
      xhr.open(method, path, true);
      if (!raw) xhr.setRequestHeader("Content-Type", "application/json");
      xhr.onreadystatechange = function () {
        if (xhr.readyState !== 4) return;
        if (raw) { resolve(xhr); return; }
        var j;
        try { j = JSON.parse(xhr.responseText); }
        catch (e) { reject(new Error("服务响应异常")); return; }
        if (xhr.status >= 400 || !j.success) {
          reject(new Error(j.error || ("请求失败(" + xhr.status + ")")));
          return;
        }
        resolve(j.data);
      };
      xhr.onerror = function () { reject(new Error("无法连接本地服务")); };
      xhr.ontimeout = function () { reject(new Error("请求超时")); };
      xhr.timeout = 120000;
      xhr.send(body || null);
    });
  }

  function api(path, opts) {
    opts = opts || {};
    return xhrRequest(opts.method || "GET", path, opts.body || null, opts.raw);
  }

  function toast(msg, type) {
    var t = $("toast");
    t.innerHTML = "";
    t.appendChild(document.createTextNode(msg));
    t.className = "toast show " + (type || "");
    setTimeout(function () { t.className = "toast"; }, 2400);
  }

  function esc(s) {
    if (s === null || s === undefined) return "";
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function openModal(id) {
    addClass($(id), "show");
    // 弹窗显示后再计算自动增高，避免隐藏状态下 scrollHeight 为 0 导致输入框被压扁
    var box = $(id);
    if (box) each(box.querySelectorAll(".auto-grow"), function (ta) { autoGrow(ta); });
  }
  function closeModal(id) { removeClass($(id), "show"); }

  function copyText(text, doneMsg) {
    function fallback() {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); toast(doneMsg || "已复制", "success"); }
      catch (e) { toast("复制失败，请手动选择复制", "error"); }
      document.body.removeChild(ta);
    }
    if (window.navigator && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        toast(doneMsg || "已复制", "success");
      }, fallback);
    } else {
      fallback();
    }
  }

  function buildQuery(params) {
    var parts = [];
    for (var k in params) {
      if (params.hasOwnProperty(k) && params[k] !== null && params[k] !== "") {
        parts.push(encodeURIComponent(k) + "=" + encodeURIComponent(params[k]));
      }
    }
    return parts.join("&");
  }

  // ---------- 弹窗关闭按钮 ----------
  each(document.querySelectorAll("[data-close]"), function (b) {
    b.addEventListener("click", function () { closeModal(b.getAttribute("data-close")); });
  });

  // ---------- 页签切换 ----------
  var hiddenNavPages = [];

  function firstVisiblePage() {
    var order = ["overview", "candidates", "resume", "jobs", "offers", "boss", "boss732", "ai"];
    for (var i = 0; i < order.length; i++) {
      if (hiddenNavPages.indexOf(order[i]) < 0) return order[i];
    }
    return "settings";
  }

  function applyNavVisibility(value) {
    hiddenNavPages = String(value || "").split(",").filter(function (x) {
      return x && x !== "settings";
    });
    each(document.querySelectorAll(".nav-tab"), function (t) {
      var pg = t.getAttribute("data-page");
      t.style.display = (pg !== "settings" && hiddenNavPages.indexOf(pg) >= 0) ? "none" : "";
    });
    var active = document.querySelector(".nav-tab.active");
    var cur = active ? active.getAttribute("data-page") : "overview";
    if (cur !== "settings" && hiddenNavPages.indexOf(cur) >= 0) switchTab(firstVisiblePage());
  }

  function switchTab(page) {
    if (page !== "settings" && hiddenNavPages.indexOf(page) >= 0) page = firstVisiblePage();
    each(document.querySelectorAll(".nav-tab"), function (t) {
      removeClass(t, "active");
      if (t.getAttribute("data-page") === page) addClass(t, "active");
    });
    each(document.querySelectorAll(".page"), function (p) { removeClass(p, "active"); });
    addClass($("page-" + page), "active");
    if (page === "overview") loadOverview();
    if (page === "jobs") loadJobs();
    if (page === "boss") loadBoss();
    if (page === "candidates") loadCandidates();
    if (page === "resume" && window.ResumeUI) window.ResumeUI.load();
    if (page === "offers") loadOfferBoard();
    if (page === "settings") loadSettings();
  }

  each(document.querySelectorAll(".nav-tab"), function (tab) {
    tab.addEventListener("click", function () { switchTab(tab.getAttribute("data-page")); });
  });

  // 支持 #offers / #settings 直接打开对应页（便于联调/收藏）
  setTimeout(function () {
    var h = (window.location.hash || "").replace("#", "");
    if (h && document.getElementById("page-" + h)) switchTab(h);
  }, 0);
  window.addEventListener("hashchange", function () {
    var h = (window.location.hash || "").replace("#", "");
    if (h && document.getElementById("page-" + h)) switchTab(h);
  });

  // ---------- AI 状态 ----------
  function refreshAiStatus() {
    api("/api/settings").then(function (s) {
      var el = $("aiStatus");
      el.innerHTML = "";
      if (s.has_key && s.ai_enabled === "1") {
        el.appendChild(document.createTextNode("AI: 已启用 (DeepSeek)"));
        el.className = "nav-status on";
      } else {
        el.appendChild(document.createTextNode("AI: 本地规则模式"));
        el.className = "nav-status";
      }
      applyNavVisibility(s.hidden_nav_pages || "");
    })["catch"](function () {
      var el = $("aiStatus");
      el.innerHTML = "";
      el.appendChild(document.createTextNode("AI: 状态未知"));
    });
  }

  // ---------- 招聘总览（数据看板） ----------
  function periodRange(period) {
    var today = new Date();
    function fmt(d) {
      var m = d.getMonth() + 1, day = d.getDate();
      return d.getFullYear() + "-" + (m < 10 ? "0" : "") + m + "-" + (day < 10 ? "0" : "") + day;
    }
    function addDays(d, n) { var x = new Date(d); x.setDate(x.getDate() + n); return x; }
    if (period === "today") return { from: fmt(today), to: fmt(today) };
    if (period === "week") {
      var monday = addDays(today, -today.getDay() + (today.getDay() === 0 ? -6 : 1));
      return { from: fmt(monday), to: fmt(today) };
    }
    if (period === "month") return { from: fmt(new Date(today.getFullYear(), today.getMonth(), 1)), to: fmt(today) };
    if (period === "lastmonth") {
      var first = new Date(today.getFullYear(), today.getMonth(), 1);
      var last = addDays(first, -1);
      return { from: fmt(new Date(last.getFullYear(), last.getMonth(), 1)), to: fmt(last) };
    }
    if (period === "7d") return { from: fmt(addDays(today, -6)), to: fmt(today) };
    if (period === "30d") return { from: fmt(addDays(today, -29)), to: fmt(today) };
    return { from: null, to: null };
  }

  function loadOverview() {
    var period = $("ovPeriod").value;
    api("/api/overview?period=" + encodeURIComponent(period)).then(function (d) {
      var rng = periodRange(period);
      var tip = $("ovPeriodTip");
      tip.innerHTML = "";
      if (rng.from) tip.appendChild(document.createTextNode("统计区间：" + rng.from + " ~ " + rng.to));
      var cards = $("statCards");
      var html = '<div class="stat-card clickable" data-status="" title="点击查看全部候选人">' +
        '<div class="num">' + d.total_candidates + '</div><div class="label">候选人总数</div></div>';
      for (var i = 0; i < STATUS_LIST.length; i++) {
        var s = STATUS_LIST[i], n = d.status_count[s] || 0;
        html += '<div class="stat-card clickable ' + (STATUS_COLOR[s] || "") + '" data-status="' + s + '" title="点击查看「' + s + '」明细">' +
          '<div class="num">' + n + '</div><div class="label">' + s + "</div></div>";
      }
      cards.innerHTML = html;
      each(cards.querySelectorAll(".stat-card.clickable"), function (card) {
        card.addEventListener("click", function () {
          jumpToCandidates(card.getAttribute("data-status"));
        });
      });

      var tb = document.querySelector("#funnelTable tbody");
      if (!d.job_stat.length) {
        tb.innerHTML = '<tr><td colspan="9" style="color:#909399">暂无岗位，请到「岗位管理」新增</td></tr>';
        return;
      }
      var rows = [];
      for (var j = 0; j < d.job_stat.length; j++) {
        var job = d.job_stat[j];
        // V7.2：一行 = 一个招聘批次（岗位编号），同名岗位不同批次分开显示
        rows.push("<tr><td>" + esc(job.job_no || "—") + "</td><td>" +
          esc(job.batch || "") + "</td><td>" + esc(job.title) +
          (job.archived ? '<span class="tag tag-gray">已归档</span>' : "") +
          "</td><td>" + esc(job.status || "") + "</td><td>" +
          job.funnel.total + "</td><td>" + job.funnel.contact + "</td><td>" +
          job.funnel.interview + "</td><td>" + job.funnel.offer + "</td><td>" +
          job.funnel.hired + "</td></tr>");
      }
      tb.innerHTML = rows.join("");
      // 统计口径提示：让使用者一眼看到「已归档人员也算进来了」
      if (d.include_archived_people) {
        tip.appendChild(document.createTextNode(
          "　|　口径：含已归档人员 " + (d.archived_people_count || 0) +
          " 人、历史岗位批次 " + (d.archived_job_count || 0) + " 个"));
      }
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  $("ovPeriod").addEventListener("change", loadOverview);

  function jumpToCandidates(status) {
    var rng = periodRange($("ovPeriod").value);
    candState.filters = {};
    if (status) candState.filters.status = status;
    if (rng.from) candState.filters.date_from = rng.from;
    if (rng.to) candState.filters.date_to = rng.to;
    buildCandHeader();
    switchTab("candidates");
    loadCandidates();
  }

  $("btnGenAdvice").addEventListener("click", function () {
    var box = $("aiAdvice");
    box.innerHTML = "";
    box.appendChild(document.createTextNode("AI 分析中，请稍候..."));
    api("/api/overview/advice", { method: "POST", body: "{}" }).then(function (d) {
      box.innerHTML = esc(d.advice).replace(/\n/g, "<br>");
    })["catch"](function (e) {
      box.innerHTML = "";
      box.appendChild(document.createTextNode("生成失败: " + e.message));
    });
  });

  // ---------- V5.1：面试日程（日历 + 当日列表） ----------
  var ivState = { month: "", sel: "" };
  function fmt2(n) { return n < 10 ? "0" + n : "" + n; }
  function ymStr(y, m) { return y + "-" + fmt2(m); }

  function loadSchedule() {
    api("/api/interviews?month=" + encodeURIComponent(ivState.month)).then(function (d) {
      var items = d.items || [];
      var parts = ivState.month.split("-");
      var y = +parts[0], m = +parts[1];
      $("ivMonthLabel").innerHTML = "";
      $("ivMonthLabel").appendChild(document.createTextNode(y + " 年 " + m + " 月"));
      var byDay = {};
      for (var i = 0; i < items.length; i++) {
        var t = items[i].interview_time || "";
        var dm = t.match(/^(\d{4})-(\d{2})-(\d{2})/);
        if (dm && dm[1] + "-" + dm[2] === ivState.month) {
          var dd = dm[3];
          if (!byDay[dd]) byDay[dd] = [];
          byDay[dd].push(items[i]);
        }
      }
      if (!ivState.sel || ivState.sel.slice(0, 7) !== ivState.month) {
        var today = new Date();
        var todayKey = ymStr(today.getFullYear(), today.getMonth() + 1);
        ivState.sel = todayKey === ivState.month ? (ivState.month + "-" + fmt2(today.getDate())) : "";
      }
      renderCalendar(y, m, byDay);
      renderDayList(byDay);
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function renderCalendar(y, m, byDay) {
    var firstDow = new Date(y, m - 1, 1).getDay();
    var daysInMonth = new Date(y, m, 0).getDate();
    var today = new Date();
    var todayStr = ymStr(today.getFullYear(), today.getMonth() + 1) + "-" + fmt2(today.getDate());
    var html = '<div class="cal-grid">';
    var weeks = ["日", "一", "二", "三", "四", "五", "六"];
    for (var w = 0; w < 7; w++) html += '<div class="cal-week">' + weeks[w] + "</div>";
    for (var blank = 0; blank < firstDow; blank++) html += '<div class="cal-day empty"></div>';
    for (var d = 1; d <= daysInMonth; d++) {
      var ds = y + "-" + fmt2(m) + "-" + fmt2(d);
      var has = byDay[fmt2(d)] && byDay[fmt2(d)].length > 0;
      var cls = "cal-day";
      if (ds === todayStr) cls += " today";
      if (ds === ivState.sel) cls += " sel";
      html += '<div class="' + cls + '" data-day="' + ds + '">' + d + (has ? '<span class="cal-dot"></span>' : "") + "</div>";
    }
    html += "</div>";
    $("ivCalendar").innerHTML = html;
    each($("ivCalendar").querySelectorAll(".cal-day[data-day]"), function (cell) {
      cell.addEventListener("click", function () {
        ivState.sel = cell.getAttribute("data-day");
        renderCalendar(y, m, byDay);
        renderDayList(byDay);
      });
    });
  }

  function createSchedEmpty(txt) {
    var d = document.createElement("div");
    d.className = "sched-empty";
    d.appendChild(document.createTextNode(txt));
    return d;
  }

  function renderDayList(byDay) {
    var title = $("ivListTitle");
    var body = $("ivListBody");
    title.innerHTML = "";
    body.innerHTML = "";
    var sel = ivState.sel;
    if (!sel) {
      title.appendChild(document.createTextNode("本月暂无已安排的面试"));
      body.appendChild(createSchedEmpty("可先为候选人设置「拟面试时间」"));
      return;
    }
    var dd = sel.slice(8);
    var list = byDay[dd] || [];
    title.appendChild(document.createTextNode(sel + " 的面试安排（" + list.length + " 场）"));
    if (!list.length) {
      body.appendChild(createSchedEmpty("当日暂无面试"));
      return;
    }
    for (var i = 0; i < list.length; i++) {
      var it = list[i];
      var tm = (it.interview_time || "").slice(11);
      var item = document.createElement("div");
      item.className = "sched-item";
      var t = document.createElement("span"); t.className = "sched-time"; t.appendChild(document.createTextNode(tm));
      var n = document.createElement("span"); n.className = "sched-name"; n.appendChild(document.createTextNode(it.name || ""));
      var j = document.createElement("span"); j.className = "sched-job"; j.appendChild(document.createTextNode(it.intended_job || ""));
      item.appendChild(t); item.appendChild(n); item.appendChild(j);
      (function (cid) {
        item.addEventListener("click", function () { openDrawer(cid); });
      })(it.id);
      body.appendChild(item);
    }
  }

  (function initIvMonth() {
    var now = new Date();
    ivState.month = ymStr(now.getFullYear(), now.getMonth() + 1);
  })();
  $("btnIvPrev").addEventListener("click", function () {
    var y = +ivState.month.slice(0, 4), m = +ivState.month.slice(5, 7) - 1;
    if (m < 1) { m = 12; y--; }
    ivState.month = ymStr(y, m); ivState.sel = "";
    loadSchedule();
  });
  $("btnIvNext").addEventListener("click", function () {
    var y = +ivState.month.slice(0, 4), m = +ivState.month.slice(5, 7) + 1;
    if (m > 12) { m = 1; y++; }
    ivState.month = ymStr(y, m); ivState.sel = "";
    loadSchedule();
  });
  $("btnIvThisMonth").addEventListener("click", function () {
    var now = new Date();
    ivState.month = ymStr(now.getFullYear(), now.getMonth() + 1);
    ivState.sel = "";
    loadSchedule();
  });

  // ---------- 岗位管理（V5.2：支持已归档岗位） ----------
  var editingJobId = null;
  var jobState = { mode: "normal" };  // normal=岗位管理 / archived=已归档岗位

  function autoGrow(el) {
    el.style.height = "auto";
    var h = el.scrollHeight;
    if (!h || h < 24) return;  // 元素不可见（如弹窗未打开）时不设置高度
    el.style.height = (h + 2) + "px";
  }
  each(document.querySelectorAll(".auto-grow"), function (ta) {
    ta.addEventListener("input", function () { autoGrow(ta); });
  });

  function loadJobOptions() {
    api("/api/jobs").then(function (jobs) {
      // 同步在途候选人意向岗位下拉（只含未归档岗位）
      var dl = $("jobList");
      var opts = [];
      for (var k = 0; k < jobs.length; k++) {
        opts.push('<option value="' + esc(jobs[k].title) + '">');
      }
      dl.innerHTML = opts.join("");
    });
    // V7.2：候选人「所属招聘批次」用全量岗位（含已归档历史批次），
    // 让历史批次的候选人也能被正确归属和统计。
    api("/api/jobs?archived=all").then(function (jobs) {
      var sel = $("cJobId");
      if (!sel) return;
      var cur = sel.value;
      var html = '<option value="">未指定（按意向岗位自动匹配）</option>';
      for (var k = 0; k < jobs.length; k++) {
        var j = jobs[k];
        var label = (j.job_no ? j.job_no + " · " : "") + (j.title || "") +
          (j.batch ? "（" + j.batch + "）" : "") + (j.archived ? " [已归档]" : "");
        html += '<option value="' + j.id + '">' + esc(label) + "</option>";
      }
      sel.innerHTML = html;
      sel.value = cur;
    });
  }

  function setJobMode(mode) {
    jobState.mode = mode;
    var arch = mode === "archived";
    removeClass($("jobSegNormal"), "active");
    removeClass($("jobSegArchived"), "active");
    addClass(arch ? $("jobSegArchived") : $("jobSegNormal"), "active");
    var hideBtns = ["btnAddJob", "btnParseJobText", "btnImportJobs"];
    for (var i = 0; i < hideBtns.length; i++) {
      var el = $(hideBtns[i]);
      if (el) el.style.display = arch ? "none" : "";
    }
    if ($("jobImportFile")) $("jobImportFile").style.display = "none";
    $("btnExportJobs").innerHTML = "";
    $("btnExportJobs").appendChild(document.createTextNode(arch ? "导出归档 Excel" : "导出 Excel"));
    $("jobHint").innerHTML = "";
    $("jobHint").appendChild(document.createTextNode(arch
      ? "已归档的历史招聘批次仍参与岗位漏斗统计（含已归档人员），但不参与岗位池与 AI 匹配；点「取消归档」可恢复使用"
      : "V7.2：岗位按「招聘批次」编号管理，同一岗位不同批次可分别建档、分别统计；已归档岗位仍可在漏斗中查看历史招聘情况（不参与 AI 匹配）"));
    loadJobs();
  }

  function loadJobs() {
    var arch = jobState.mode === "archived";
    api("/api/jobs" + (arch ? "?archived=1" : "")).then(function (jobs) {
      var tb = document.querySelector("#jobsTable tbody");
      if (!jobs.length) {
        tb.innerHTML = '<tr><td colspan="13" style="color:#909399;text-align:center;padding:24px">' +
          (arch ? "暂无已归档岗位" : "暂无岗位，点「新增岗位」开始") + "</td></tr>";
      } else {
        var rows = [];
        for (var i = 0; i < jobs.length; i++) {
          var j = jobs[i];
          var tip = "";
          if (j.notes) tip = ' title="备注(其他要求): ' + esc(j.notes) + '"';
          var prof = String(j.talent_profile || "").replace(/^\s+|\s+$/g, "");
          var profCell = prof
            ? '<span class="tag tag-blue" title="' + esc(prof) + '">已生成</span>'
            : '<span class="tag tag-gray">未生成</span>';
          var stCls = j.status === "招聘中" ? "tag-green" : (j.status === "已关闭" ? "tag-gray" : "tag-orange");
          rows.push('<tr data-id="' + j.id + '"><td>' + esc(j.job_no || "—") +
            '</td><td>' + esc(j.batch || "") + '</td><td' + tip + '>' + esc(j.title) + "</td><td>" + esc(j.department) +
            "</td><td>" + esc(j.salary_budget) + "</td><td>" + esc(j.education) + "</td><td>" +
            esc(j.experience) + "</td><td>" + esc(j.city) + "</td><td>" + (j.headcount || "") +
            "</td><td>" + esc(j.owner) + "</td><td>" + profCell + '</td><td><span class="tag ' +
            stCls + '">' + esc(j.status) +
            '</span></td><td><button class="btn btn-sm job-edit" data-id="' + j.id +
            '">编辑</button> <button class="btn btn-sm job-arch" data-id="' + j.id + '">' +
            (arch ? "取消归档" : "归档") +
            '</button> <button class="btn btn-sm btn-danger job-del" data-id="' + j.id + '">删除</button></td></tr>');
        }
        tb.innerHTML = rows.join("");
      }
      each(tb.querySelectorAll(".job-edit"), function (b) {
        b.addEventListener("click", function (e) {
          e.stopPropagation();
          editJob(+b.getAttribute("data-id"));
        });
      });
      each(tb.querySelectorAll(".job-arch"), function (b) {
        b.addEventListener("click", function (e) {
          e.stopPropagation();
          var isArch = jobState.mode === "archived";
          var msg = isArch ? "确定取消归档，恢复该岗位批次？" : "确定归档该岗位批次？归档后仍计入岗位漏斗历史统计，但不参与岗位池与 AI 匹配。";
          if (!confirm(msg)) return;
          api("/api/jobs/" + b.getAttribute("data-id") + (isArch ? "/unarchive" : "/archive"),
              { method: "POST", body: "{}" })
            .then(function () {
              toast(isArch ? "已恢复到岗位管理" : "已归档", "success");
              loadJobs();
              if (isArch) loadJobOptions();
            })["catch"](function (err) { toast(err.message, "error"); });
        });
      });
      each(tb.querySelectorAll(".job-del"), function (b) {
        b.addEventListener("click", function (e) {
          e.stopPropagation();
          if (confirm(arch ? "确定删除该已归档岗位？" : "确定删除该岗位？")) {
            api("/api/jobs/" + b.getAttribute("data-id"), { method: "DELETE" })
              .then(function () {
                toast("已删除", "success");
                loadJobs();
                if (!arch) loadJobOptions();
              })
              ["catch"](function (err) { toast(err.message, "error"); });
          }
        });
      });
      // 当前为未归档视图时，用这批岗位刷新意向岗位下拉
      if (!arch) {
        var dl = $("jobList");
        var opts = [];
        for (var k = 0; k < jobs.length; k++) {
          opts.push('<option value="' + esc(jobs[k].title) + '">');
        }
        dl.innerHTML = opts.join("");
      }
    });
  }

  function fillJobForm(j) {
    $("jJobNo").value = j.job_no || ""; $("jBatch").value = j.batch || "";
    $("jTitle").value = j.title || ""; $("jDepartment").value = j.department || "";
    $("jSalary").value = j.salary_budget || ""; $("jEducation").value = j.education || "";
    $("jExperience").value = j.experience || ""; $("jSkills").value = j.skills || "";
    $("jCity").value = j.city || ""; $("jHeadcount").value = j.headcount || "";
    $("jOwner").value = j.owner || ""; $("jDeadline").value = j.deadline || "";
    $("jStatus").value = j.status || "招聘中";
    $("jResponsibility").value = j.responsibility || ""; $("jRequirement").value = j.requirement || "";
    $("jNotes").value = j.notes || "";
    $("jTalentProfile").value = j.talent_profile || "";
    each(document.querySelectorAll("#jobModal .auto-grow"), function (ta) { autoGrow(ta); });
  }

  function editJob(id) {
    api(jobState.mode === "archived" ? "/api/jobs?archived=1" : "/api/jobs").then(function (jobs) {
      var j = findIn(jobs, function (x) { return x.id === id; });
      if (!j) return;
      editingJobId = id;
      $("jobModalTitle").innerHTML = "";
      $("jobModalTitle").appendChild(document.createTextNode("编辑岗位"));
      fillJobForm(j);
      openModal("jobModal");
    });
  }

  $("btnAddJob").addEventListener("click", function () {
    editingJobId = null;
    $("jobModalTitle").innerHTML = "";
    $("jobModalTitle").appendChild(document.createTextNode("新增岗位（招聘批次）"));
    fillJobForm({});
    // V7.2：预填下一个岗位编号，用户也可改成自己的编号
    api("/api/jobs/next-no").then(function (d) {
      if (!$("jJobNo").value) $("jJobNo").value = d.job_no || "";
      if (!$("jBatch").value) $("jBatch").value = d.batch || "第1批";
    })["catch"](function () {});
    openModal("jobModal");
  });
  $("btnRefreshJobs").addEventListener("click", loadJobs);

  $("btnSaveJob").addEventListener("click", function () {
    var d = {
      job_no: $("jJobNo").value.replace(/^\s+|\s+$/g, ""),
      batch: $("jBatch").value.replace(/^\s+|\s+$/g, ""),
      title: $("jTitle").value.replace(/^\s+|\s+$/g, ""),
      department: $("jDepartment").value,
      salary_budget: $("jSalary").value, education: $("jEducation").value,
      experience: $("jExperience").value, skills: $("jSkills").value,
      city: $("jCity").value, headcount: $("jHeadcount").value ? +$("jHeadcount").value : null,
      owner: $("jOwner").value, deadline: $("jDeadline").value, status: $("jStatus").value,
      responsibility: $("jResponsibility").value, requirement: $("jRequirement").value,
      notes: $("jNotes").value, talent_profile: $("jTalentProfile").value
    };
    if (!d.title) { toast("岗位名称不能为空", "error"); return; }
    var req = editingJobId
      ? api("/api/jobs/" + editingJobId, { method: "PUT", body: JSON.stringify(d) })
      : api("/api/jobs", { method: "POST", body: JSON.stringify(d) });
    req.then(function () { toast("已保存", "success"); closeModal("jobModal"); loadJobs(); loadJobOptions(); })
       ["catch"](function (e) { toast(e.message, "error"); });
  });

  // 岗位 AI 解析
  $("btnParseJobText").addEventListener("click", function () {
    $("jobParseText").value = "";
    $("jobParseStatus").innerHTML = "";
    openModal("jobParseModal");
  });
  $("btnDoJobParse").addEventListener("click", function () {
    var text = $("jobParseText").value.replace(/^\s+|\s+$/g, "");
    if (!text) { toast("请先粘贴岗位文字", "error"); return; }
    var st = $("jobParseStatus");
    st.innerHTML = "";
    st.appendChild(document.createTextNode("AI 解析中，约 3-25 秒..."));
    st.className = "parse-status loading";
    $("btnDoJobParse").disabled = true;
    api("/api/jobs/parse", { method: "POST", body: JSON.stringify({ text: text }) })
      .then(function (data) {
        $("btnDoJobParse").disabled = false;
        var f = data.fields || {};
        editingJobId = null;
        $("jobModalTitle").innerHTML = "";
        $("jobModalTitle").appendChild(document.createTextNode("新增岗位（AI 已解析，可修改）"));
        fillJobForm({
          title: f.title, department: f.department, salary_budget: f.salary_budget,
          education: f.education, experience: f.experience, skills: f.skills,
          city: f.city, headcount: f.headcount, responsibility: f.responsibility,
          requirement: f.requirement, notes: f.notes, talent_profile: f.talent_profile
        });
        closeModal("jobParseModal");
        openModal("jobModal");
        toast(data.mode === "deepseek" ? "AI 解析完成" : "本地规则解析完成（未配置 AI）", "success");
      })["catch"](function (e) {
        $("btnDoJobParse").disabled = false;
        st.innerHTML = "";
        st.appendChild(document.createTextNode("解析失败: " + e.message));
        st.className = "parse-status err";
      });
  });

  // ---------- 在途候选人（Excel 式表格） ----------
  // 列定义：key=数据库字段，filter 类型：none/select/text/num/date
  // width 为默认列宽（px），可由用户拖动调整并记忆
  var CAND_COLS = [
    { key: "id", label: "ID", type: "text", ro: true, sortable: false, filter: "none", width: 60 },
    { key: "name", label: "姓名", type: "text", filter: "text", width: 110 },
    { key: "gender", label: "性别", type: "select", filter: "select", opts: ["男", "女", "未知"], width: 76 },
    { key: "education", label: "学历", type: "select", filter: "select", opts: EDU_LIST.slice(), width: 90 },
    { key: "school", label: "院校", type: "text", filter: "text", width: 150 },
    { key: "location", label: "现居地", type: "text", filter: "text", width: 100 },
    { key: "english_level", label: "英语等级", type: "text", filter: "text", width: 100 },
    { key: "years_exp", label: "年限", type: "num", filter: "num", fmin: "years_min", fmax: "years_max", width: 96 },
    { key: "skills", label: "技能", type: "text", filter: "text", width: 220 },
    { key: "intended_job", label: "意向岗位", type: "text", filter: "text", width: 140 },
    { key: "salary_expect", label: "期望薪资", type: "text", filter: "text", width: 110 },
    { key: "status", label: "状态", type: "select", filter: "select", opts: STATUS_LIST.slice(), width: 110 },
    { key: "interview_time", label: "拟面试时间", type: "text", filter: "text", width: 140 },
    { key: "match_score", label: "匹配分", type: "num", filter: "num", fmin: "score_min", fmax: "score_max", width: 100 },
    { key: "match_result", label: "匹配结果", type: "select", filter: "select", opts: ["强烈推荐", "建议沟通", "暂不推荐"], width: 110 },
    { key: "source", label: "来源渠道", type: "text", filter: "text", width: 120 },
    { key: "phone", label: "手机", type: "text", filter: "text", width: 120 },
    { key: "wechat", label: "微信", type: "text", filter: "text", width: 110 },
    { key: "email", label: "邮箱", type: "text", filter: "text", width: 170 },
    { key: "notes", label: "备注", type: "text", filter: "text", width: 220 },
    { key: "created_at", label: "录入时间", type: "text", ro: true, sortable: true, filter: "date", width: 150 },
    { key: "updated_at", label: "更新时间", type: "text", ro: true, sortable: true, filter: "text", width: 150 }
  ];

  var candState = {
    filters: {},
    order: "match_score DESC",
    colOrder: [],
    hidden: [],      // 隐藏列 key 列表
    widths: {},      // 列宽 {key: px}
    frozen: 0,       // 冻结前 N 列
    mode: "normal",  // normal=在途候选人 / archived=已归档在途候选人
    loadTimer: null,
    dragIdx: -1,
    cache: []
  };

  // 列顺序持久化
  function saveColOrder() {
    try { window.localStorage.setItem("v4_cand_cols", JSON.stringify(candState.colOrder)); } catch (e) {}
  }
  function loadSavedColOrder() {
    try {
      var s = window.localStorage.getItem("v4_cand_cols");
      if (!s) return null;
      var arr = JSON.parse(s);
      if (Object.prototype.toString.call(arr) === "[object Array]" && arr.length) return arr;
    } catch (e) {}
    return null;
  }
  // 列显隐 / 列宽持久化
  function saveHiddenCols() {
    try { window.localStorage.setItem("v5_cand_hidden", JSON.stringify(candState.hidden)); } catch (e) {}
  }
  function loadHiddenCols() {
    try {
      var s = window.localStorage.getItem("v5_cand_hidden");
      if (!s) return null;
      var arr = JSON.parse(s);
      if (Object.prototype.toString.call(arr) === "[object Array]") return arr;
    } catch (e) {}
    return null;
  }
  function saveColWidths() {
    try { window.localStorage.setItem("v5_cand_w", JSON.stringify(candState.widths)); } catch (e) {}
  }
  function loadColWidths() {
    try {
      var s = window.localStorage.getItem("v5_cand_w");
      if (!s) return null;
      var o = JSON.parse(s);
      if (o && typeof o === "object") return o;
    } catch (e) {}
    return null;
  }
  // 冻结列数持久化
  function saveFrozen() {
    try { window.localStorage.setItem("v51_cand_frozen", String(candState.frozen)); } catch (e) {}
  }
  function loadFrozen() {
    try {
      var s = window.localStorage.getItem("v51_cand_frozen");
      if (s !== null && s !== undefined && s !== "") return +s;
    } catch (e) {}
    return 0;
  }
  (function initColPrefs() {
    var h = loadHiddenCols();
    if (h) candState.hidden = h.filter(function (k) { return colByKey(k); });
    var w = loadColWidths();
    if (w) candState.widths = w;
    candState.frozen = loadFrozen();
  })();
  (function initColOrder() {
    var saved = loadSavedColOrder();
    if (saved && saved.length === CAND_COLS.length) {
      // 校验 key 均合法
      var valid = {};
      for (var i = 0; i < CAND_COLS.length; i++) valid[CAND_COLS[i].key] = true;
      var ok = true;
      for (var j = 0; j < saved.length; j++) if (!valid[saved[j]]) { ok = false; break; }
      candState.colOrder = ok ? saved.slice() : CAND_COLS.map(function (c) { return c.key; });
    } else {
      candState.colOrder = CAND_COLS.map(function (c) { return c.key; });
    }
  })();

  function colByKey(key) {
    return findIn(CAND_COLS, function (c) { return c.key === key; });
  }

  // ---------- V5.2：固定表格布局（列宽不再被表头筛选框撑开） ----------
  function colWidth(col) {
    var w = candState.widths[col.key];
    if (w) return w;
    return col.width || 120;
  }
  function visibleCols() {
    var out = [];
    for (var i = 0; i < candState.colOrder.length; i++) {
      var col = colByKey(candState.colOrder[i]);
      if (!col) continue;
      if (candState.hidden.indexOf(col.key) >= 0) continue;
      out.push(col);
    }
    return out;
  }
  // 写 colgroup 并同步表格总宽：table-layout:fixed 下，列宽只由 col 决定，
  // 表头筛选输入框无论内容多宽都不会再把列撑开。
  function syncTableWidth() {
    var table = $("candTable"), total = 0;
    var cols = $("candColgroup").getElementsByTagName("col");
    for (var i = 0; i < cols.length; i++) total += parseFloat(cols[i].style.width) || 0;
    if (total > 0) table.style.width = total + "px";
    return total;
  }
  function buildColgroup() {
    var cols = visibleCols(), html = "";
    for (var i = 0; i < cols.length; i++) {
      html += '<col data-col="' + cols[i].key + '" style="width:' + colWidth(cols[i]) + 'px">';
    }
    $("candColgroup").innerHTML = html;
    syncTableWidth();
  }
  // 返回冻结列 [{key, left}]（只算可见列，left 为累计像素）
  function frozenCols() {
    var n = candState.frozen || 0;
    if (n <= 0) return [];
    var out = [], acc = 0;
    for (var i = 0; i < candState.colOrder.length; i++) {
      var col = colByKey(candState.colOrder[i]);
      if (!col) continue;
      if (candState.hidden.indexOf(col.key) >= 0) continue;
      if (out.length >= n) break;
      out.push({ key: col.key, left: acc });
      acc += colWidth(col);
    }
    return out;
  }
  function frozenMap() {
    var m = {}, arr = frozenCols();
    for (var i = 0; i < arr.length; i++) m[arr[i].key] = arr[i].left;
    return m;
  }
  // 列宽变化后刷新冻结列 left（不重建表格）
  function updateFrozenLefts() {
    var arr = frozenCols();
    for (var i = 0; i < arr.length; i++) {
      var ths = document.querySelectorAll('#candThead th[data-col="' + arr[i].key + '"]');
      if (ths.length) ths[0].style.left = arr[i].left + "px";
      var tds = document.querySelectorAll('#candTbody td[data-key="' + arr[i].key + '"]');
      for (var j = 0; j < tds.length; j++) tds[j].style.left = arr[i].left + "px";
    }
  }

  function buildCandHeader() {
    buildColgroup();
    var thead = $("candThead");
    var html = "<tr>";
    var fmap = frozenMap();
    for (var i = 0; i < candState.colOrder.length; i++) {
      var col = colByKey(candState.colOrder[i]);
      if (!col) continue;
      if (candState.hidden.indexOf(col.key) >= 0) continue; // 隐藏列
      var dirArrow = "";
      var ord = candState.order;
      if (ord === col.key + " ASC") dirArrow = " ▲";
      else if (ord === col.key + " DESC") dirArrow = " ▼";
      var fc = fmap[col.key];
      var sstyle = fc !== undefined ? ' style="left:' + fc + 'px"' : "";
      html += '<th data-col="' + col.key + '"' + (fc !== undefined ? ' class="frozen-col"' : "") + sstyle + ">" +
        '<span class="th-label" draggable="true" title="点击排序，拖动调整列顺序">' + esc(col.label) + dirArrow + "</span>" +
        buildColFilter(col) + '<span class="th-resize" title="拖动调整列宽"></span></th>';
    }
    html += "</tr>";
    thead.innerHTML = html;

    // 绑定筛选控件
    each(thead.querySelectorAll("[data-fk]"), function (ctrl) {
      var key = ctrl.getAttribute("data-fk");
      var role = ctrl.getAttribute("data-role") || "";
      var evt = ctrl.tagName === "SELECT" ? "change" : "input";
      ctrl.addEventListener(evt, function () {
        var col = colByKey(key);
        if (!col) return;
        if (col.filter === "num") {
          if (role === "min") candState.filters[col.fmin] = ctrl.value;
          if (role === "max") candState.filters[col.fmax] = ctrl.value;
        } else if (col.filter === "date") {
          if (role === "from") candState.filters.date_from = ctrl.value;
          if (role === "to") candState.filters.date_to = ctrl.value;
        } else {
          candState.filters[key] = ctrl.value;
        }
        scheduleLoad();
      });
    });

    // 绑定列宽拖拽
    each(thead.querySelectorAll(".th-resize"), function (rz) {
      rz.addEventListener("mousedown", function (e) {
        e.preventDefault();
        e.stopPropagation();
        var th = rz.parentNode;
        var key = th.getAttribute("data-col");
        var colEl = document.querySelector('#candColgroup col[data-col="' + key + '"]');
        var startX = e.clientX;
        var startW = th.offsetWidth || 120;
        function onMove(ev) {
          var w = startW + (ev.clientX - startX);
          if (w < 56) w = 56;   // 最小列宽，筛选框会随列宽同步收窄
          if (w > 800) w = 800;
          // 固定布局下必须改 col 宽度，th 的 width 不再决定列宽
          if (colEl) colEl.style.width = w + "px";
          syncTableWidth();
        }
        function onUp() {
          document.removeEventListener("mousemove", onMove);
          document.removeEventListener("mouseup", onUp);
          var finalW = colEl ? (parseFloat(colEl.style.width) || th.offsetWidth) : th.offsetWidth;
          candState.widths[key] = finalW || 120;
          saveColWidths();
          updateFrozenLefts();
        }
        document.addEventListener("mousemove", onMove);
        document.addEventListener("mouseup", onUp);
      });
    });

    // 绑定排序 + 拖拽
    each(thead.querySelectorAll("th"), function (th) {
      var key = th.getAttribute("data-col");
      var label = th.querySelector(".th-label");
      if (!label) return;
      label.addEventListener("click", function (e) {
        if (candState.dragIdx >= 0) return; // 拖拽过程中不排序
        var col = colByKey(key);
        if (!col || col.sortable === false) return;
        var ord = candState.order;
        if (ord === key + " ASC") candState.order = key + " DESC";
        else if (ord === key + " DESC") candState.order = key + " ASC";
        else candState.order = key + " " + (col.type === "num" ? "DESC" : "ASC");
        buildCandHeader();
        loadCandidates();
      });
      // 拖拽排序（按 colOrder 索引，兼容隐藏列）
      label.addEventListener("dragstart", function (e) {
        var from = -1;
        for (var k = 0; k < candState.colOrder.length; k++) {
          if (candState.colOrder[k] === key) { from = k; break; }
        }
        candState.dragIdx = from;
        try { e.dataTransfer.setData("text/plain", key); } catch (ex) {}
        addClass(label, "dragging");
      });
      label.addEventListener("dragend", function () {
        candState.dragIdx = -1;
        removeClass(label, "dragging");
        each(thead.querySelectorAll("th"), function (t) { removeClass(t, "drag-over"); });
      });
      th.addEventListener("dragover", function (e) {
        e.preventDefault();
        if (candState.dragIdx >= 0) addClass(th, "drag-over");
      });
      th.addEventListener("dragleave", function () { removeClass(th, "drag-over"); });
      th.addEventListener("drop", function (e) {
        e.preventDefault();
        var from = candState.dragIdx;
        var toKey = th.getAttribute("data-col");
        if (from < 0 || !toKey) return;
        var to = -1;
        for (var n = 0; n < candState.colOrder.length; n++) {
          if (candState.colOrder[n] === toKey) { to = n; break; }
        }
        if (to < 0 || from === to) return;
        var arr = candState.colOrder.slice();
        var moved = arr.splice(from, 1)[0];
        arr.splice(to, 0, moved);
        candState.colOrder = arr;
        saveColOrder();
        buildCandHeader();
        loadCandidates();
      });
    });
  }

  function buildColFilter(col) {
    var h = '<span class="th-filter">';
    if (col.filter === "select") {
      h += '<select data-fk="' + col.key + '"><option value="">全部</option>';
      for (var i = 0; i < col.opts.length; i++) {
        var sel = candState.filters[col.key] === col.opts[i] ? " selected" : "";
        h += '<option value="' + esc(col.opts[i]) + '"' + sel + ">" + esc(col.opts[i]) + "</option>";
      }
      h += "</select>";
    } else if (col.filter === "text") {
      h += '<input type="text" data-fk="' + col.key + '" placeholder="筛选" value="' + esc(candState.filters[col.key] || "") + '">';
    } else if (col.filter === "num") {
      h += '<input type="number" data-fk="' + col.key + '" data-role="min" placeholder="≥" value="' + esc(candState.filters[col.fmin] || "") + '">' +
           '<input type="number" data-fk="' + col.key + '" data-role="max" placeholder="≤" value="' + esc(candState.filters[col.fmax] || "") + '">';
    } else if (col.filter === "date") {
      h += '<input type="text" data-fk="' + col.key + '" data-role="from" placeholder="从 2026-01-01" value="' + esc(candState.filters.date_from || "") + '">' +
           '<input type="text" data-fk="' + col.key + '" data-role="to" placeholder="至 2026-01-31" value="' + esc(candState.filters.date_to || "") + '">';
    }
    h += "</span>";
    return h;
  }

  function scheduleLoad() {
    if (candState.loadTimer) clearTimeout(candState.loadTimer);
    candState.loadTimer = setTimeout(function () { loadCandidates(); }, 250);
  }

  function candQuery() {
    var q = {};
    for (var k in candState.filters) {
      if (candState.filters.hasOwnProperty(k) && candState.filters[k] !== "") q[k] = candState.filters[k];
    }
    q.order = candState.order;
    if (candState.mode === "archived") q.archived = "1";
    return q;
  }

  function fmtCell(col, c) {
    var v = c[col.key];
    if (col.key === "name") return "<b>" + esc(v) + "</b>";
    if (col.key === "status") {
      var sv = v || "";
      return '<span class="st-badge ' + (STATUS_COLOR[sv] || "") + '">' + esc(sv) + "</span>";
    }
    if (col.key === "match_result") {
      if (!v) return "";
      var cls = v === "强烈推荐" ? "tag-green" : v === "建议沟通" ? "tag-orange" : "tag-gray";
      return '<span class="tag ' + cls + '">' + esc(v) + "</span>";
    }
    if (col.key === "match_score") {
      var cls2 = v >= 85 ? "high" : v >= 60 ? "mid" : "low";
      return '<span class="score ' + cls2 + '">' + (v !== null && v !== undefined ? v : "-") + "</span>";
    }
    if ((col.key === "created_at" || col.key === "updated_at") && v) return esc(String(v).slice(0, 16));
    if (v === null || v === undefined) return "";
    return esc(v);
  }

  function loadCandidates() {
    api("/api/candidates?" + buildQuery(candQuery())).then(function (list) {
      candState.cache = list;
      var tb = $("candTbody");
      $("candCount").innerHTML = "";
      var filtered = false;
      for (var k in candState.filters) {
        if (candState.filters.hasOwnProperty(k) && candState.filters[k] !== "") { filtered = true; break; }
      }
      $("candCount").appendChild(document.createTextNode("共 " + list.length + " 人" + (filtered ? "（已筛选）" : "")));
      if (!list.length) {
        var visCount = 0;
        for (var vc = 0; vc < candState.colOrder.length; vc++) {
          var cv = colByKey(candState.colOrder[vc]);
          if (cv && candState.hidden.indexOf(cv.key) < 0) visCount++;
        }
        tb.innerHTML = '<tr><td colspan="' + (visCount || 1) + '" style="color:#909399;text-align:center;padding:30px">暂无候选人</td></tr>';
        return;
      }
      var rows = [];
      var fmap = frozenMap();
      for (var i = 0; i < list.length; i++) {
        var c = list[i];
        var cells = "";
        for (var j = 0; j < candState.colOrder.length; j++) {
          var col = colByKey(candState.colOrder[j]);
          if (!col) continue;
          if (candState.hidden.indexOf(col.key) >= 0) continue;
          var fc2 = fmap[col.key];
          cells += '<td class="cell-' + col.key + (col.ro ? " cell-ro" : "") +
            (fc2 !== undefined ? " frozen-col" : "") + '" data-key="' + col.key + '"' +
            (fc2 !== undefined ? ' style="left:' + fc2 + 'px"' : "") +
            '" title="' + (col.ro ? "" : "单击编辑") + '">' + fmtCell(col, c) + "</td>";
        }
        rows.push('<tr data-id="' + c.id + '">' + cells + "</tr>");
      }
      tb.innerHTML = rows.join("");
      bindTableEvents(tb);
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function bindTableEvents(tb) {
    // 行双击 → 详情
    each(tb.querySelectorAll("tr[data-id]"), function (tr) {
      tr.addEventListener("dblclick", function () { openDrawer(+tr.getAttribute("data-id")); });
    });
    // 单元格单击 → 行内编辑
    each(tb.querySelectorAll("td[data-key]"), function (td) {
      if (td.className.indexOf("cell-ro") >= 0) return;
      td.addEventListener("click", function (e) {
        if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
        if (td.className.indexOf("editing") >= 0) return;
        startCellEdit(td);
      });
    });
  }

  function startCellEdit(td) {
    var row = td.parentNode;
    var cid = +row.getAttribute("data-id");
    var key = td.getAttribute("data-key");
    var col = colByKey(key);
    if (!col || col.ro) return;
    var oldVal = td.getAttribute("data-val");
    if (oldVal === null || oldVal === undefined) oldVal = td.textContent;
    var editor;
    if (col.type === "select") {
      editor = document.createElement("select");
      for (var i = 0; i < col.opts.length; i++) {
        var o = document.createElement("option");
        o.value = col.opts[i];
        o.appendChild(document.createTextNode(col.opts[i]));
        if (String(oldVal) === col.opts[i]) o.selected = true;
        editor.appendChild(o);
      }
    } else if (col.type === "num") {
      editor = document.createElement("input");
      editor.type = "number";
      editor.value = oldVal;
    } else {
      editor = document.createElement("input");
      editor.type = "text";
      editor.value = oldVal;
    }
    addClass(td, "editing");
    td.innerHTML = "";
    td.appendChild(editor);
    editor.focus();
    if (editor.select) editor.select();

    var done = false;
    function finish(save) {
      if (done) return;
      done = true;
      removeClass(td, "editing");
      var newVal = editor.value.replace(/^\s+|\s+$/g, "");
      if (save && newVal !== oldVal) {
        var body = {};
        body[key] = col.type === "num" && newVal !== "" ? +newVal : newVal;
        api("/api/candidates/" + cid, { method: "PUT", body: JSON.stringify(body) })
          .then(function () {
            // 更新本地缓存并重绘单元格
            var c = null;
            for (var n = 0; n < candState.cache.length; n++) {
              if (candState.cache[n].id === cid) { c = candState.cache[n]; break; }
            }
            if (c) { c[key] = body[key]; td.innerHTML = fmtCell(col, c); }
            toast("已保存", "success");
            if (key === "status" && body.status === "待录用" &&
                confirm("是否进行录用流程文件填写？")) {
              offerLaunch(cid);
            }
          })["catch"](function (e) {
            td.innerHTML = esc(oldVal);
            toast("保存失败: " + e.message, "error");
          });
      } else {
        td.innerHTML = esc(oldVal);
      }
    }
    var onKey = function (e) {
      if (e.keyCode === 13) { e.preventDefault(); finish(true); }
      else if (e.keyCode === 27) { finish(false); }
    };
    editor.addEventListener("keydown", onKey);
    editor.addEventListener("blur", function () { finish(true); });
    if (col.type === "select") editor.addEventListener("change", function () { finish(true); });
  }

  $("btnClearFilter").addEventListener("click", function () {
    candState.filters = {};
    buildCandHeader();
    loadCandidates();
    toast("已清除全部筛选", "success");
  });

  // ---------- V5.1：在途候选人 / 已归档 视图切换 ----------
  function setCandMode(mode) {
    candState.mode = mode;
    var arch = mode === "archived";
    removeClass($("segNormal"), "active");
    removeClass($("segArchived"), "active");
    addClass(arch ? $("segArchived") : $("segNormal"), "active");
    var writeBtns = ["btnAddCand", "btnPasteCand", "btnUploadResume", "btnImportCand"];
    for (var i = 0; i < writeBtns.length; i++) {
      var el = $(writeBtns[i]);
      if (el) el.style.display = arch ? "none" : "";
    }
    if ($("resumeFile")) $("resumeFile").style.display = "none";
    $("btnExport").innerHTML = "";
    $("btnExport").appendChild(document.createTextNode(arch ? "导出归档 Excel" : "导出 Excel"));
    candState.filters = {};
    buildCandHeader();
    loadCandidates();
  }
  $("segNormal").addEventListener("click", function () { setCandMode("normal"); });
  $("segArchived").addEventListener("click", function () { setCandMode("archived"); });

  // ---------- V5.1：冻结列 ----------
  $("frozenSelect").value = String(candState.frozen || 0);
  $("frozenSelect").addEventListener("change", function () {
    candState.frozen = +this.value;
    saveFrozen();
    buildCandHeader();
    loadCandidates();
  });

  $("btnExport").addEventListener("click", function () {
    var q = {};
    for (var k in candState.filters) {
      if (candState.filters.hasOwnProperty(k) && candState.filters[k] !== "") q[k] = candState.filters[k];
    }
    if (candState.mode === "archived") q.archived = "1";
    var query = buildQuery(q);
    var ifr = document.createElement("iframe");
    ifr.style.display = "none";
    ifr.src = "/api/export/candidates" + (query ? "?" + query : "");
    document.body.appendChild(ifr);
    toast("正在导出 Excel...", "success");
  });

  // ---------- V5：列设置（显示/隐藏） ----------
  function buildColSetGrid() {
    var box = $("colSetGrid");
    box.innerHTML = "";
    for (var i = 0; i < CAND_COLS.length; i++) {
      var col = CAND_COLS[i];
      var lbl = document.createElement("label");
      lbl.className = "col-set-item";
      var cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = col.key;
      cb.checked = candState.hidden.indexOf(col.key) < 0;
      lbl.appendChild(cb);
      lbl.appendChild(document.createTextNode(col.label));
      box.appendChild(lbl);
    }
  }
  $("btnColSettings").addEventListener("click", function () {
    buildColSetGrid();
    openModal("colSetModal");
  });
  $("btnColSetApply").addEventListener("click", function () {
    var hidden = [];
    each(document.querySelectorAll("#colSetGrid input[type=checkbox]"), function (cb) {
      if (!cb.checked) hidden.push(cb.value);
    });
    candState.hidden = hidden;
    saveHiddenCols();
    buildCandHeader();
    loadCandidates();
    closeModal("colSetModal");
    toast("列设置已保存", "success");
  });

  // ---------- V5：Excel 导入（在途候选人 / 岗位） ----------
  function uploadExcel(inputEl, url, okMsg) {
    var file = inputEl.files && inputEl.files[0];
    if (!file) return;
    var fd;
    try { fd = new FormData(); } catch (e) { toast("当前浏览器不支持上传，请用 Edge/Chrome", "error"); return; }
    fd.append("file", file);
    toast("正在导入并匹配...", "");
    var xhr = new XMLHttpRequest();
    xhr.open("POST", url, true);
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var j;
      try { j = JSON.parse(xhr.responseText); }
      catch (e) { toast("服务响应异常", "error"); return; }
      if (!j.success) { toast(j.error || "导入失败", "error"); return; }
      var d = j.data;
      toast(okMsg(d), "success");
      if (url.indexOf("/candidates") >= 0) loadCandidates();
      if (url.indexOf("/jobs") >= 0) loadJobs();
    };
    xhr.onerror = function () { toast("上传失败: 网络错误", "error"); };
    xhr.send(fd);
    inputEl.value = "";
  }
  $("btnImportCand").addEventListener("click", function () { $("candImportFile").click(); });
  $("candImportFile").addEventListener("change", function () {
    uploadExcel(this, "/api/import/candidates", function (d) {
      var msg = "导入成功 " + d.imported + " 人" + (d.skipped ? "，跳过 " + d.skipped : "");
      msg += d.ai_matched ? "（AI 匹配 " + d.ai_matched + "，规则匹配 " + d.rule_matched + "）" : "（规则匹配 " + d.rule_matched + "）";
      return msg;
    });
  });
  $("btnImportJobs").addEventListener("click", function () { $("jobImportFile").click(); });
  $("jobImportFile").addEventListener("change", function () {
    uploadExcel(this, "/api/import/jobs", function (d) {
      return "导入岗位 " + d.imported + " 个" + (d.duplicated ? "，跳过重复 " + d.duplicated : "");
    });
  });
  $("btnExportJobs").addEventListener("click", function () {
    var ifr = document.createElement("iframe");
    ifr.style.display = "none";
    ifr.src = "/api/export/jobs" + (jobState.mode === "archived" ? "?archived=1" : "");
    document.body.appendChild(ifr);
    toast(jobState.mode === "archived" ? "正在导出已归档岗位 Excel..." : "正在导出岗位 Excel...", "success");
  });

  // ---------- 候选人新增/编辑 ----------
  var editingCandId = null;
  var candRawText = "";

  function showCandForm(show) {
    $("candForm").style.display = show ? "grid" : "none";
    $("candInputMode").style.display = show ? "none" : "block";
  }

  function fillCandForm(c) {
    $("cName").value = c.name || ""; $("cSource").value = c.source || ""; $("cGender").value = c.gender || "";
    $("cLocation").value = c.location || ""; $("cSchool").value = c.school || "";
    $("cEducation").value = c.education || "未知"; $("cEnglish").value = c.english_level || "";
    $("cYears").value = c.years_exp || ""; $("cIntendedJob").value = c.intended_job || "";
    $("cJobId").value = c.job_id ? String(c.job_id) : "";
    $("cSkills").value = c.skills || ""; $("cSalaryExpect").value = c.salary_expect || "";
    $("cPhone").value = c.phone || ""; $("cWechat").value = c.wechat || "";
    $("cEmail").value = c.email || ""; $("cStatus").value = c.status || "待联系";
    $("cNotes").value = c.notes || "";
    $("cWorkExp").value = c.work_experience || "[]";
    $("cProjExp").value = c.project_experience || "[]";
    fillIvTime(c.interview_time || "");
  }

  // 拟面试时间："YYYY-MM-DD HH:MM" ↔ 四个下拉
  function fillIvTime(v) {
    var m = String(v || "").match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/);
    $("ivYear").value = m ? m[1] : "";
    $("ivMonth").value = m ? m[2] : "";
    $("ivDay").value = m ? m[3] : "";
    $("ivTime").value = m ? (m[4] + ":" + m[5]) : "";
  }
  function readIvTime() {
    var y = $("ivYear").value, mo = $("ivMonth").value,
        d = $("ivDay").value, t = $("ivTime").value;
    if (!y || !mo || !d || !t) return "";
    return y + "-" + mo + "-" + d + " " + t;
  }
  (function initIvSelects() {
    var nowY = new Date().getFullYear();
    var ySel = $("ivYear");
    for (var y = nowY - 1; y <= nowY + 3; y++) {
      var o = document.createElement("option");
      o.value = y; o.appendChild(document.createTextNode(y + "年"));
      ySel.appendChild(o);
    }
    var mSel = $("ivMonth");
    for (var m = 1; m <= 12; m++) {
      var om = document.createElement("option");
      om.value = m < 10 ? "0" + m : "" + m;
      om.appendChild(document.createTextNode(m + "月"));
      mSel.appendChild(om);
    }
    var dSel = $("ivDay");
    for (var d = 1; d <= 31; d++) {
      var od = document.createElement("option");
      od.value = d < 10 ? "0" + d : "" + d;
      od.appendChild(document.createTextNode(d + "日"));
      dSel.appendChild(od);
    }
    var tSel = $("ivTime");
    for (var h = 0; h < 24; h++) {
      for (var mm = 0; mm < 2; mm++) {
        var tm = (h < 10 ? "0" + h : "" + h) + ":" + (mm === 0 ? "00" : "30");
        var to = document.createElement("option");
        to.value = tm; to.appendChild(document.createTextNode(tm));
        tSel.appendChild(to);
      }
    }
  })();

  function applyParsedFields(f) {
    var base = {
      name: "", gender: "", location: "", school: "", education: "", english_level: "",
      years_exp: "", intended_job: "", skills: "", salary_expect: "", phone: "",
      wechat: "", email: "", status: "待联系", notes: "", work_experience: "[]",
      project_experience: "[]", interview_time: ""
    };
    fillCandForm(extend(base, f || {}));
  }

  function setParseStatus(text, cls) {
    var st = $("candParseStatus");
    st.innerHTML = "";
    st.appendChild(document.createTextNode(text));
    st.className = "parse-status " + (cls || "");
  }

  $("btnAddCand").addEventListener("click", function () {
    editingCandId = null; candRawText = "";
    $("candModalTitle").innerHTML = "";
    $("candModalTitle").appendChild(document.createTextNode("新增候选人"));
    $("candParseText").value = "";
    setParseStatus("", "");
    fillCandForm({}); showCandForm(true);
    openModal("candModal");
  });

  $("btnPasteCand").addEventListener("click", function () {
    editingCandId = null; candRawText = "";
    $("candModalTitle").innerHTML = "";
    $("candModalTitle").appendChild(document.createTextNode("粘贴文本录入"));
    $("candParseText").value = "";
    setParseStatus("", "");
    showCandForm(false);
    openModal("candModal");
  });

  $("btnSkipParse").addEventListener("click", function () { showCandForm(true); });

  $("btnDoCandParse").addEventListener("click", function () {
    var text = $("candParseText").value.replace(/^\s+|\s+$/g, "");
    if (!text) { toast("请先粘贴候选人文字", "error"); return; }
    candRawText = text;
    setParseStatus("AI 解析中，约 3-25 秒...", "loading");
    $("btnDoCandParse").disabled = true;
    api("/api/candidates/parse", { method: "POST", body: JSON.stringify({ text: text }) })
      .then(function (data) {
        $("btnDoCandParse").disabled = false;
        applyParsedFields(data.fields || {});
        showCandForm(true);
        var msg = data.mode === "deepseek" ? "AI 解析完成，请确认后保存" : "本地规则解析完成，请确认后保存";
        if (data.intent_hint) msg += "；" + data.intent_hint;
        setParseStatus(msg, "ok");
      })["catch"](function (e) {
        $("btnDoCandParse").disabled = false;
        setParseStatus("解析失败: " + e.message, "err");
      });
  });

  // 上传简历（XHR + FormData，IE10+/Edge 可用）
  $("btnUploadResume").addEventListener("click", function () { $("resumeFile").click(); });
  $("resumeFile").addEventListener("change", function () {
    var file = this.files && this.files[0];
    if (!file) return;
    var fd;
    try { fd = new FormData(); } catch (e) { toast("当前浏览器不支持文件上传，请用粘贴文本", "error"); return; }
    fd.append("file", file);
    toast("正在解析简历文件...", "");
    var xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/candidates/upload", true);
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var j;
      try { j = JSON.parse(xhr.responseText); }
      catch (e) { toast("服务响应异常", "error"); return; }
      if (!j.success) { toast(j.error || "上传失败", "error"); return; }
      var data = j.data;
      editingCandId = null;
      candRawText = data.raw_text || "";
      $("candModalTitle").innerHTML = "";
      $("candModalTitle").appendChild(document.createTextNode("上传简历录入（已解析）"));
      applyParsedFields(data.fields || {});
      showCandForm(true);
      openModal("candModal");
      var msg = "解析完成，请确认后保存";
      if (data.intent_hint) msg += "；" + data.intent_hint;
      setParseStatus(msg, "ok");
    };
    xhr.onerror = function () { toast("上传失败: 网络错误", "error"); };
    xhr.send(fd);
    this.value = "";
  });

  $("btnSaveCand").addEventListener("click", function () {
    var d = {
      name: $("cName").value.replace(/^\s+|\s+$/g, ""),
      gender: $("cGender").value || "未知",
      location: $("cLocation").value, school: $("cSchool").value,
      education: $("cEducation").value || "未知", english_level: $("cEnglish").value,
      years_exp: $("cYears").value ? +$("cYears").value : null,
      intended_job: $("cIntendedJob").value,
      job_id: $("cJobId").value ? +$("cJobId").value : null,
      skills: $("cSkills").value,
      salary_expect: $("cSalaryExpect").value, phone: $("cPhone").value,
      wechat: $("cWechat").value, email: $("cEmail").value,
      status: $("cStatus").value, source: $("cSource").value, notes: $("cNotes").value,
      work_experience: $("cWorkExp").value || "[]",
      project_experience: $("cProjExp").value || "[]",
      interview_time: readIvTime()
    };
    if (!d.name) { toast("姓名不能为空", "error"); return; }
    if (editingCandId) {
      api("/api/candidates/" + editingCandId, { method: "PUT", body: JSON.stringify(d) })
        .then(function () { toast("已保存", "success"); closeModal("candModal"); loadCandidates(); })
        ["catch"](function (e) { toast(e.message, "error"); });
    } else {
      if (!d.source) d.source = candRawText ? "文本粘贴" : "手动录入";
      d.raw_text = candRawText;
      api("/api/candidates", { method: "POST", body: JSON.stringify(d) })
        .then(function () { toast("已录入", "success"); closeModal("candModal"); loadCandidates(); })
        ["catch"](function (e) { toast(e.message, "error"); });
    }
  });

  // ---------- 详情抽屉 ----------
  // 经历列表 → BOSS/前程无忧式 HTML
  function expListHtml(raw) {
    var arr = [];
    try { arr = JSON.parse(raw || "[]"); } catch (e) { return ""; }
    if (!arr || typeof arr.length !== "number" || !arr.length) return "";
    var h = "";
    for (var i = 0; i < arr.length; i++) {
      var it = arr[i] || {};
      var head = "";
      if (it.period) head += '<span class="exp-time">' + esc(it.period) + "</span>";
      var role = it.position || it.company || it.name || it.role || "";
      if (role) head += '<span class="exp-role">' + esc(role) + "</span>";
      h += '<div class="exp-item"><div class="exp-head">' + head + "</div>";
      var sum = it.summary || it.detail || "";
      if (sum) h += '<div class="exp-sum">' + esc(sum) + "</div>";
      h += "</div>";
    }
    return h;
  }

  function openDrawer(cid) {    api("/api/candidates/" + cid).then(function (c) {
      $("drawerName").innerHTML = "";
      $("drawerName").appendChild(document.createTextNode(c.name + " - 详情"));
      var analysis = {};
      try { analysis = JSON.parse(c.match_analysis || "{}"); } catch (e) {}

      var html = "";
      var archBtnTxt = candState.mode === "archived" ? "取消归档" : "归档";
      html += '<div class="drawer-actions">' +
        '<button class="btn btn-primary btn-sm" id="dBtnMatch">AI 匹配</button>' +
        '<button class="btn btn-primary btn-sm" id="dBtnOffer">生成录用文件</button>' +
        '<button class="btn btn-sm" id="dBtnTalk">生成话术</button>' +
        '<button class="btn btn-sm" id="dBtnEdit">编辑</button>' +
        '<select id="dStatus" class="btn btn-sm">';
      for (var i = 0; i < STATUS_LIST.length; i++) {
        html += "<option" + (c.status === STATUS_LIST[i] ? " selected" : "") + ">" + STATUS_LIST[i] + "</option>";
      }
      html += "</select>" + '<button class="btn btn-sm" id="dBtnArch">' + archBtnTxt +
        '</button><button class="btn btn-sm btn-danger" id="dBtnDel">删除</button></div>';

      if (c.match_score !== null && c.match_score !== undefined) {
        html += '<div class="ai-card"><div class="ai-score">' + c.match_score +
          ' 分 <span style="font-size:14px;color:#606266">' + esc(c.match_result || "") + "</span></div>";
        html += '<div class="ai-list">';
        var adv = analysis.advantages || [], risks = analysis.risks || [], miss = analysis.missing || [];
        for (var a = 0; a < adv.length; a++) html += '<div class="adv">✓ ' + esc(adv[a]) + "</div>";
        for (var r = 0; r < risks.length; r++) html += '<div class="risk">△ ' + esc(risks[r]) + "</div>";
        for (var m = 0; m < miss.length; m++) html += '<div style="color:#909399">? ' + esc(miss[m]) + "</div>";
        if (analysis.action) html += '<div style="margin-top:6px;color:#1a73e8">→ ' + esc(analysis.action) + "</div>";
        html += "</div></div>";
      }

      html += '<div id="dTalkBox"></div>';
      html += '<div class="detail-section"><h4>基础信息</h4><div class="detail-kv">' +
        '<span class="k">性别</span><span>' + esc(c.gender) + "</span>" +
        '<span class="k">学历</span><span>' + esc(c.education) + "</span>" +
        '<span class="k">院校</span><span>' + esc(c.school) + "</span>" +
        '<span class="k">现居地</span><span>' + esc(c.location) + "</span>" +
        '<span class="k">英语</span><span>' + esc(c.english_level) + "</span>" +
        '<span class="k">年限</span><span>' + (c.years_exp !== null && c.years_exp !== undefined ? c.years_exp + " 年" : "") + "</span>" +
        '<span class="k">意向岗位</span><span>' + esc(c.intended_job) + "</span>" +
        '<span class="k">期望薪资</span><span>' + esc(c.salary_expect) + "</span>" +
        '<span class="k">拟面试时间</span><span>' + esc(c.interview_time || "") + "</span>" +
        "</div></div>";
      html += '<div class="detail-section"><h4>联系方式</h4><div class="detail-kv">' +
        '<span class="k">手机</span><span>' + esc(c.phone) + "</span>" +
        '<span class="k">微信</span><span>' + esc(c.wechat) + "</span>" +
        '<span class="k">邮箱</span><span>' + esc(c.email) + "</span>" +
        "</div></div>";
      // V7：录用文件 / 信息填写程序
      html += '<div class="detail-section"><h4>录用文件</h4>' +
        '<div style="font-size:12px;color:#909399;margin-bottom:6px">' +
        (c.status === "待录用" ? "当前状态：待录用，可生成录用文件。" : "如需生成录用文件，请先将状态改为「待录用」。") +
        '</div><div id="offerBox">加载中…</div></div>';
      // V7.4：候选人关联的简历文件
      html += '<div class="detail-section"><h4>简历文件</h4><div id="dResumeBox">加载中…</div></div>';
      // 工作经历 / 项目经历（BOSS/前程无忧式）
      var workHtml = expListHtml(c.work_experience);
      var projHtml = expListHtml(c.project_experience);
      html += '<div class="detail-section"><h4>工作经历</h4>';
      if (workHtml) {
        html += workHtml;
      } else if (c.raw_text) {
        html += '<div style="color:#909399;font-size:12px">暂未整理，可点下方「AI 整理经历」从原始文本中提取</div>';
      } else {
        html += '<div style="color:#909399;font-size:12px">暂无工作经历（可在编辑中补充原始文本后整理）</div>';
      }
      html += "</div>";
      html += '<div class="detail-section"><h4>项目经历</h4>';
      if (projHtml) {
        html += projHtml;
      } else if (c.raw_text) {
        html += '<div style="color:#909399;font-size:12px">暂未整理，可点下方「AI 整理经历」从原始文本中提取</div>';
      } else {
        html += '<div style="color:#909399;font-size:12px">暂无项目经历</div>';
      }
      html += "</div>";
      if ((!workHtml || !projHtml) && c.raw_text) {
        html += '<div class="detail-section"><button class="btn btn-primary btn-sm" id="dBtnExp">AI 整理经历</button></div>';
      }
      if (c.notes) {
        html += '<div class="detail-section"><h4>备注</h4><div style="font-size:13px">' + esc(c.notes) + "</div></div>";
      }
      if (c.raw_text) {
        html += '<div class="detail-section"><h4>原始文本 <button class="btn btn-sm" id="dBtnRaw">展开</button></h4>' +
          '<div id="dRawBox" style="display:none;font-size:12px;background:#fafbfc;border:1px solid #ebeef5;border-radius:6px;padding:10px;white-space:pre-wrap;max-height:260px;overflow-y:auto">' +
          esc(c.raw_text) + "</div></div>";
      }

      html += '<div class="detail-section"><h4>操作记录</h4><div class="timeline">';
      var logs = c.logs || [];
      for (var l = 0; l < logs.length; l++) {
        html += '<div class="timeline-item"><div>' + esc(logs[l].action) +
          (logs[l].detail ? " - " + esc(logs[l].detail) : "") +
          '</div><div class="t">' + esc(logs[l].created_at) + "</div></div>";
      }
      html += "</div></div>";

      $("drawerBody").innerHTML = html;
      if (window.ResumeUI) window.ResumeUI.renderCandidateResumes(cid, "dResumeBox");

      $("dBtnMatch").addEventListener("click", function () { doMatch(cid); });
      $("dBtnOffer").addEventListener("click", function () {
        if (c.status !== "待录用" &&
            !confirm("当前状态不是「待录用」，仍要生成录用文件吗？")) return;
        offerLaunch(cid);
      });
      $("dBtnTalk").addEventListener("click", function () { doTalk(cid); });
      $("dBtnEdit").addEventListener("click", function () {
        editingCandId = cid;
        $("candModalTitle").innerHTML = "";
        $("candModalTitle").appendChild(document.createTextNode("编辑候选人"));
        fillCandForm(c); showCandForm(true);
        closeDrawer(); openModal("candModal");
      });
      $("dBtnDel").addEventListener("click", function () {
        if (confirm("确定删除该候选人？")) {
          api("/api/candidates/" + cid, { method: "DELETE" })
            .then(function () { toast("已删除", "success"); closeDrawer(); loadCandidates(); });
        }
      });
      $("dBtnArch").addEventListener("click", function () {
        var isArch = candState.mode === "archived";
        api("/api/candidates/" + cid + (isArch ? "/unarchive" : "/archive"), { method: "POST", body: "{}" })
          .then(function () {
            toast(isArch ? "已恢复至在途候选人" : "已归档", "success");
            closeDrawer();
            loadCandidates();
          })["catch"](function (e) { toast(e.message, "error"); });
      });
      $("dStatus").addEventListener("change", function () {
        var newStatus = this.value;
        api("/api/candidates/" + cid, { method: "PUT", body: JSON.stringify({ status: newStatus }) })
          .then(function () {
            toast("状态已更新", "success");
            loadCandidates();
            if (newStatus === "待录用" && confirm("是否进行录用流程文件填写？")) {
              offerLaunch(cid);
            }
          });
      });
      var rawBtn = $("dBtnRaw");
      if (rawBtn) {
        rawBtn.addEventListener("click", function () {
          var box = $("dRawBox");
          var show = box.style.display !== "block";
          box.style.display = show ? "block" : "none";
          rawBtn.innerHTML = "";
          rawBtn.appendChild(document.createTextNode(show ? "收起" : "展开"));
        });
      }
      var expBtn = $("dBtnExp");
      if (expBtn) {
        expBtn.addEventListener("click", function () {
          expBtn.disabled = true;
          expBtn.innerHTML = "";
          expBtn.appendChild(document.createTextNode("AI 整理中..."));
          api("/api/candidates/" + cid + "/experiences", { method: "POST", body: "{}" })
            .then(function () {
              toast("工作/项目经历已整理", "success");
              openDrawer(cid);
            })["catch"](function (e) {
              toast(e.message, "error");
              expBtn.disabled = false;
              expBtn.innerHTML = "";
              expBtn.appendChild(document.createTextNode("AI 整理经历"));
            });
        });
      }

      loadOfferRecords(cid);
      addClass($("drawerMask"), "show");
      addClass($("candDrawer"), "show");
    });
  }

  function closeDrawer() {
    removeClass($("drawerMask"), "show");
    removeClass($("candDrawer"), "show");
  }
  // V7.4：供简历收件箱从候选人记录跳转详情
  window.openCandidateDrawer = openDrawer;
  $("btnCloseDrawer").addEventListener("click", closeDrawer);
  $("drawerMask").addEventListener("click", closeDrawer);

  function doMatch(cid) {
    toast("AI 匹配评分中...", "");
    api("/api/candidates/" + cid + "/match", { method: "POST", body: "{}" })
      .then(function (data) {
        toast("匹配完成: " + data.score + " 分（" + data.result + "）", "success");
        openDrawer(cid); loadCandidates();
      })["catch"](function (e) { toast("匹配失败: " + e.message, "error"); });
  }

  function doTalk(cid) {
    var box = $("dTalkBox");
    box.innerHTML = '<div class="talk-box">AI 生成话术中...</div>';
    api("/api/candidates/" + cid + "/talk", { method: "POST", body: "{}" })
      .then(function (data) {
        var html = '<div class="talk-box">' + esc(data.talk) +
          '<div style="margin-top:8px"><button class="btn btn-sm" id="dBtnCopyTalk">复制话术</button></div></div>';
        box.innerHTML = html;
        $("dBtnCopyTalk").addEventListener("click", function () {
          copyText(data.talk, "话术已复制");
        });
      })["catch"](function (e) {
        box.innerHTML = '<div class="talk-box">' + esc(e.message) + "</div>";
      });
  }

  // ---------- 设置 ----------
  function loadSettings() {
    api("/api/settings").then(function (s) {
      $("sApiKey").value = s.deepseek_api_key || "";
      $("sBaseUrl").value = s.deepseek_base_url || "";
      $("sModel").value = s.deepseek_model || "";
      $("sCompany").value = s.company_name || "";
      $("sAiEnabled").value = s.ai_enabled || "1";
      $("sStrong").value = s.threshold_strong || "85";
      $("sNormal").value = s.threshold_normal || "60";
      $("sOfferExe").value = s.offer_exe_path || "";
      $("sOfferOutput").value = s.offer_output_dir || "";
      var hide = String(s.hidden_nav_pages || "").split(",");
      var map = [["navOverview","overview"],["navJobs","jobs"],["navBoss","boss"],
                 ["navBoss732","boss732"],["navAi","ai"],["navCandidates","candidates"],
                 ["navResume","resume"],["navOffers","offers"]];
      for (var i = 0; i < map.length; i++) {
        var cb = $(map[i][0]);
        if (cb) cb.checked = hide.indexOf(map[i][1]) < 0;
      }
      applyNavVisibility(s.hidden_nav_pages || "");
      if (window.ResumeUI) window.ResumeUI.loadSettings(s);
    });
  }

  $("btnSaveSettings").addEventListener("click", function () {
    var d = {
      deepseek_api_key: $("sApiKey").value, deepseek_base_url: $("sBaseUrl").value,
      deepseek_model: $("sModel").value, company_name: $("sCompany").value,
      ai_enabled: $("sAiEnabled").value, threshold_strong: $("sStrong").value,
      threshold_normal: $("sNormal").value,
      offer_exe_path: $("sOfferExe").value,
      offer_output_dir: $("sOfferOutput").value
    };
    var hide = [];
    var map = [["navOverview","overview"],["navJobs","jobs"],["navBoss","boss"],
               ["navBoss732","boss732"],["navAi","ai"],["navCandidates","candidates"],
               ["navResume","resume"],["navOffers","offers"]];
    for (var hi = 0; hi < map.length; hi++) {
      var cb = $(map[hi][0]);
      if (cb && !cb.checked) hide.push(map[hi][1]);
    }
    d.hidden_nav_pages = hide.join(",");
    api("/api/settings", { method: "PUT", body: JSON.stringify(d) })
      .then(function () {
        $("settingsTip").innerHTML = "";
        $("settingsTip").appendChild(document.createTextNode("已保存"));
        setTimeout(function () { $("settingsTip").innerHTML = ""; }, 2000);
        refreshAiStatus();
        applyNavVisibility(d.hidden_nav_pages);
        toast("设置已保存", "success");
      })["catch"](function (e) { toast(e.message, "error"); });
  });

  // ================= V7：录用办理 / 信息自动填写程序 =================
  function offerOpenOutput() {
    api("/api/offer/open-output", { method: "POST", body: "{}" })
      .then(function (d) { toast("已打开输出目录", "success"); })
      ["catch"](function (e) { toast(e.message, "error"); });
  }

  function offerCheck() {
    api("/api/offer/info").then(function (info) {
      var el = $("offerSettingsTip");
      if (el) {
        el.innerHTML = "";
        el.appendChild(document.createTextNode(
          info.exe_exists ? ("已找到：" + info.exe_path) : ("未找到：" + info.exe_path)
        ));
        el.style.color = info.exe_exists ? "#67c23a" : "#f56c6c";
      }
      if ($("offerExeTip")) {
        $("offerExeTip").innerHTML = "";
        $("offerExeTip").appendChild(document.createTextNode(
          info.exe_exists ? ("信息填写程序：已就绪 · " + info.output_dir)
                          : "信息填写程序：未找到（请在系统设置中填写路径）"
        ));
      }
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function offerLaunch(cid) {
    api("/api/offer/launch", {
      method: "POST", body: JSON.stringify({ candidate_id: cid })
    }).then(function (d) {
      toast("已启动信息填写程序：" + (d.candidate_name || ""), "success");
      if ($("offerBox")) loadOfferRecords(cid);
      if ($("page-offers") && $("page-offers").className.indexOf("active") >= 0) {
        loadOfferBoard();
      }
    })["catch"](function (e) {
      toast("启动失败：" + e.message, "error");
      if ($("offerBox")) loadOfferRecords(cid);
    });
  }

  function loadOfferRecords(cid) {
    var box = $("offerBox");
    if (!box) return;
    api("/api/offer/records?candidate_id=" + cid + "&limit=10").then(function (rows) {
      var html = "";
      if (!rows || !rows.length) {
        html = '<div style="color:#909399;font-size:12px">暂无办理记录。点上方「生成录用文件」启动信息填写程序。</div>';
      } else {
        html = '<div class="timeline">';
        for (var i = 0; i < rows.length; i++) {
          var r = rows[i];
          var good = r.status === "success";
          html += '<div class="timeline-item"><div>' +
            (good ? "✓ " : "✕ ") + esc(r.action === "launch" ? "生成录用文件" : r.action) +
            ' - <span style="color:' + (good ? "#67c23a" : "#f56c6c") + '">' +
            (good ? "成功" : "失败") + "</span></div>" +
            '<div class="t">' + esc(r.created_at) + " · " + esc(r.message || "") + "</div></div>";
        }
        html += "</div>";
      }
      box.innerHTML = html;
      api("/api/offer/files?candidate_id=" + cid).then(function (res) {
        if (!res || !res.files || !res.files.length) return;
        var fh = '<div style="margin-top:8px;font-size:12px"><b>已生成文件</b></div>';
        for (var j = 0; j < res.files.length; j++) {
          var f = res.files[j];
          fh += '<div style="font-size:12px;color:#606266;padding:2px 0">· ' +
            esc(f.name) + ' <span style="color:#909399">' + esc(f.mtime) + "</span></div>";
        }
        box.innerHTML += fh;
      })["catch"](function () {});
    })["catch"](function (e) {
      box.innerHTML = '<div style="color:#f56c6c;font-size:12px">' + esc(e.message) + "</div>";
    });
  }

  function loadOfferBoard() {
    api("/api/offer/board").then(function (d) {
      var tb = $("offerPendingTbody");
      if (!tb) return;
      var rows = d.pending || [];
      $("offerPendingCount").innerHTML = "";
      $("offerPendingCount").appendChild(document.createTextNode("共 " + rows.length + " 人"));
      if (!rows.length) {
        tb.innerHTML = '<tr><td colspan="6" style="color:#909399;text-align:center;padding:26px">暂无「待录用」候选人。候选人状态改为待录用后会自动出现在这里。</td></tr>';
      } else {
        var html = "";
        for (var i = 0; i < rows.length; i++) {
          var c = rows[i];
          html += '<tr data-offer-cid="' + c.id + '">' +
            "<td><b>" + esc(c.name) + "</b></td>" +
            "<td>" + esc(c.intended_job || "") + "</td>" +
            "<td>" + esc(c.education || "") + "</td>" +
            "<td>" + esc(c.salary_expect || "") + "</td>" +
            "<td>" + esc(String(c.updated_at || "").slice(0, 16)) + "</td>" +
            '<td><button class="btn btn-primary btn-sm" data-offer-launch="' + c.id + '">生成录用文件</button></td></tr>';
        }
        tb.innerHTML = html;
        each(tb.querySelectorAll("[data-offer-launch]"), function (btn) {
          btn.addEventListener("click", function (e) {
            e.stopPropagation();
            offerLaunch(+btn.getAttribute("data-offer-launch"));
          });
        });
        each(tb.querySelectorAll("tr[data-offer-cid]"), function (tr) {
          tr.addEventListener("dblclick", function () {
            openDrawer(+tr.getAttribute("data-offer-cid"));
          });
        });
      }
      if ($("offerExeTip")) {
        $("offerExeTip").innerHTML = "";
        $("offerExeTip").appendChild(document.createTextNode(
          d.exe_exists ? ("信息填写程序：已就绪 · " + d.output_dir)
                       : "信息填写程序：未找到（请在系统设置中填写路径）"
        ));
      }
      var rb = $("offerRecordsTbody");
      if (rb) {
        var recs = d.records || [];
        if (!recs.length) {
          rb.innerHTML = '<tr><td colspan="5" style="color:#909399;text-align:center;padding:22px">暂无办理记录</td></tr>';
        } else {
          var rh = "";
          for (var k = 0; k < recs.length; k++) {
            var r = recs[k];
            rh += "<tr><td>" + esc(r.created_at) + "</td><td>" + esc(r.candidate_name) +
              "</td><td>" + esc(r.action === "launch" ? "生成录用文件" : r.action) +
              '</td><td style="color:' + (r.status === "success" ? "#67c23a" : "#f56c6c") + '">' +
              (r.status === "success" ? "成功" : "失败") + "</td><td>" + esc(r.message || "") + "</td></tr>";
          }
          rb.innerHTML = rh;
        }
      }
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  $("btnOfferRefresh").addEventListener("click", loadOfferBoard);
  $("btnOfferOpenOutput").addEventListener("click", offerOpenOutput);
  $("btnOfferOpenOutput2").addEventListener("click", offerOpenOutput);
  $("btnOfferCheck").addEventListener("click", offerCheck);

  // ================= V6.0：BOSS 推荐牛人工作台 =================
  var BOSS_MODE_LABEL = { lite: "Lite 只读", standard: "Standard 增强",
                          readonly: "Lite 只读", review: "Standard 增强", auto: "限额自动（未开放）" };
  var BOSS_DECISION_LABEL = { greet: "推荐", review: "待确认", skip: "不推荐" };
  var BOSS_STATUS_LABEL = { new: "新采集", scored: "已评分", approved: "已通过", rejected: "已拒绝",
                            imported: "已导入", pending_reply: "待回复", contacted: "已沟通",
                            skipped: "不推荐", blocked: "黑名单" };
  var bossState = { tasks: [], task: null, queue: [], runId: null, cand: null, modalTaskId: null };

  function bossTaskById(id) {
    return findIn(bossState.tasks, function (t) { return String(t.id) === String(id); });
  }

  function bossFilters(task) {
    try { return JSON.parse((task && task.filters_json) || "{}"); } catch (e) { return {}; }
  }

  function bossMode(task) {
    var m = String((task && task.mode) || "lite").toLowerCase();
    return m === "standard" ? "standard" : "lite";
  }

  function bossModeLabel(task) {
    return bossMode(task) === "standard" ? "Standard 增强" : "Lite 只读";
  }

  function bossCopy(text) {
    text = String(text || "");
    if (!text || text === "—") { toast("没有可复制的话术", "error"); return; }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        toast("话术已复制，去 BOSS 粘贴发送", "success");
      })["catch"](function () { bossCopyFallback(text); });
    } else {
      bossCopyFallback(text);
    }
  }

  function bossCopyFallback(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.style.cssText = "position:fixed;left:-9999px;top:0";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); toast("话术已复制，去 BOSS 粘贴发送", "success"); }
    catch (e) { toast("复制失败，请手动选中话术复制", "error"); }
    document.body.removeChild(ta);
  }

  // 本地页面 ↔ Edge 插件桥：只发白名单动作
  var bossBridgeSeq = 0;
  var bossBridgeCallbacks = {};
  function bossBridge(type, payload, cb) {
    var id = "boss_" + Date.now() + "_" + (++bossBridgeSeq);
    bossBridgeCallbacks[id] = cb || function () {};
    window.postMessage({ __aiBoss: true, type: type, payload: payload || {}, requestId: id }, location.origin);
    setTimeout(function () {
      if (bossBridgeCallbacks[id]) {
        var f = bossBridgeCallbacks[id];
        delete bossBridgeCallbacks[id];
        f({ ok: false, error: "插件未响应：请确认 Edge 插件已重新加载，并打开 BOSS 页面" });
      }
    }, 45000);
  }

  window.addEventListener("message", function (e) {
    if (e.origin !== location.origin) return;
    var d = e.data;
    if (!d || d.__aiBossResult !== true) return;
    var cb = bossBridgeCallbacks[d.requestId];
    if (!cb) return;
    delete bossBridgeCallbacks[d.requestId];
    cb(d);
  });

  function bossPluginPayload(c) {
    return {
      task_id: bossState.task ? bossState.task.id : null,
      candidate_id: c.id,
      run_id: bossState.runId,
      boss_id: c.boss_id || "",
      name: c.name || "",
      source_page: c.source_page || "recommend",
      frame_url: c.frame_url || "",
      page_url: c.page_url || ""
    };
  }

  function bossLocate(c) {
    api("/api/boss/candidates/" + c.id + "/locate", { method: "POST", body: "{}" })
      .then(function () {
        bossBridge("BOSS_LOCATE", bossPluginPayload(c), function (res) {
          if (res && res.ok) {
            if (res.page === "chat") toast("已打开聊天：" + (c.name || "候选人"), "success");
            else toast("已定位并高亮：" + (c.name || "候选人") + "，请在 BOSS 点击该卡片", "success");
          } else {
            toast((res && res.error) || "定位失败，请手动在 BOSS 搜索", "error");
          }
        });
      })["catch"](function (e) { toast(e.message, "error"); });
  }

  function bossOpenResume(c) {
    if (bossMode(bossState.task) !== "standard") {
      toast("Lite 模式不自动打开简历：请手动打开，再用插件「采集当前简历」", "error");
      return;
    }
    if (c.resume_text) {
      toast("这份简历已经采集过了；如需更新，请手动打开后点插件「采集当前简历」", "error");
      return;
    }
    api("/api/boss/candidates/" + c.id + "/resume/start", { method: "POST", body: "{}" })
      .then(function (d) {
        var payload = bossPluginPayload(c);
        payload.run_id = d.limits && d.limits.run_id ? d.limits.run_id : bossState.runId;
        bossBridge("BOSS_OPEN_RESUME", payload, function (res) {
          if (res && res.ok) {
            toast("简历已采集并复筛", "success");
            loadBossQueue();
            if (bossState.cand && bossState.cand.id === c.id) openBossCand(c.id);
          } else {
            toast((res && res.error) || "未检测到简历，请手动打开后点插件采集", "error");
          }
        });
      })["catch"](function (e) { toast(e.message, "error"); });
  }

  function bossPrefill(c) {
    var greeting = String(c.greeting || "").trim();
    if (!greeting) { toast("还没有话术，请先点「AI 复核」生成", "error"); return; }
    var chat = bossIsChat(c);
    if (!chat) {
      bossCopy(greeting);
      toast("新候选人还没有聊天窗口：话术已复制，请在 BOSS 点“打招呼”后粘贴发送", "success");
      return;
    }
    api("/api/boss/candidates/" + c.id + "/prefill", { method: "POST", body: "{}" })
      .then(function () {
        var payload = bossPluginPayload(c);
        payload.greeting = greeting;
        bossBridge("BOSS_PREFILL", payload, function (res) {
          if (res && res.ok) toast("已填入聊天框，请确认后自己发送", "success");
          else {
            bossCopy(greeting);
            toast((res && res.error) || "未找到聊天框，已复制话术", "error");
          }
        });
      })["catch"](function (e) { toast(e.message, "error"); });
  }

  function bossReason(c) {
    if (c.status === "pending_reply" || c.status === "contacted") {
      var last = String(c.last_message || "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
      var prefix = c.status === "pending_reply" ? "待回复" : "已沟通";
      return prefix + (last ? "：" + last.slice(0, 60) : "");
    }
    var r = {};
    try { r = JSON.parse(c.reason_json || "{}"); } catch (e) {}
    var out = [];
    if (r.llm) {
      out = (r.llm.risks || []).concat(r.llm.matched || []);
    }
    if (!out.length) out = (r.warnings || []);
    if (!out.length) {
      var hard = r.hard || [];
      for (var i = 0; i < hard.length; i++) {
        if (hard[i].ok === false) out.push(hard[i].detail);
      }
    }
    if (!out.length && c.decision === "greet") out = ["规则命中，建议打招呼"];
    if (!out.length && c.decision === "review") out = ["建议人工确认"];
    if (!out.length && c.decision === "skip") out = ["未达到推荐阈值"];
    if (!out.length) out = ["—"];
    return String(out[0] || "—").replace(/^\s+|\s+$/g, "").slice(0, 100);
  }

  function bossGreeting(c) {
    var s = String(c.greeting || "").replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "");
    return s || "—";
  }

  function bossStatusBadge(status) {
    var cls = "tag-gray";
    if (status === "scored") cls = "tag-blue";
    else if (status === "approved") cls = "tag-green";
    else if (status === "imported") cls = "tag-green";
    else if (status === "rejected") cls = "tag-red";
    else if (status === "blocked") cls = "tag-red";
    else if (status === "pending_reply") cls = "tag-orange";
    else if (status === "contacted") cls = "tag-blue";
    else if (status === "skipped") cls = "tag-gray";
    return '<span class="tag ' + cls + '">' + esc(BOSS_STATUS_LABEL[status] || status || "—") + "</span>";
  }

  function bossDecisionBadge(dec) {
    var cls = dec === "greet" ? "tag-green" : dec === "review" ? "tag-orange" : "tag-gray";
    return '<span class="tag ' + cls + '">' + esc(BOSS_DECISION_LABEL[dec] || dec || "—") + "</span>";
  }

  function bossScoreClass(n) {
    n = +n || 0;
    return n >= 80 ? "high" : n >= 65 ? "mid" : "low";
  }

  function renderBossTaskSelect() {
    var sel = $("bossTaskSelect");
    if (!sel) return;
    sel.innerHTML = "";
    if (!bossState.tasks.length) {
      var o0 = document.createElement("option");
      o0.value = "";
      o0.appendChild(document.createTextNode("（无任务）"));
      sel.appendChild(o0);
      return;
    }
    for (var i = 0; i < bossState.tasks.length; i++) {
      var t = bossState.tasks[i];
      var o = document.createElement("option");
      o.value = String(t.id);
      o.appendChild(document.createTextNode((t.name || "BOSS 任务") + " · " + (t.job_title || "未关联岗位") + " · " + bossModeLabel(t)));
      sel.appendChild(o);
    }
    if (bossState.task) sel.value = String(bossState.task.id);
  }

  function showBossEmpty(show) {
    $("bossEmpty").style.display = show ? "block" : "none";
    $("bossMain").style.display = show ? "none" : "block";
  }

  function loadBoss() {
    api("/api/boss/tasks").then(function (tasks) {
      bossState.tasks = tasks || [];
      var saved = null;
      try { saved = localStorage.getItem("v53_boss_task"); } catch (e) {}
      var task = saved ? bossTaskById(saved) : null;
      if (!task && bossState.tasks.length) task = bossState.tasks[0];
      bossState.task = task;
      renderBossTaskSelect();
      if (!task) {
        showBossEmpty(true);
        return;
      }
      showBossEmpty(false);
      renderBossTaskInfo();
      renderBossPluginInfo();
      loadBossQueue();
      loadBossRun();
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function bossFilterSummary(task) {
    var f = bossFilters(task);
    var parts = [];
    if (f.age_min || f.age_max) parts.push("年龄 " + (f.age_min || "不限") + "-" + (f.age_max || "不限"));
    if (f.education) parts.push("学历 " + f.education);
    if (f.years_min) parts.push("经验≥" + f.years_min + "年");
    if (f.city) parts.push("城市 " + f.city);
    if (f.active) parts.push(f.active);
    if (f.keyword) parts.push("关键词 " + f.keyword);
    if (String(f.resume_pass) === "1") parts.push("简历通过才推荐");
    return parts.length ? parts.join(" · ") : "未设置额外筛选（按岗位要求）";
  }

  function renderBossTaskInfo() {
    var t = bossState.task;
    if (!t) return;
    var stats = t.stats || {};
    var total = bossState.queue && bossState.queue.length ? bossState.queue.length : (stats.total || 0);
    var mode = bossMode(t);
    var box = $("bossTaskInfo");
    var badge = $("bossModeBadge");
    if (badge) {
      badge.textContent = bossModeLabel(t);
      badge.className = "tag " + (mode === "standard" ? "tag-orange" : "tag-blue");
    }
    var html = '<div class="boss-kv">' +
      '<span class="k">岗位</span><span>' + esc(t.job_title || "未关联") + "</span>" +
      '<span class="k">模式</span><span><span class="tag ' + (mode === "standard" ? "tag-orange" : "tag-blue") + '">' + esc(bossModeLabel(t)) + "</span></span>" +
      '<span class="k">筛选条件</span><span>' + esc(bossFilterSummary(t)) + "</span>" +
      '<span class="k">看简历</span><span>' + (mode === "standard" ? ("每次最多 " + esc(t.resume_cap || 3) + " 份（每天硬上限 10）") : "Lite 不自动打开") + "</span>" +
      '<span class="k">沟通方式</span><span>' + (String(t.send_mode || "copy") === "prefill" ? "预填话术，人工发送" : "复制话术，人工发送") + "</span>" +
      '<span class="k">工作时间</span><span>' + esc(t.work_start || "09:00") + " - " + esc(t.work_end || "18:00") + "</span>" +
      '<span class="k">已采集</span><span>' + esc(total) + " 人</span>" +
      "</div>";
    box.innerHTML = html;
  }

  function renderBossPluginInfo() {
    var t = bossState.task;
    if (!t) return;
    var mode = bossMode(t);
    var html = '<div style="font-size:13px;line-height:1.9;color:#606266">' +
      "<div>任务 ID：<b>" + esc(t.id) + "</b> · 模式：<b>" + esc(bossModeLabel(t)) + "</b></div>" +
      "<ol style='margin:6px 0 0 18px;padding:0'>" +
      "<li>Edge 扩展重新加载 <code>src/extension</code>（开发者模式）</li>" +
      "<li>打开 BOSS「推荐牛人」，先用 BOSS 自带筛选器设好条件</li>" +
      "<li>点扩展图标 →「扫描当前 BOSS 页面」（会读 iframe 里的卡片）</li>" +
      "<li>回到本页刷新：先看「推荐」，再点「看简历」/「去沟通」</li>" +
      "</ol>" +
      (mode === "standard"
        ? '<div style="margin-top:6px;color:#b45309">Standard：看简历会前台打开 BOSS 简历，单次 ≤ ' + esc(t.resume_cap || 3) + ' 份、每天 ≤ 10 份；遇验证码/异常立即停。</div>'
        : '<div style="margin-top:6px;color:#1a73e8">Lite：只扫卡片、评分、定位、复制话术；要自动看简历请把任务改成 Standard。</div>') +
      '<div style="margin-top:4px;color:#606266">聊天页：<b>待回复</b> = 对方最后发来消息；<b>已沟通</b> = 我方最后发出（送达/已读）。</div>' +
      '<div style="margin-top:10px"><span class="tag tag-orange">不会自动点“打招呼”，不会发送任何消息</span></div>' +
      '<div style="margin-top:8px;color:#909399">没有 BOSS 登录态时，可先点「导入演示数据」查看完整效果。</div>' +
      '<div style="margin-top:6px"><a href="/static/mock/boss.html" target="_blank">打开本地 BOSS 演示页（测试插件采集）</a></div>' +
      "</div>";
    $("bossPluginInfo").innerHTML = html;
  }

  function bossApplyQuickFilter(filter) {
    var sd = $("bossFilterStatus"), dd = $("bossFilterDecision");
    if (filter === "greet" || filter === "review" || filter === "skip") {
      dd.value = filter;
      sd.value = "";
    } else {
      sd.value = filter;
      dd.value = "";
    }
    renderBossQueue();
  }

  function renderBossStats() {
    var q = bossState.queue || [];
    var n = { total: q.length, greet: 0, review: 0, pending: 0, contacted: 0 };
    for (var i = 0; i < q.length; i++) {
      var c = q[i];
      var chat = bossIsChat(c);
      if (c.status === "contacted") n.contacted++;
      if (c.status === "pending_reply") n.pending++;
      if (!chat) {
        if (c.decision === "greet") n.greet++;
        else if (c.decision === "review") n.review++;
      }
    }
    var html = '<div class="stat-card green clickable" data-boss-filter="greet"><div class="num">' + n.greet + '</div><div class="label">推荐</div></div>' +
      '<div class="stat-card orange clickable" data-boss-filter="review"><div class="num">' + n.review + '</div><div class="label">待确认</div></div>' +
      '<div class="stat-card red clickable" data-boss-filter="pending_reply" title="对方最后发来消息，尚未回复"><div class="num">' + n.pending + '</div><div class="label">待回复</div></div>' +
      '<div class="stat-card cyan clickable" data-boss-filter="contacted" title="最后一条消息由我方发出（送达/已读）"><div class="num">' + n.contacted + '</div><div class="label">已沟通</div></div>';
    $("bossStats").innerHTML = html;
    each($("bossStats").querySelectorAll("[data-boss-filter]"), function (card) {
      card.addEventListener("click", function () {
        bossApplyQuickFilter(card.getAttribute("data-boss-filter"));
      });
    });
  }

  function loadBossQueue() {
    if (!bossState.task) return;
    api("/api/boss/queue?task_id=" + encodeURIComponent(bossState.task.id)).then(function (list) {
      bossState.queue = list || [];
      renderBossStats();
      renderBossQueue();
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function bossCandById(id) {
    return findIn(bossState.queue, function (c) { return String(c.id) === String(id); });
  }

  function bossBaseInfo(c) {
    var parts = [];
    if (c.age) parts.push(c.age + "岁");
    if (c.education) parts.push(c.education);
    if (c.years_exp) parts.push(c.years_exp + "年");
    if (c.city) parts.push(c.city);
    if (c.salary) parts.push(c.salary);
    if (c.active_status) parts.push(c.active_status);
    return parts.length ? parts.join(" · ") : "—";
  }

  function renderBossQueue() {
    var tb = $("bossTable").getElementsByTagName("tbody")[0];
    var dec = $("bossFilterDecision").value;
    var st = $("bossFilterStatus").value;
    var kw = ($("bossSearch").value || "").replace(/^\s+|\s+$/g, "").toLowerCase();
    var rows = [], shown = 0;
    for (var i = 0; i < bossState.queue.length; i++) {
      var c = bossState.queue[i];
      var chat = bossIsChat(c);
      if (dec && c.decision !== dec) continue;
      if (dec === "skip" && chat) continue;
      if (st && c.status !== st) continue;
      if (kw) {
        var hay = ((c.name || "") + " " + (c.tags || "") + " " + (c.school || "") + " " + (c.city || "")).toLowerCase();
        if (hay.indexOf(kw) < 0) continue;
      }
      shown++;
      var g = bossGreeting(c);
      var actions = '<button class="btn btn-sm boss-view" data-id="' + c.id + '">详情</button>';
      if (chat) {
        actions += ' <button class="btn btn-sm btn-primary boss-chat" data-id="' + c.id + '">打开聊天</button>';
      } else {
        if (bossMode(bossState.task) === "standard" && !c.resume_text) {
          actions += ' <button class="btn btn-sm boss-open-resume" data-id="' + c.id + '">看简历</button>';
        }
        if (c.decision === "greet" || c.decision === "review") {
          actions += ' <button class="btn btn-sm btn-success boss-locate" data-id="' + c.id + '">去沟通</button>';
        }
      }
      var statusHtml;
      if (c.status === "pending_reply") statusHtml = '<span class="tag tag-orange">待回复</span>';
      else if (c.status === "contacted") statusHtml = '<span class="tag tag-blue">已沟通</span>';
      else if (c.status === "approved") statusHtml = '<span class="tag tag-green">已通过</span>';
      else if (c.status === "imported") statusHtml = '<span class="tag tag-green">已导入</span>';
      else if (c.status === "rejected" || c.status === "blocked") statusHtml = '<span class="tag tag-red">已忽略</span>';
      else statusHtml = '<span class="tag tag-gray">' + (c.resume_text ? "已看简历" : "未看简历") + "</span>";
      rows.push('<tr data-id="' + c.id + '">' +
        '<td class="boss-nowrap"><b>' + esc(c.name || "—") + "</b>" +
        (c.job_title ? '<div class="boss-sub">' + esc(c.job_title) + "</div>" : "") + "</td>" +
        '<td class="boss-base-cell">' + esc(bossBaseInfo(c)) + "</td>" +
        '<td><span class="boss-score ' + bossScoreClass(c.match_score) + '">' + esc(c.match_score === null || c.match_score === undefined ? "—" : c.match_score) + "</span></td>" +
        "<td>" + (chat ? '<span class="tag tag-gray">已联系</span>' : bossDecisionBadge(c.decision)) + "</td>" +
        "<td>" + statusHtml + "</td>" +
        '<td class="boss-reason-cell">' + esc(bossReason(c)) + "</td>" +
        '<td class="boss-greeting-cell" title="' + esc(g) + '">' + esc(g.slice(0, 42)) + (g.length > 42 ? "…" : "") + "</td>" +
        '<td><div class="boss-actions">' + actions + "</div></td>" +
        "</tr>");
    }
    if (!rows.length) {
      rows.push('<tr><td colspan="8" style="color:#909399;text-align:center;padding:26px">' +
        (bossState.queue.length ? "当前筛选没有匹配的候选人" : "暂无候选人：请用 Edge 插件扫描 BOSS 推荐页，或点「导入演示数据」") +
        "</td></tr>");
    }
    tb.innerHTML = rows.join("");
    $("bossQueueCount").innerHTML = "";
    $("bossQueueCount").appendChild(document.createTextNode("共 " + bossState.queue.length + " 人，显示 " + shown + " 人"));
    $("bossTableFooter").innerHTML = "";
    $("bossTableFooter").appendChild(document.createTextNode(
      bossMode(bossState.task) === "standard"
        ? "Standard：看简历会在前台打开 BOSS 简历，单次 ≤ " + (bossState.task.resume_cap || 3) + " 份；不会发送消息。"
        : "Lite：只扫卡片、评分、定位、复制话术；不会打开简历，也不会发送消息。"));

    each(tb.querySelectorAll(".boss-view"), function (b) {
      b.addEventListener("click", function () { openBossCand(+b.getAttribute("data-id")); });
    });
    each(tb.querySelectorAll(".boss-open-resume"), function (b) {
      b.addEventListener("click", function () {
        var c = bossCandById(+b.getAttribute("data-id"));
        if (c) bossOpenResume(c);
      });
    });
    each(tb.querySelectorAll(".boss-locate, .boss-chat"), function (b) {
      b.addEventListener("click", function () {
        var c = bossCandById(+b.getAttribute("data-id"));
        if (c) bossLocate(c);
      });
    });
  }

  function loadBossRun() {
    if (!bossState.task) return;
    api("/api/boss/runs?task_id=" + encodeURIComponent(bossState.task.id)).then(function (runs) {
      if (!runs || !runs.length) {
        bossState.runId = null;
        $("bossReport").textContent = "暂无报告：先导入演示数据或让插件采集，再点「生成报告」。";
        return;
      }
      bossState.runId = runs[0].id;
      api("/api/boss/runs/" + runs[0].id).then(function (d) {
        $("bossReport").textContent = d.report || "暂无报告";
      });
    })["catch"](function () {});
  }

  function openBossTaskModal(task) {
    bossState.modalTaskId = task ? task.id : null;
    $("bossTaskModalTitle").innerHTML = "";
    $("bossTaskModalTitle").appendChild(document.createTextNode(task ? "编辑 BOSS 任务" : "新建 BOSS 任务"));
    api("/api/jobs").then(function (jobs) {
      var sel = $("btJob");
      sel.innerHTML = "";
      if (!jobs || !jobs.length) { toast("请先到「岗位管理」新增岗位", "error"); return; }
      for (var i = 0; i < jobs.length; i++) {
        var o = document.createElement("option");
        o.value = String(jobs[i].id);
        o.appendChild(document.createTextNode(jobs[i].title || ("岗位 " + jobs[i].id)));
        sel.appendChild(o);
      }
      fillEduSelect($("btEducation"), "按岗位学历");
      var f = bossFilters(task);
      $("btName").value = task ? (task.name || "") : "";
      sel.value = String(task && task.job_id ? task.job_id : jobs[0].id);
      $("btMode").value = bossMode(task);
      $("btResumeCap").value = task ? (task.resume_cap || 3) : 3;
      $("btSendMode").value = task ? (task.send_mode || "copy") : "copy";
      $("btPerRun").value = task ? (task.per_run_cap || 3) : 3;
      $("btDaily").value = task ? (task.daily_cap || 20) : 20;
      $("btWorkStart").value = task ? (task.work_start || "09:00") : "09:00";
      $("btWorkEnd").value = task ? (task.work_end || "18:00") : "18:00";
      $("btAgeMin").value = f.age_min || "";
      $("btAgeMax").value = f.age_max || "";
      $("btEducation").value = f.education || "";
      $("btYearsMin").value = f.years_min || "";
      $("btCity").value = f.city || "";
      $("btActive").value = f.active || "";
      $("btKeyword").value = f.keyword || "";
      $("btResumePass").checked = String(f.resume_pass) === "1";
      $("btGreeting").value = task ? (task.greeting_template || "") : "";
      openModal("bossTaskModal");
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function readBossTaskForm() {
    var filters = {
      age_min: $("btAgeMin").value ? +$("btAgeMin").value : null,
      age_max: $("btAgeMax").value ? +$("btAgeMax").value : null,
      education: $("btEducation").value,
      years_min: $("btYearsMin").value ? +$("btYearsMin").value : null,
      city: $("btCity").value.replace(/^\s+|\s+$/g, ""),
      active: $("btActive").value,
      keyword: $("btKeyword").value.replace(/^\s+|\s+$/g, ""),
      resume_pass: $("btResumePass").checked ? 1 : 0
    };
    return {
      name: $("btName").value.replace(/^\s+|\s+$/g, "") || ("BOSS 任务 " + new Date().getMonth() + "-" + new Date().getDate()),
      job_id: +$("btJob").value,
      mode: $("btMode").value || "lite",
      resume_cap: +$("btResumeCap").value || 3,
      send_mode: $("btSendMode").value || "copy",
      auto_open_resume: 0,
      per_run_cap: +$("btPerRun").value || 3,
      daily_cap: +$("btDaily").value || 20,
      min_interval_sec: 45,
      max_interval_sec: 180,
      work_start: $("btWorkStart").value || "09:00",
      work_end: $("btWorkEnd").value || "18:00",
      filters_json: filters,
      greeting_template: $("btGreeting").value
    };
  }

  function saveBossTask() {
    var d = readBossTaskForm();
    if (!d.job_id) { toast("请选择岗位", "error"); return; }
    var req = bossState.modalTaskId
      ? api("/api/boss/tasks/" + bossState.modalTaskId, { method: "PUT", body: JSON.stringify(d) })
      : api("/api/boss/tasks", { method: "POST", body: JSON.stringify(d) });
    req.then(function (t) {
      try { localStorage.setItem("v53_boss_task", String(t.id)); } catch (e) {}
      closeModal("bossTaskModal");
      toast("任务已保存", "success");
      loadBoss();
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  // B3：按「业务渠道」判断，优先 source_channel，缺失时回退 source_page（兼容旧数据）。
  // 约定：source_channel ∈ unknown / delivered / recommend / revived；
  // 旧数据无 source_channel 时，source_page="chat" 归入 delivered，其余按来源页、缺省 recommend。
  function bossChannel(c) {
    var ch = c ? c.source_channel : null;
    if (ch !== undefined && ch !== null && ch !== "") { return String(ch); }
    var pg = c ? c.source_page : null;
    if (pg === "chat") { return "delivered"; }
    return pg || "recommend";
  }
  function bossIsUnknown(c) { return bossChannel(c) === "unknown"; }
  function bossIsChat(c) {
    return bossChannel(c) === "delivered" || c.status === "contacted" || c.status === "pending_reply";
  }

  function bossDecision(id, action) {
    api("/api/boss/candidates/" + id + "/decision", {
      method: "POST", body: JSON.stringify({ action: action })
    }).then(function () {
      toast(action === "approve" ? "已标记通过（只读阶段不会发送）" : "已标记拒绝", "success");
      loadBossQueue();
      loadBossRun();
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function bossImport(id) {
    api("/api/boss/candidates/" + id + "/import", { method: "POST", body: "{}" })
      .then(function (d) {
        toast(d.message || "已导入在途候选人", "success");
        loadBossQueue();
      })["catch"](function (e) { toast(e.message, "error"); });
  }

  function openBossCand(id) {
    api("/api/boss/candidates/" + id).then(function (c) {
      bossState.cand = c;
      $("bossCandTitle").innerHTML = "";
      $("bossCandTitle").appendChild(document.createTextNode((c.name || "候选人") + " · BOSS 详情"));
      var r = {};
      try { r = JSON.parse(c.reason_json || "{}"); } catch (e) {}
      var matched = (r.llm && r.llm.matched) || [];
      var risks = (r.llm && r.llm.risks) || r.warnings || [];
      var isChat = bossIsChat(c);
      var isUnknown = bossIsUnknown(c);
      var stageLabel = c.resume_text ? "已看简历" : "未看简历";
      var html = '<div class="ai-card"><div class="ai-score">' + esc(c.match_score === null || c.match_score === undefined ? "—" : c.match_score) +
        ' 分 <span style="font-size:14px;color:#606266">' + esc(isChat ? "已联系" : (BOSS_DECISION_LABEL[c.decision] || c.decision || "")) + "</span>" +
        ' <span class="tag ' + (c.resume_text ? "tag-green" : "tag-gray") + '">' + esc(stageLabel) + "</span>" +
        ' <span class="tag tag-blue">' + esc(bossModeLabel(bossState.task)) + "</span></div>" +
        '<div class="ai-list">';
      for (var i = 0; i < matched.length; i++) html += '<div class="adv">✓ ' + esc(matched[i]) + "</div>";
      for (var k = 0; k < risks.length; k++) html += '<div class="risk">△ ' + esc(risks[k]) + "</div>";
      html += "</div></div>";
      html += '<div class="detail-section"><h4>基础信息</h4><div class="detail-kv">' +
        '<span class="k">姓名</span><span>' + esc(c.name) + "</span>" +
        '<span class="k">年龄</span><span>' + esc(c.age) + "</span>" +
        '<span class="k">学历</span><span>' + esc(c.education) + "</span>" +
        '<span class="k">院校</span><span>' + esc(c.school) + "</span>" +
        '<span class="k">年限</span><span>' + esc(c.years_exp) + "</span>" +
        '<span class="k">城市</span><span>' + esc(c.city) + "</span>" +
        '<span class="k">期望薪资</span><span>' + esc(c.salary) + "</span>" +
        '<span class="k">活跃</span><span>' + esc(c.active_status) + "</span>" +
        '<span class="k">标签</span><span>' + esc(c.tags) + "</span>" +
        '<span class="k">BOSS ID</span><span>' + esc(c.boss_id) + "</span>" +
        '<span class="k">简历阶段</span><span>' + esc(stageLabel) + (c.resume_opened_at ? "（" + esc(c.resume_opened_at) + "）" : "") + "</span>" +
        '<span class="k">来源页</span><span>' + esc(c.source_page || "recommend") + "</span>" +
        '<span class="k">来源渠道</span><span>' + esc(c.source || "—") + "</span>" +
        "</div></div>";
      if (c.source_page === "chat") {
        var senderLabel = c.last_sender === "me" ? "我方" : (c.last_sender === "them" ? "对方" : "未知");
        html += '<div class="detail-section"><h4>聊天情况</h4><div class="detail-kv">' +
          '<span class="k">状态</span><span>' + esc(BOSS_STATUS_LABEL[c.status] || c.status) + "</span>" +
          '<span class="k">最后消息</span><span>' + esc(c.last_message || "—") + "</span>" +
          '<span class="k">最后时间</span><span>' + esc(c.last_time || "—") + "</span>" +
          '<span class="k">最后发送方</span><span>' + esc(senderLabel) + "</span>" +
          '<span class="k">未读</span><span>' + esc(c.unread || 0) + "</span>" +
          "</div></div>";
      }
      html += '<div class="detail-section"><h4>筛选硬条件</h4><div class="ai-list">';
      var hard = r.hard || [];
      for (var h = 0; h < hard.length; h++) {
        html += '<div class="' + (hard[h].ok ? "adv" : "risk") + '">' + (hard[h].ok ? "✓ " : "✗ ") +
          esc(hard[h].name) + "：" + esc(hard[h].detail) + "</div>";
      }
      if (!hard.length) html += '<div style="color:#909399">无硬筛记录</div>';
      html += "</div></div>";
      if (c.source_page !== "chat") {
        html += '<div class="detail-section"><h4>话术草稿（只读，不会发送）</h4>' +
          '<textarea id="bossCandGreeting" rows="4" style="width:100%;border:1px solid #dcdfe6;border-radius:6px;padding:8px;font-size:13px">' +
          esc(c.greeting || "") + "</textarea></div>";
      }
      if (c.resume_text) {
        html += '<div class="detail-section"><h4>在线简历文本</h4><pre class="boss-report" style="max-height:220px">' +
          esc(c.resume_text) + "</pre></div>";
      }
      $("bossCandBody").innerHTML = html;
      $("bossCandApprove").disabled = isUnknown;
      $("bossCandReject").disabled = isUnknown;
      $("bossCandImport").disabled = isUnknown;
      $("bossCandRescreen").disabled = isUnknown;
      var canOpenResume = !isUnknown && bossMode(bossState.task) === "standard" && !c.resume_text;
      $("bossCandOpenResume").disabled = !canOpenResume;
      $("bossCandOpenResume").textContent = isUnknown ? "来源待确认，暂不可看简历" :
        (bossMode(bossState.task) !== "standard" ? "Lite 模式不看简历" : (c.resume_text ? "已采集简历" : "看简历"));
      $("bossCandLocate").disabled = !(c.boss_id || c.name);
      $("bossCandCopy").disabled = !c.greeting;
      $("bossCandPrefill").disabled = !c.greeting;
      openModal("bossCandModal");
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function bossCandAct(action) {
    var c = bossState.cand;
    if (!c) return;
    // B3：不再因「聊天会话 / source_page=chat」禁用通过 / 拒绝 / AI 复核 / 导入；
    // 仅 unknown 渠道拦截自动批量操作，其余按业务渠道一律放行。
    var channel = bossChannel(c);
    if (channel === "unknown" && (action === "approve" || action === "reject" || action === "import" || action === "rescreen")) {
      toast("来源待确认：该候选人渠道未确认，暂不可自动操作", "error");
      return;
    }
    if (action === "approve" || action === "reject" || action === "import" || action === "rescreen") {
      toast("只读测试模式（test_mode=1）：仅记录草稿 / 本地台账，干跑、未执行，不会发送消息或点击 BOSS", "success");
    }
    if (action === "locate") {
      bossLocate(c);
    } else if (action === "open_resume") {
      bossOpenResume(c);
    } else if (action === "copy") {
      var ta0 = $("bossCandGreeting");
      bossCopy(ta0 ? ta0.value : c.greeting);
    } else if (action === "prefill") {
      var ta1 = $("bossCandGreeting");
      var cc = {};
      for (var kk in c) { if (c.hasOwnProperty(kk)) cc[kk] = c[kk]; }
      if (ta1) cc.greeting = ta1.value;
      bossPrefill(cc);
    } else if (action === "approve" || action === "reject") {
      var body = { action: action };
      var ta = $("bossCandGreeting");
      if (ta) body.greeting = ta.value;
      api("/api/boss/candidates/" + c.id + "/decision", { method: "POST", body: JSON.stringify(body) })
        .then(function () {
          toast(action === "approve" ? "已标记通过（不会发送）" : "已标记忽略", "success");
          closeModal("bossCandModal");
          loadBossQueue();
        })["catch"](function (e) { toast(e.message, "error"); });
    } else if (action === "import") {
      api("/api/boss/candidates/" + c.id + "/import", { method: "POST", body: "{}" })
        .then(function (d) {
          toast(d.message || "已导入在途候选人", "success");
          closeModal("bossCandModal");
          loadBossQueue();
        })["catch"](function (e) { toast(e.message, "error"); });
    } else if (action === "block") {
      if (!c.boss_id) { toast("缺少 BOSS ID，无法加入黑名单", "error"); return; }
      api("/api/boss/blacklist", { method: "POST", body: JSON.stringify({ boss_id: c.boss_id, name: c.name, reason: "手动加入" }) })
        .then(function () { toast("已加入黑名单", "success"); closeModal("bossCandModal"); loadBossQueue(); })
        ["catch"](function (e) { toast(e.message, "error"); });
    } else if (action === "rescreen") {
      api("/api/boss/candidates/" + c.id + "/rescreen", { method: "POST", body: "{}" })
        .then(function () { toast("已重新评分", "success"); openBossCand(c.id); loadBossQueue(); })
        ["catch"](function (e) { toast(e.message, "error"); });
    }
  }

  function finishBossReport() {
    if (!bossState.runId) { toast("暂无运行记录，请先导入演示数据或让插件采集", "error"); return; }
    api("/api/boss/runs/" + bossState.runId + "/finish", { method: "POST", body: "{}" })
      .then(function (d) {
        $("bossReport").textContent = d.report || "暂无报告";
        toast("报告已生成", "success");
      })["catch"](function (e) { toast(e.message, "error"); });
  }

  $("bossTaskSelect").addEventListener("change", function () {
    var t = bossTaskById(this.value);
    if (!t) return;
    bossState.task = t;
    try { localStorage.setItem("v53_boss_task", String(t.id)); } catch (e) {}
    renderBossTaskInfo();
    renderBossPluginInfo();
    loadBossQueue();
    loadBossRun();
  });
  $("btnBossNewTask").addEventListener("click", function () { openBossTaskModal(null); });
  $("btnBossEmptyNew").addEventListener("click", function () { openBossTaskModal(null); });
  $("btnBossEditTask").addEventListener("click", function () { if (bossState.task) openBossTaskModal(bossState.task); });
  $("btnBossConfig").addEventListener("click", function () { if (bossState.task) openBossTaskModal(bossState.task); });
  $("btnBossTaskSave").addEventListener("click", saveBossTask);
  $("btnBossRefresh").addEventListener("click", loadBoss);
  $("btnBossDemo").addEventListener("click", function () {
    if (!bossState.task) { toast("请先新建任务", "error"); return; }
    api("/api/boss/demo", { method: "POST", body: JSON.stringify({ task_id: bossState.task.id }) })
      .then(function (d) {
        toast("已导入演示数据 " + d.count + " 人", "success");
        bossState.runId = d.run_id;
        loadBossQueue();
        loadBossRun();
      })["catch"](function (e) { toast(e.message, "error"); });
  });
  $("btnBossReport").addEventListener("click", finishBossReport);
  $("btnBossOpenBoss").addEventListener("click", function () {
    window.open("https://www.zhipin.com/web/chat/recommend", "_blank");
  });
  $("bossFilterDecision").addEventListener("change", renderBossQueue);
  $("bossFilterStatus").addEventListener("change", renderBossQueue);
  $("bossSearch").addEventListener("input", renderBossQueue);
  $("bossCandLocate").addEventListener("click", function () { bossCandAct("locate"); });
  $("bossCandOpenResume").addEventListener("click", function () { bossCandAct("open_resume"); });
  $("bossCandCopy").addEventListener("click", function () { bossCandAct("copy"); });
  $("bossCandPrefill").addEventListener("click", function () { bossCandAct("prefill"); });
  $("bossCandApprove").addEventListener("click", function () { bossCandAct("approve"); });
  $("bossCandReject").addEventListener("click", function () { bossCandAct("reject"); });
  $("bossCandImport").addEventListener("click", function () { bossCandAct("import"); });
  $("bossCandBlock").addEventListener("click", function () { bossCandAct("block"); });
  $("bossCandRescreen").addEventListener("click", function () { bossCandAct("rescreen"); });

  // ---------- 岗位视图切换（岗位管理 / 已归档岗位） ----------
  $("jobSegNormal").addEventListener("click", function () { setJobMode("normal"); });
  $("jobSegArchived").addEventListener("click", function () { setJobMode("archived"); });

  // ---------- 学历下拉：岗位管理与在途候选人共用同一份选项 ----------
  fillEduSelect($("cEducation"), null);
  fillEduSelect($("jEducation"), "不限");

  // ---------- 启动 ----------
  buildCandHeader();
  refreshAiStatus();
  loadOverview();
  loadSchedule();
  loadJobOptions();
})();
