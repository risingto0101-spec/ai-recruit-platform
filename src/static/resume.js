/* V7.4 简历收件箱 UI（ES5，兼容 Edge 109 / 旧内核） */
(function () {
  "use strict";

  var state = {
    status: "pending",
    items: [],
    counts: {},
    rules: [],
    jobs: [],
    token: "",
    editingRule: null,
    scanItems: []
  };

  function $(id) { return document.getElementById(id); }

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function toast(msg, type) {
    if (window.toast) { window.toast(msg, type); return; }
    var el = $("toast");
    if (!el) return;
    el.textContent = msg;
    el.className = "toast show " + (type || "");
    setTimeout(function () { el.className = "toast"; }, 2600);
  }

  function ensureToken() {
    if (state.token) return Promise.resolve(state.token);
    return fetch("/api/resume/token", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        state.token = (j.data && j.data.token) || "";
        return state.token;
      });
  }

  function api(path, opts) {
    opts = opts || {};
    return ensureToken().then(function (token) {
      var headers = opts.headers || {};
      headers["X-Resume-Token"] = token;
      if (opts.body && typeof opts.body === "string" && !headers["Content-Type"]) {
        headers["Content-Type"] = "application/json";
      }
      return fetch(path, {
        method: opts.method || "GET",
        headers: headers,
        body: opts.body,
        cache: "no-store"
      });
    }).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok || !j.success) throw new Error((j && j.error) || ("HTTP " + r.status));
        return j.data;
      });
    });
  }

  function apiJson(path, method, body) {
    return api(path, { method: method, body: JSON.stringify(body || {}) });
  }

  // ---------------- 列表 ----------------
  function load() {
    var q = $("resumeSearch") ? $("resumeSearch").value.replace(/^\s+|\s+$/g, "") : "";
    return api("/api/resume/items?status=" + encodeURIComponent(state.status) +
      "&q=" + encodeURIComponent(q) + "&limit=300")
      .then(function (d) {
        state.items = d.items || [];
        state.counts = d.counts || {};
        renderStats();
        renderItems();
        renderBadge();
        return loadRules();
      })["catch"](function (e) {
        toast("加载简历收件箱失败：" + e.message, "error");
      });
  }

  function renderStats() {
    var box = $("resumeStats");
    if (!box) return;
    var c = state.counts || {};
    var defs = [
      ["pending", "待确认", c.pending || 0],
      ["archived", "已归档", c.archived || 0],
      ["imported", "已导入", c.imported || 0],
      ["failed", "失败/丢失", (c.failed || 0) + (c.missing || 0)]
    ];
    var h = "";
    for (var i = 0; i < defs.length; i++) {
      h += '<div class="resume-stat ' + defs[i][0] + '"><b>' + defs[i][2] +
        "</b><span>" + defs[i][1] + "</span></div>";
    }
    box.innerHTML = h;
  }

  function parsedLine(it) {
    var p = it.parsed || {};
    var bits = [];
    if (p.intended_job) bits.push(esc(p.intended_job));
    if (p.phone) bits.push(esc(p.phone));
    if (p.education) bits.push(esc(p.education));
    if (p.years_exp) bits.push(esc(p.years_exp) + " 年");
    return bits.join(" · ");
  }

  function renderItems() {
    var tb = document.querySelector("#resumeTable tbody");
    if (!tb) return;
    if (!state.items.length) {
      tb.innerHTML = '<tr><td colspan="8"><div class="resume-empty">暂无记录。' +
        '浏览器下载简历后会自动出现在这里，也可以拖入文件或扫描文件夹。</div></td></tr>';
    } else {
      var h = "";
      for (var i = 0; i < state.items.length; i++) {
        var it = state.items[i];
        var p = it.parsed || {};
        var st = it.status || "pending";
        var ops = "";
        if (st === "pending" || st === "failed" || st === "archived") {
          ops += '<button class="btn btn-primary" data-act="confirm" data-id="' + it.id + '">' +
            (st === "archived" ? "导入" : "处理") + "</button>";
        }
        if (st === "archived" || st === "imported") {
          ops += '<button class="btn" data-act="open" data-id="' + it.id + '">打开</button>';
          ops += '<button class="btn" data-act="reveal" data-id="' + it.id + '">定位</button>';
        }
        if (it.candidate_id) {
          ops += '<button class="btn" data-act="candidate" data-id="' + it.candidate_id + '">候选人</button>';
        }
        if (st !== "ignored") {
          ops += '<button class="btn btn-danger" data-act="ignore" data-id="' + it.id + '">忽略</button>';
        }
        h += "<tr data-id=\"" + it.id + "\">" +
          '<td><input type="checkbox" class="resume-check" data-id="' + it.id + '"' +
          (st === "ignored" ? " disabled" : "") + "></td>" +
          "<td><div class=\"resume-file-name\">" + esc(it.original_name || it.stored_name || "") +
          "</div><div class=\"resume-file-sub\">" + esc(it.page_title || it.source_url || "") + "</div></td>" +
          '<td><div class="resume-ident"><div class="name">' + esc(p.name || "未识别") + "</div>" +
          '<div class="muted">' + parsedLine(it) + "</div></div></td>" +
          "<td>" + esc(it.source || "") + "</td>" +
          "<td>" + esc(it.size_text || "") + "</td>" +
          "<td>" + esc(it.created_at || "") + "</td>" +
          '<td><span class="resume-status ' + st + '">' + esc(it.status_text || st) + "</span></td>" +
          '<td><div class="resume-ops">' + ops + "</div></td></tr>";
      }
      tb.innerHTML = h;
    }
    $("resumeFooter").textContent = "共 " + state.items.length + " 条";
    var all = $("resumeAll");
    if (all) all.checked = false;
    updateBatchBar();
  }

  function renderBadge() {
    var n = (state.counts && state.counts.pending) || 0;
    var el = $("resumeNavBadge");
    if (!el) return;
    el.textContent = n > 99 ? "99+" : String(n);
    el.style.display = n > 0 ? "inline-block" : "none";
  }

  function refreshBadge() {
    return api("/api/resume/items?status=pending&limit=1").then(function (d) {
      state.counts = d.counts || {};
      renderBadge();
    })["catch"](function () {});
  }

  // ---------------- 单条操作 ----------------
  function openConfirm(id) {
    var w = window.open("/resume/confirm/" + id, "resumeConfirm" + id,
      "width=640,height=780,menubar=no,toolbar=no,location=no,status=no,resizable=yes,scrollbars=yes");
    if (!w) { toast("确认窗口被浏览器拦截，请允许弹出窗口", "error"); return; }
    var timer = setInterval(function () {
      if (w.closed) {
        clearInterval(timer);
        load();
      }
    }, 800);
  }

  function act(actName, id) {
    if (actName === "confirm") { openConfirm(id); return; }
    if (actName === "candidate") {
      if (window.openCandidateDrawer) window.openCandidateDrawer(id);
      return;
    }
    if (actName === "ignore") {
      if (!confirm("忽略这条简历？记录会保留，可稍后在「已忽略」中查看。")) return;
      apiJson("/api/resume/items/" + id + "/ignore", "POST", {}).then(function () {
        toast("已忽略", "success"); load();
      })["catch"](function (e) { toast(e.message, "error"); });
      return;
    }
    if (actName === "open" || actName === "reveal") {
      apiJson("/api/resume/items/" + id + "/" + actName, "POST", {}).then(function (d) {
        if (actName === "open") toast("已打开文件", "success");
      })["catch"](function (e) { toast(e.message, "error"); });
    }
  }

  // ---------------- 批量 ----------------
  function checkedIds() {
    var out = [];
    var boxes = document.querySelectorAll(".resume-check:checked");
    for (var i = 0; i < boxes.length; i++) out.push(parseInt(boxes[i].getAttribute("data-id"), 10));
    return out;
  }

  function updateBatchBar() {
    var ids = checkedIds();
    var bar = $("resumeBatchBar");
    if (!bar) return;
    bar.style.display = ids.length ? "flex" : "none";
    $("resumeChecked").textContent = ids.length;
  }

  function batchArchive() {
    var ids = checkedIds();
    if (!ids.length) { toast("请先勾选待确认记录", "error"); return; }
    var ruleId = $("resumeBatchRule").value;
    var doImport = $("resumeBatchImport").checked;
    if (!ruleId) { toast("请先在系统设置新增归档规则", "error"); return; }
    if (!confirm("将 " + ids.length + " 条简历归档到所选位置？")) return;
    var i = 0, ok = 0, fail = 0;
    function next() {
      if (i >= ids.length) {
        toast("批量归档完成：成功 " + ok + "，失败 " + fail, fail ? "error" : "success");
        load();
        return;
      }
      var id = ids[i++];
      apiJson("/api/resume/items/" + id + "/archive", "POST", {
        rule_id: parseInt(ruleId, 10), import: doImport ? 1 : 0,
        duplicate: "ask"
      }).then(function () { ok++; next(); })["catch"](function () { fail++; next(); });
    }
    next();
  }

  function batchIgnore() {
    var ids = checkedIds();
    if (!ids.length) { toast("请先勾选记录", "error"); return; }
    if (!confirm("忽略选中的 " + ids.length + " 条？")) return;
    var i = 0;
    function next() {
      if (i >= ids.length) { load(); return; }
      apiJson("/api/resume/items/" + ids[i++] + "/ignore", "POST", {})
        .then(next)["catch"](next);
    }
    next();
  }

  // ---------------- 上传 / 扫描 ----------------
  function uploadFiles(files) {
    if (!files || !files.length) return;
    var arr = [];
    for (var i = 0; i < files.length; i++) arr.push(files[i]);
    var done = 0, ids = [];
    toast("正在上传 " + arr.length + " 个文件…", "");
    function next() {
      if (done >= arr.length) {
        toast("已上传 " + ids.length + " 个文件", "success");
        load().then(function () {
          if (ids.length === 1) openConfirm(ids[0]);
        });
        return;
      }
      var f = arr[done++];
      var fd = new FormData();
      fd.append("file", f);
      ensureToken().then(function (token) {
        return fetch("/api/resume/upload", {
          method: "POST", headers: { "X-Resume-Token": token }, body: fd
        });
      }).then(function (r) { return r.json(); }).then(function (j) {
        if (j.success) ids.push(j.data.item.id);
        next();
      })["catch"](function () { next(); });
    }
    next();
  }

  function openScan() {
    if (!state.rules.length) {
      toast("请先在系统设置新增归档规则", "error");
      return;
    }
    fillRuleSelect($("resumeScanRule"));
    $("resumeScanTable").querySelector("tbody").innerHTML = "";
    $("resumeScanTip").textContent = "";
    $("resumeScanModal").classList.add("show");
    $("resumeScanModal").style.display = "flex";
  }

  function scanPreview() {
    var folder = $("resumeScanFolder").value.replace(/^\s+|\s+$/g, "");
    if (!folder) { toast("请填写文件夹路径", "error"); return; }
    $("resumeScanTip").textContent = "扫描中…";
    apiJson("/api/resume/scan", "POST", {
      folder: folder,
      days: parseInt($("resumeScanDays").value || "0", 10),
      recursive: $("resumeScanRecursive").value === "1",
      limit: 500
    }).then(function (d) {
      state.scanItems = d.items || [];
      var tb = $("resumeScanTable").querySelector("tbody");
      if (!state.scanItems.length) {
        tb.innerHTML = '<tr><td colspan="6"><div class="resume-empty">没有找到可归档的简历文件</div></td></tr>';
      } else {
        var h = "";
        for (var i = 0; i < state.scanItems.length; i++) {
          var it = state.scanItems[i];
          h += "<tr><td><input type=\"checkbox\" class=\"resume-scan-check\" data-path=\"" +
            esc(it.path) + "\"" + (it.already ? " disabled" : "") + "></td>" +
            '<td><div class="resume-file-name">' + esc(it.name) + "</div>" +
            '<div class="resume-file-sub">' + esc(it.path) + "</div></td>" +
            "<td>" + esc(it.parsed_name || "未识别") + (it.parsed_job ? " · " + esc(it.parsed_job) : "") + "</td>" +
            "<td>" + esc(it.size_text) + "</td><td>" + esc(it.mtime) + "</td>" +
            "<td>" + (it.already ? "已归档" : (it.rule_name ? esc(it.rule_name) : "未匹配规则")) + "</td></tr>";
        }
        tb.innerHTML = h;
      }
      $("resumeScanTip").textContent = "找到 " + state.scanItems.length + " 个文件";
    })["catch"](function (e) {
      $("resumeScanTip").textContent = "";
      toast(e.message, "error");
    });
  }

  function scanArchive() {
    var boxes = document.querySelectorAll(".resume-scan-check:checked");
    var paths = [];
    for (var i = 0; i < boxes.length; i++) paths.push(boxes[i].getAttribute("data-path"));
    if (!paths.length) { toast("请勾选要归档的文件", "error"); return; }
    var ruleId = $("resumeScanRule").value;
    if (!ruleId) { toast("请选择归档位置", "error"); return; }
    if (!confirm("归档选中的 " + paths.length + " 个文件？")) return;
    apiJson("/api/resume/scan/archive", "POST", {
      folder: $("resumeScanFolder").value,
      paths: paths, rule_id: parseInt(ruleId, 10), import: 1, duplicate: "ask"
    }).then(function (d) {
      toast("归档完成：成功 " + d.ok + "，失败 " + d.errors.length,
        d.errors.length ? "error" : "success");
      $("resumeScanModal").classList.remove("show");
      $("resumeScanModal").style.display = "none";
      load();
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  // ---------------- 设置 ----------------
  function fillRuleSelect(sel) {
    if (!sel) return;
    var h = "";
    for (var i = 0; i < state.rules.length; i++) {
      var r = state.rules[i];
      if (String(r.enabled) === "0") continue;
      h += '<option value="' + r.id + '">' + esc(r.name) + (r.folder ? " · " + esc(r.folder) : "") + "</option>";
    }
    sel.innerHTML = h || '<option value="">（请先新增规则）</option>';
  }

  function loadRules() {
    return api("/api/resume/rules").then(function (rules) {
      state.rules = rules || [];
      fillRuleSelect($("resumeBatchRule"));
      fillRuleSelect($("resumeScanRule"));
      renderRuleTable();
      return rules;
    })["catch"](function () { return []; });
  }

  function renderRuleTable() {
    var tb = document.querySelector("#resumeRuleTable tbody");
    if (!tb) return;
    if (!state.rules.length) {
      tb.innerHTML = '<tr><td colspan="8"><div class="resume-empty">还没有归档规则。点「+ 新增规则」设置目标文件夹与命名方式。</div></td></tr>';
      return;
    }
    var h = "";
    for (var i = 0; i < state.rules.length; i++) {
      var r = state.rules[i];
      var match = [];
      if (r.match_sites) match.push(esc(r.match_sites));
      if (r.match_keywords) match.push(esc(r.match_keywords));
      h += "<tr><td><div class=\"rule-name\">" + esc(r.name) + "</div>" +
        (String(r.is_default) === "1" ? '<span class="section-tip">默认</span>' : "") + "</td>" +
        '<td class="rule-folder" title="' + esc(r.folder) + '">' + esc(r.folder) +
        (r.subfolder_pattern ? '<br><span class="muted">子目录：' + esc(r.subfolder_pattern) + "</span>" : "") + "</td>" +
        "<td><code>" + esc(r.pattern) + "</code></td>" +
        "<td>" + (match.join("<br>") || '<span class="muted">默认规则</span>') + "</td>" +
        "<td>" + esc(r.job_title || "") + "</td>" +
        "<td>" + (String(r.auto_import) === "1" ? "是" : "否") + "</td>" +
        "<td>" + (String(r.enabled) === "1" ? "启用" : "停用") + "</td>" +
        '<td><div class="resume-ops"><button class="btn btn-sm" data-rule-edit="' + r.id + '">编辑</button>' +
        '<button class="btn btn-sm btn-danger" data-rule-del="' + r.id + '">删除</button></div></td></tr>';
    }
    tb.innerHTML = h;
  }

  function loadJobOptions(selected) {
    var sel = $("rrJob");
    var h = '<option value="">不指定（按识别结果匹配）</option>';
    for (var i = 0; i < state.jobs.length; i++) {
      var j = state.jobs[i];
      h += '<option value="' + j.id + '"' + (String(j.id) === String(selected) ? " selected" : "") + ">" +
        esc(j.title) + (j.job_no ? " · " + esc(j.job_no) : "") + "</option>";
    }
    sel.innerHTML = h;
  }

  function openRuleModal(rule) {
    state.editingRule = rule || null;
    $("resumeRuleTitle").textContent = rule ? "编辑归档规则" : "新增归档规则";
    $("rrName").value = rule ? rule.name : "";
    $("rrFolder").value = rule ? rule.folder : "";
    $("rrSubfolder").value = rule ? (rule.subfolder_pattern || "") : "";
    $("rrPattern").value = rule ? rule.pattern : "{姓名}_{应聘岗位}_{日期}";
    $("rrSites").value = rule ? (rule.match_sites || "") : "";
    $("rrKeywords").value = rule ? (rule.match_keywords || "") : "";
    $("rrSource").value = rule ? (rule.source_label || "") : "";
    $("rrAutoImport").value = rule ? String(rule.auto_import) : "1";
    $("rrAutoArchive").value = rule ? String(rule.auto_archive) : "0";
    $("rrDefault").value = rule ? String(rule.is_default) : "0";
    $("rrEnabled").value = rule ? String(rule.enabled) : "1";
    $("rrTip").textContent = "";
    loadJobOptions(rule ? rule.default_job_id : "");
    $("resumeRuleModal").classList.add("show");
    $("resumeRuleModal").style.display = "flex";
    previewRule();
  }

  function previewRule() {
    var pattern = $("rrPattern").value || "{姓名}_{应聘岗位}_{日期}";
    apiJson("/api/resume/preview", "POST", {
      pattern: pattern, subfolder_pattern: $("rrSubfolder").value, ext: "pdf"
    }).then(function (d) {
      $("rrPreview").textContent = (d.folder ? d.folder + "\\" : "") + d.filename;
    })["catch"](function (e) { $("rrPreview").textContent = e.message; });
  }

  function saveRule() {
    var body = {
      name: $("rrName").value, folder: $("rrFolder").value,
      subfolder_pattern: $("rrSubfolder").value,
      pattern: $("rrPattern").value,
      match_sites: $("rrSites").value, match_keywords: $("rrKeywords").value,
      source_label: $("rrSource").value,
      default_job_id: $("rrJob").value || null,
      auto_import: $("rrAutoImport").value, auto_archive: $("rrAutoArchive").value,
      is_default: $("rrDefault").value, enabled: $("rrEnabled").value
    };
    var req = state.editingRule
      ? apiJson("/api/resume/rules/" + state.editingRule.id, "PUT", body)
      : apiJson("/api/resume/rules", "POST", body);
    req.then(function () {
      toast("规则已保存", "success");
      $("resumeRuleModal").classList.remove("show");
      $("resumeRuleModal").style.display = "none";
      loadRules();
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function deleteRule(id) {
    if (!confirm("删除这条归档规则？历史记录会保留。")) return;
    apiJson("/api/resume/rules/" + id, "DELETE", {}).then(function () {
      toast("已删除", "success"); loadRules();
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function validateFolder() {
    var folder = $("rrFolder").value.replace(/^\s+|\s+$/g, "");
    if (!folder) { toast("请填写文件夹路径", "error"); return; }
    apiJson("/api/resume/validate-folder", "POST", { folder: folder, create: 1 })
      .then(function (d) { $("rrFolder").value = d.folder; toast("路径可用", "success"); })
      ["catch"](function (e) { toast(e.message, "error"); });
  }

  function loadSettings(s) {
    if (!s) return;
    if ($("sResumeEnabled")) $("sResumeEnabled").value = s.resume_enabled || "1";
    if ($("sResumeConfirm")) $("sResumeConfirm").value = s.resume_confirm || "1";
    if ($("sResumeDuplicate")) $("sResumeDuplicate").value = s.resume_duplicate || "ask";
    if ($("sResumeCollision")) $("sResumeCollision").value = s.resume_collision || "rename";
    if ($("sResumeExt")) $("sResumeExt").value = s.resume_allowed_ext || ".pdf,.docx,.doc,.txt,.md,.rtf";
    if ($("sResumeMinKb")) $("sResumeMinKb").value = s.resume_min_kb || "20";
    if ($("sResumeIgnore")) $("sResumeIgnore").value = s.resume_ignore_keywords || "";
    if ($("sResumeMove")) $("sResumeMove").value = s.resume_move || "1";
    if ($("sResumeImportStatus")) $("sResumeImportStatus").value = s.resume_import_status || "待联系";
    loadRules();
  }

  function saveSettings() {
    var d = {
      resume_enabled: $("sResumeEnabled").value,
      resume_confirm: $("sResumeConfirm").value,
      resume_duplicate: $("sResumeDuplicate").value,
      resume_collision: $("sResumeCollision").value,
      resume_allowed_ext: $("sResumeExt").value,
      resume_min_kb: $("sResumeMinKb").value,
      resume_ignore_keywords: $("sResumeIgnore").value,
      resume_move: $("sResumeMove").value,
      resume_import_status: $("sResumeImportStatus").value
    };
    apiJson("/api/settings", "PUT", d).then(function () {
      $("resumeSettingsTip").textContent = "已保存";
      setTimeout(function () { $("resumeSettingsTip").textContent = ""; }, 2000);
      toast("归档设置已保存", "success");
    })["catch"](function (e) { toast(e.message, "error"); });
  }

  function renderCandidateResumes(cid, boxId) {
    var box = $(boxId);
    if (!box) return;
    api("/api/resume/candidate/" + cid).then(function (rows) {
      if (!rows || !rows.length) {
        box.innerHTML = '<div style="color:#909399;font-size:12px">暂无关联简历。可在「简历收件箱」归档并导入。</div>';
        return;
      }
      var h = "";
      for (var i = 0; i < rows.length; i++) {
        var r = rows[i];
        h += '<div class="resume-file-row" style="border-bottom:1px solid #f2f3f5;padding:8px 0">' +
          '<div class="resume-file-name">' + esc(r.stored_name || r.original_name) + "</div>" +
          '<div class="resume-file-sub">' + esc(r.source || "") + " · " + esc(r.size) +
          " B · " + esc(r.archived_at || r.created_at || "") + "</div>" +
          '<div class="resume-ops" style="margin-top:6px">' +
          '<button class="btn btn-sm" data-cres-open="' + r.id + '">打开</button>' +
          '<button class="btn btn-sm" data-cres-reveal="' + r.id + '">定位</button>' +
          "</div></div>";
      }
      box.innerHTML = h;
    })["catch"](function () {
      box.innerHTML = '<div style="color:#909399;font-size:12px">简历文件加载失败</div>';
    });
  }

  // ---------------- 事件 ----------------
  function bind() {
    var navSeg = $("resumeSeg");
    if (navSeg) {
      navSeg.addEventListener("click", function (e) {
        var b = e.target.closest ? e.target.closest("[data-status]") : null;
        if (!b) return;
        var btns = navSeg.querySelectorAll("[data-status]");
        for (var i = 0; i < btns.length; i++) btns[i].classList.remove("active");
        b.classList.add("active");
        state.status = b.getAttribute("data-status");
        load();
      });
    }

    var table = $("resumeTable");
    if (table) {
      table.addEventListener("click", function (e) {
        var b = e.target.closest ? e.target.closest("[data-act]") : null;
        if (b) { act(b.getAttribute("data-act"), parseInt(b.getAttribute("data-id"), 10)); }
      });
      table.addEventListener("change", function (e) {
        if (e.target.classList.contains("resume-check")) updateBatchBar();
      });
    }

    if ($("resumeAll")) {
      $("resumeAll").addEventListener("change", function () {
        var boxes = document.querySelectorAll(".resume-check:not(:disabled)");
        for (var i = 0; i < boxes.length; i++) boxes[i].checked = this.checked;
        updateBatchBar();
      });
    }

    if ($("btnResumeRefresh")) $("btnResumeRefresh").addEventListener("click", load);
    if ($("btnResumeSearch")) $("btnResumeSearch").addEventListener("click", load);
    if ($("resumeSearch")) {
      $("resumeSearch").addEventListener("keydown", function (e) {
        if (e.key === "Enter") load();
      });
    }

    if ($("btnResumePick")) {
      $("btnResumePick").addEventListener("click", function () { $("resumeUpload").click(); });
      $("resumeUpload").addEventListener("change", function () {
        uploadFiles(this.files);
        this.value = "";
      });
    }

    var drop = $("resumeDrop");
    if (drop) {
      ["dragenter", "dragover"].forEach(function (ev) {
        drop.addEventListener(ev, function (e) {
          e.preventDefault(); e.stopPropagation(); drop.classList.add("over");
        });
      });
      ["dragleave", "drop"].forEach(function (ev) {
        drop.addEventListener(ev, function (e) {
          e.preventDefault(); e.stopPropagation(); drop.classList.remove("over");
        });
      });
      drop.addEventListener("drop", function (e) {
        if (e.dataTransfer && e.dataTransfer.files) uploadFiles(e.dataTransfer.files);
      });
    }

    if ($("btnResumeScan")) $("btnResumeScan").addEventListener("click", openScan);
    if ($("btnResumeScanPreview")) $("btnResumeScanPreview").addEventListener("click", scanPreview);
    if ($("btnResumeScanArchive")) $("btnResumeScanArchive").addEventListener("click", scanArchive);
    if ($("resumeScanAll")) {
      $("resumeScanAll").addEventListener("change", function () {
        var boxes = document.querySelectorAll(".resume-scan-check:not(:disabled)");
        for (var i = 0; i < boxes.length; i++) boxes[i].checked = this.checked;
      });
    }

    if ($("btnResumeBatchArchive")) $("btnResumeBatchArchive").addEventListener("click", batchArchive);
    if ($("btnResumeBatchIgnore")) $("btnResumeBatchIgnore").addEventListener("click", batchIgnore);

    if ($("btnSaveResumeSettings")) $("btnSaveResumeSettings").addEventListener("click", saveSettings);
    if ($("btnAddResumeRule")) $("btnAddResumeRule").addEventListener("click", function () { openRuleModal(null); });
    if ($("btnRRValidate")) $("btnRRValidate").addEventListener("click", validateFolder);
    if ($("btnRRPreview")) $("btnRRPreview").addEventListener("click", previewRule);
    if ($("btnRRSave")) $("btnRRSave").addEventListener("click", saveRule);

    var ruleTable = $("resumeRuleTable");
    if (ruleTable) {
      ruleTable.addEventListener("click", function (e) {
        var b = e.target.closest ? e.target.closest("[data-rule-edit],[data-rule-del]") : null;
        if (!b) return;
        if (b.getAttribute("data-rule-del")) {
          deleteRule(parseInt(b.getAttribute("data-rule-del"), 10));
          return;
        }
        var id = parseInt(b.getAttribute("data-rule-edit"), 10);
        var r = null;
        for (var i = 0; i < state.rules.length; i++) if (state.rules[i].id === id) r = state.rules[i];
        if (r) openRuleModal(r);
      });
    }

    var drawer = $("drawerBody");
    if (drawer) {
      drawer.addEventListener("click", function (e) {
        var b = e.target.closest ? e.target.closest("[data-cres-open],[data-cres-reveal]") : null;
        if (!b) return;
        var id = b.getAttribute("data-cres-open") || b.getAttribute("data-cres-reveal");
        var actName = b.getAttribute("data-cres-open") ? "open" : "reveal";
        apiJson("/api/resume/items/" + id + "/" + actName, "POST", {})
          ["catch"](function (err) { toast(err.message, "error"); });
      });
    }

    // 点击遮罩关闭
    document.addEventListener("click", function (e) {
      if (e.target && e.target.classList && e.target.classList.contains("modal-mask")) {
        e.target.classList.remove("show");
        e.target.style.display = "none";
      }
    });
  }

  function init() {
    bind();
    api("/api/jobs?archived=all").then(function (jobs) {
      state.jobs = jobs || [];
    })["catch"](function () {});
    refreshBadge();
    setInterval(refreshBadge, 60000);
    // 直接收藏/打开 #resume 时，app.js 的 hash 路由可能早于本文件初始化
    var h = String(window.location.hash || "").replace("#", "");
    if (h === "resume") load();
  }

  window.ResumeUI = {
    load: load,
    refreshBadge: refreshBadge,
    loadSettings: loadSettings,
    renderCandidateResumes: renderCandidateResumes,
    openConfirm: openConfirm
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
