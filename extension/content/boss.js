/* AI招聘助手 V6.0 - BOSS 推荐牛人 / 聊天 / 简历 content script
   只做：只读采集、定位高亮、受控打开简历、话术预填。
   不做：自动点“打招呼”、自动发送消息、验证码绕过、代理/多账号。 */
(function () {
  "use strict";
  if (window.__aiBossV6) return;
  window.__aiBossV6 = true;

  var SELECTED = "";
  var HIGHLIGHT_EL = null;
  var HIGHLIGHT_TIMER = null;
  var IS_TOP = false;
  try { IS_TOP = window === window.top; } catch (e) { IS_TOP = false; }

  function text(el) {
    if (!el) return "";
    return String(el.innerText || el.textContent || "").replace(/\u00a0/g, " ").trim();
  }

  function pick(root, sels) {
    for (var i = 0; i < sels.length; i++) {
      try {
        var el = root.querySelector(sels[i]);
        if (el) {
          var s = text(el).replace(/\s+/g, " ").trim();
          if (s) return s;
        }
      } catch (e) {}
    }
    return "";
  }

  function firstMatch(t, re) {
    var m = String(t || "").match(re);
    return m ? m : null;
  }

  function toInt(v) {
    var m = String(v || "").match(/\d+/);
    return m ? parseInt(m[0], 10) : null;
  }

  function matchEdu(t) {
    var m = String(t || "").match(/(博士|硕士|本科|大专|专科|中专|高中|初中)/);
    if (!m) return "";
    return m[1] === "专科" ? "大专" : m[1];
  }

  function matchActive(t) {
    var s = String(t || "");
    var list = ["在线", "刚刚活跃", "今日活跃", "本周活跃", "本月活跃", "3天内活跃", "2周内活跃",
      "半年前活跃", "今日", "本周", "刚刚", "小时前", "天前"];
    for (var i = 0; i < list.length; i++) {
      if (s.indexOf(list[i]) >= 0) return list[i];
    }
    return "";
  }

  function matchCity(t) {
    var list = ["北京", "上海", "广州", "深圳", "苏州", "杭州", "南京", "成都", "武汉", "西安",
      "重庆", "天津", "无锡", "常州", "宁波", "东莞", "佛山", "合肥", "郑州", "长沙", "青岛", "济南"];
    for (var i = 0; i < list.length; i++) {
      if (String(t || "").indexOf(list[i]) >= 0) return list[i];
    }
    return "";
  }

  function detectPage() {
    var path = "";
    try { path = String(location.pathname || ""); } catch (e) {}
    if (path.indexOf("/web/frame/recommend") >= 0) return "recommend";
    if (path.indexOf("/web/chat/recommend") >= 0) return "recommend";
    try {
      if (document.querySelector(".resume-detail, .resume-box, .dialog-resume, [class*='resume-detail']")) return "resume";
      if (document.querySelector(".chat-container") && document.querySelector(".geek-item")) return "chat";
    } catch (e) {}
    if (path.indexOf("/static/mock/") >= 0) return "mock";
    if (path.indexOf("/web/chat") >= 0) return "chat";
    return "other";
  }

  function pageUrl() {
    try { return String(window.top.location.href || location.href); } catch (e) { return String(location.href); }
  }

  function riskText() {
    var t = text(document.body);
    if (/安全验证|请完成验证|人机验证|验证码|账号异常|操作过于频繁|访问受限|今日查看.*上限|查看简历.*上限/.test(t)) {
      return "检测到 BOSS 安全验证/异常提示，请立即停止并手动处理";
    }
    if (document.querySelector(".login-form, .signin-form, [class*='login-dialog']") ||
      /请登录|登录后查看/.test(t)) {
      return "检测到未登录/登录失效，请先登录 BOSS";
    }
    return "";
  }

  function cardId(el) {
    if (!el) return "";
    var attrs = ["data-geekid", "data-suid", "data-eid", "data-geek-id", "data-boss-id",
      "data-encrypt-geek-id", "data-uid", "data-lid", "data-id"];
    for (var i = 0; i < attrs.length; i++) {
      var v = el.getAttribute && el.getAttribute(attrs[i]);
      if (v) return String(v).replace(/^_/, "");
    }
    var nested = null;
    try {
      nested = el.querySelector && el.querySelector(
        "[data-geekid], [data-suid], [data-eid], [data-geek-id], [data-boss-id], [data-uid]");
    } catch (e) {}
    if (nested) return cardId(nested);
    var a = el.querySelector && el.querySelector("a[href]");
    if (a) {
      var m = String(a.href || "").match(/(?:geekId|geek_id|encryptGeekId|securityId|uid)=([^&]+)/);
      if (m) return decodeURIComponent(m[1]);
    }
    return "";
  }

  function candidateName(el, t) {
    var sels = [".name-label", ".geek-name", ".c-name", ".candidate-name",
      ".name-box .name", ".geek-info-basic .name", ".name",
      "[class*='candidate-name']", "[class*='geek-name']", "[class*='c-name']"];
    for (var i = 0; i < sels.length; i++) {
      var nodes = [];
      try { nodes = el.querySelectorAll(sels[i]); } catch (e) { continue; }
      for (var j = 0; j < nodes.length; j++) {
        var cls = String(nodes[j].className || "");
        if (/company|job|school|tag|title/i.test(cls)) continue;
        if (/label/i.test(cls) && !/name-label/i.test(cls)) continue;
        var s = text(nodes[j]).replace(/\s+/g, "").trim();
        if (s && s.length >= 2 && s.length <= 12 && !/\d|岁|年|本科|大专|硕士|K|元|在线|活跃/.test(s)) {
          return s;
        }
      }
    }
    var lines = String(t || "").split("\n");
    for (var k = 0; k < lines.length; k++) {
      var ln = lines[k].replace(/\s+/g, "").trim();
      if (ln && ln.length >= 2 && ln.length <= 8 && !/\d|岁|年|本科|大专|硕士|K|元|在线|活跃|刚刚|本周/.test(ln)) {
        return ln;
      }
    }
    return "";
  }

  function parseCard(el, index) {
    var t = text(el);
    var age = toInt(pick(el, [".c-age", ".age", "[class*='age']"]));
    if (age === null) {
      var am = firstMatch(t, /(\d{2})\s*岁/);
      if (am) age = parseInt(am[1], 10);
    }
    var yearsText = pick(el, [".c-years", ".years", ".exp", "[class*='years']", "[class*='exp']"]);
    var years = toInt(yearsText);
    if (years === null) {
      var ym = firstMatch(t, /(\d{1,2})\s*年(?:以上)?(?:工作|相关)?经验/) ||
        firstMatch(t, /(\d{1,2})\s*[-~—]\s*\d{1,2}\s*年/);
      if (!ym) {
        var ym2 = t.match(/(?:^|[^\d])(\d{1,2})\s*年/);
        if (ym2) ym = [ym2[0], ym2[1]];
      }
      if (ym) years = parseInt(ym[1], 10);
    }
    var salary = pick(el, [".salary-wrap", ".c-salary", ".salary", "[class*='salary']"]);
    if (!salary) {
      var sm = firstMatch(t, /\d+(?:\.\d+)?\s*[-~—]\s*\d+(?:\.\d+)?\s*[Kk]/) ||
        firstMatch(t, /\d+\s*[Kk]/);
      salary = sm ? sm[0].replace(/\s+/g, "") : "";
    }
    var city = pick(el, [".c-city", ".city", ".city-or-area-name", "[class*='city']"]) || matchCity(t);
    var active = pick(el, [".active-text", ".active-status", ".text-orange", ".c-active", ".active",
      "[class*='active']"]) || matchActive(t);
    var edu = pick(el, [".c-edu", ".edu", ".edu-exp", ".education", "[class*='edu']"]) || matchEdu(t);
    var eduNorm = matchEdu(edu);
    if (eduNorm) edu = eduNorm;
    var school = pick(el, [".school-name", ".c-school", ".school", "[class*='school']"]);
    if (!school) {
      var eduText = pick(el, [".edu-exps", ".edu-exp"]);
      if (eduText) {
        var schoolGuess = eduText.split(/[·|｜]/)[0].replace(/\s+/g, "").trim();
        if (schoolGuess && schoolGuess.length <= 30 && !matchEdu(schoolGuess)) school = schoolGuess;
      }
    }
    var tags = [];
    try {
      var tagEls = el.querySelectorAll(".tags-wrap span, .geek-tags .tag, .c-tag, .tag, [class*='tag-item']");
      for (var i = 0; i < tagEls.length; i++) {
        var s = text(tagEls[i]).replace(/\s+/g, " ").trim();
        if (s && s.length >= 2 && s.length <= 24 && tags.indexOf(s) < 0 &&
          !/岁|本科|大专|硕士|K|元|在线|活跃|刚刚|本周/.test(s)) {
          tags.push(s);
        }
      }
    } catch (e) {}
    if (!tags.length) {
      var lines = t.split("\n");
      for (var j = 1; j < lines.length && tags.length < 6; j++) {
        var ln = lines[j].replace(/^\s+|\s+$/g, "");
        if (ln && ln.length >= 2 && ln.length <= 24 &&
          !/岁|学历|经验|K|元|月|在线|活跃|刚刚|本周/.test(ln) &&
          !/^(男|女)$/.test(ln)) {
          tags.push(ln);
        }
      }
    }
    var resumePass = null;
    if (/未通过|不合适/.test(t)) resumePass = 0;
    else if (/简历通过|已通过|通过初筛/.test(t)) resumePass = 1;
    var name = candidateName(el, t);
    return {
      boss_id: cardId(el),
      name: name,
      age: age,
      gender: pick(el, [".c-gender", ".gender", "[class*='gender']"]),
      education: edu,
      school: school,
      years_exp: years,
      city: city,
      salary: salary,
      active_status: active,
      tags: tags.slice(0, 8).join(","),
      resume_pass: resumePass,
      source_page: "recommend",
      frame_url: String(location.href),
      page_url: pageUrl(),
      list_index: index,
      raw_text: t.slice(0, 3000)
    };
  }

  function parseChatItem(el, index) {
    var t = text(el);
    var bossId = el.getAttribute("data-id") || el.getAttribute("data-geek-id") || el.getAttribute("id") || "";
    bossId = String(bossId).replace(/^_/, "");
    var name = pick(el, [".geek-name", ".candidate-name", ".name"]);
    var job = pick(el, [".source-job", ".job-name"]);
    var last = pick(el, [".push-text", ".last-message"]);
    var tm = pick(el, [".time", ".last-time"]);
    var unread = toInt(pick(el, [".badge-count", ".unread"])) || 0;
    var stEl = el.querySelector(".gray .status, .status-read, .status-delivery, .status");
    var stText = stEl ? text(stEl) : "";
    var sender = "";
    if (stEl) sender = "me";
    else if (unread > 0) sender = "them";
    else if (/^我[:：]/.test(last)) sender = "me";
    else if (last) sender = "them";
    return {
      boss_id: bossId, name: name, age: null, gender: "", education: "", school: "",
      years_exp: null, city: "", salary: "", active_status: "", tags: job,
      last_message: last, last_time: tm, last_sender: sender, last_status: stText, unread: unread,
      source_page: "chat", resume_pass: null, frame_url: String(location.href),
      page_url: pageUrl(), list_index: index, raw_text: t.slice(0, 2000)
    };
  }

  function looksLikeCandidate(t) {
    t = String(t || "");
    if (t.length < 12 || t.length > 1600) return false;
    return /岁|本科|大专|硕士|博士|年经验|年相关|K|元|在线|活跃|刚刚|本周/.test(t);
  }

  function nodeDepth(el) {
    var d = 0;
    while (el && el !== document.body && el.parentNode) { d++; el = el.parentNode; }
    return d;
  }

  function candidateNodes() {
    var sels = [
      "#recommend-list .candidate-card-wrap",
      ".recommend-list-wrap .candidate-card-wrap",
      "ul.recommend-card-list > li.geek-info-card",
      ".recommend-card-list > li",
      "[data-geekid]", "[data-suid]",
      "[data-geek-id]", "[data-boss-id]", "[data-encrypt-geek-id]",
      ".candidate-card", ".geek-card", ".recommend-card", ".card-item",
      ".geek-info-card", ".candidate-list-item", ".candidate-item", ".geek-item",
      "[class*='candidate-card']", "[class*='geek-card']", "[class*='recommend-card']",
      "[class*='candidate-item']", "[class*='geek-item']", "[class*='card-item']",
      "[class*='resume-item']"
    ];
    var raw = [], seen = [];
    for (var i = 0; i < sels.length; i++) {
      var list = [];
      try { list = document.querySelectorAll(sels[i]); } catch (e) { continue; }
      for (var j = 0; j < list.length; j++) {
        var n = list[j];
        if (seen.indexOf(n) >= 0) continue;
        seen.push(n);
        var t = text(n);
        if (!looksLikeCandidate(t)) continue;
        if (n.querySelector && n.querySelector("input,textarea,select")) continue;
        raw.push(n);
      }
    }
    raw.sort(function (a, b) {
      var d = text(a).length - text(b).length;
      if (d !== 0) return d;
      return nodeDepth(b) - nodeDepth(a);
    });
    var out = [];
    for (var k = 0; k < raw.length; k++) {
      var parent = false;
      for (var m = 0; m < out.length; m++) {
        if (raw[k].contains && raw[k].contains(out[m])) { parent = true; break; }
      }
      if (!parent) out.push(raw[k]);
    }
    return out;
  }

  function collectCards() {
    var page = detectPage();
    var out = [];
    if (page === "chat") {
      var chatNodes = [];
      try { chatNodes = document.querySelectorAll(".geek-item"); } catch (e) {}
      for (var ci = 0; ci < chatNodes.length && out.length < 80; ci++) {
        if (text(chatNodes[ci]).length < 4) continue;
        out.push(parseChatItem(chatNodes[ci], ci));
      }
      if (out.length) return out;
    }
    var nodes = candidateNodes();
    for (var i = 0; i < nodes.length && out.length < 80; i++) {
      out.push(parseCard(nodes[i], i));
    }
    var uniq = {}, clean = [];
    for (var k = 0; k < out.length; k++) {
      var c = out[k];
      if (!c.name && !c.boss_id) continue;
      var key = c.boss_id ? ("id:" + c.boss_id) : ("nm:" + c.name + "|" + (c.age || "") + "|" + (c.salary || ""));
      if (!uniq[key]) { uniq[key] = c; clean.push(c); continue; }
      var old = uniq[key];
      Object.keys(c).forEach(function (f) {
        if ((old[f] === null || old[f] === undefined || old[f] === "") &&
          c[f] !== null && c[f] !== undefined && c[f] !== "") old[f] = c[f];
      });
    }
    return clean;
  }

  function findCandidateNode(bossId, name) {
    var nodes = candidateNodes();
    var page = detectPage();
    if (page === "chat") {
      try { nodes = Array.prototype.slice.call(document.querySelectorAll(".geek-item")); } catch (e) {}
    }
    var byName = null;
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      var cid = cardId(el);
      var card = page === "chat" ? parseChatItem(el, i) : parseCard(el, i);
      if (bossId && cid && String(cid) === String(bossId)) return el;
      if (name && card.name) {
        var a = String(card.name).replace(/\s+/g, "");
        var b = String(name).replace(/\s+/g, "");
        if (a === b) return el;
        if (!byName && (a.indexOf(b) >= 0 || b.indexOf(a) >= 0)) byName = el;
      }
    }
    return byName;
  }

  function iframeResumeText() {
    var best = "";
    var iframes = [];
    try { iframes = document.querySelectorAll("iframe"); } catch (e) {}
    for (var i = 0; i < iframes.length; i++) {
      var src = iframes[i].getAttribute("src") || "";
      try {
        var d = iframes[i].contentDocument;
        if (!d || !d.body) continue;
        var s = String(d.body.innerText || d.body.textContent || "").replace(/\u00a0/g, " ").trim();
        if (!s) continue;
        if (src.indexOf("c-resume") >= 0) return s.slice(0, 20000);
        if (s.length > best.length) best = s;
      } catch (e) {}
    }
    return best;
  }

  function resumeName() {
    var n = pick(document, [".base-name", ".resume-header-wrap .name", ".geek-base-info-wrap .name",
      ".name-box .name", ".name-box", ".resume-detail-right-side .name", ".geek-name.selected", ".name-label"]);
    if (!n) {
      var iframes = [];
      try { iframes = document.querySelectorAll("iframe"); } catch (e) {}
      for (var i = 0; i < iframes.length; i++) {
        try {
          var d = iframes[i].contentDocument;
          if (!d) continue;
          n = pick(d, [".base-name", ".name", "h1"]);
          if (n) break;
        } catch (e) {}
      }
    }
    return String(n || "").replace(/\s+/g, "").slice(0, 20);
  }

  function looksLikeResume(s) {
    s = String(s || "");
    if (s.length < 80) return false;
    return /(学历|本科|大专|硕士|博士|工作经历|项目经历|教育经历|求职意向|期望薪资|工作经验|技能|手机|电话|邮箱|岁)/.test(s);
  }

  function extractResumeText() {
    var ifr = iframeResumeText();
    if (looksLikeResume(ifr)) return ifr.slice(0, 20000);
    var sels = [".resume-detail", ".resume-box", ".resume-content", ".dialog-resume",
      ".lib-resume-recommend", ".resume-detail-wrap", ".resume-container", ".resume-page",
      ".resume-simple-box", ".geek-base-info-wrap", ".resume-detail-competive",
      "[class*='resume-detail']", "[class*='resume-box']", "[class*='resume-content']",
      "[class*='detail-dialog']", "[class*='resume']"];
    var best = "";
    for (var i = 0; i < sels.length; i++) {
      var list = [];
      try { list = document.querySelectorAll(sels[i]); } catch (e) { continue; }
      for (var j = 0; j < list.length; j++) {
        var s = text(list[j]);
        if (s.length > best.length) best = s;
      }
    }
    if (looksLikeResume(best)) return best.slice(0, 20000);
    if (detectPage() === "mock") {
      var body = text(document.body);
      if (looksLikeResume(body)) return body.slice(0, 20000);
    }
    return "";
  }

  function extractContacts(t) {
    var out = {};
    var m = String(t || "").match(/1[3-9]\d{9}/);
    if (m) out.phone = m[0];
    m = String(t || "").match(/[\w.+-]+@[\w-]+\.[\w.]+/);
    if (m) out.email = m[0];
    m = String(t || "").match(/(?:微信|wechat)[:：\s]*([A-Za-z0-9_-]{5,20})/i);
    if (m) out.wechat = m[1];
    return out;
  }

  function selectedCandidate() {
    var nodes = candidateNodes();
    if (SELECTED) {
      for (var i = 0; i < nodes.length; i++) {
        if (String(cardId(nodes[i])) === String(SELECTED)) {
          return { el: nodes[i], card: parseCard(nodes[i], i) };
        }
      }
    }
    var sel = null;
    try {
      sel = document.querySelector(".geek-item.selected, .geek-item.active, .candidate-card.selected, .candidate-card.active, .candidate-card.current");
    } catch (e) {}
    if (!sel) sel = nodes[0] || null;
    if (!sel) return null;
    return { el: sel, card: parseCard(sel, 0) };
  }

  function resumePayload() {
    var risk = riskText();
    if (risk) return { ok: false, error: risk };
    var sel = selectedCandidate();
    var name = resumeName() || (sel && sel.card ? sel.card.name : "");
    var bossId = (sel && sel.card ? sel.card.boss_id : "") || SELECTED || "";
    var resume = extractResumeText();
    if (!resume || resume.length < 30) {
      return { ok: false, error: "未读到简历文本：请先点开在线简历" };
    }
    var body = {
      boss_id: String(bossId || ""), name: name, resume_text: resume,
      frame_url: String(location.href), page_url: pageUrl()
    };
    var contacts = extractContacts(resume);
    for (var k in contacts) { if (contacts.hasOwnProperty(k)) body[k] = contacts[k]; }
    var stText = pick(document, [".resume-detail-right-side .status", ".status-text", ".status"]);
    if (/未通过|不合适/.test(resume) || /不合适|未通过/.test(stText)) body.resume_pass = 0;
    else if (/简历通过|已通过|通过初筛/.test(resume) || /通过|合适/.test(stText)) body.resume_pass = 1;
    return { ok: true, body: body, name: name, boss_id: String(bossId || "") };
  }

  function clickForResume(el) {
    if (!el) return false;
    var cardLink = null;
    try {
      cardLink = el.querySelector("a[data-geekid], a[data-suid], a[data-contact], a[data-eid]");
    } catch (e) {}
    if (cardLink) {
      cardLink.click();
      return true;
    }
    var link = null;
    try {
      link = el.querySelector("a[href*='resume'], a[href*='geek'], .btn-resume, [class*='resume-btn'], [class*='resume-link']");
    } catch (e) {}
    if (link && !/greet|chat/i.test(String(link.className || "") + String(link.href || ""))) {
      link.click();
      return true;
    }
    el.click();
    return true;
  }

  function waitFor(fn, timeout, interval) {
    return new Promise(function (resolve) {
      var started = Date.now();
      var timer = setInterval(function () {
        var v = null;
        try { v = fn(); } catch (e) {}
        if (v) { clearInterval(timer); resolve(v); return; }
        if (Date.now() - started > timeout) { clearInterval(timer); resolve(null); }
      }, interval || 500);
    });
  }

  function openResume(payload) {
    return new Promise(function (resolve) {
      var risk = riskText();
      if (risk) { resolve({ ok: false, error: risk }); return; }
      var name = payload && payload.name;
      var bossId = payload && payload.boss_id;
      var el = findCandidateNode(bossId, name);
      if (!el) {
        resolve({ ok: false, error: "当前页未找到该候选人，请确认 BOSS 列表已加载" });
        return;
      }
      try { el.scrollIntoView({ block: "center" }); } catch (e) {}
      highlight(el, "正在打开简历…");
      clickForResume(el);
      waitFor(function () {
        var s = extractResumeText();
        return s && s.length >= 80 ? s : null;
      }, 10000, 600).then(function (resume) {
        if (!resume) {
          resolve({ ok: false, error: "未检测到在线简历，请手动点开后再用插件「采集当前简历」" });
          return;
        }
        var body = {
          boss_id: String(bossId || cardId(el) || ""), name: name || resumeName(),
          resume_text: resume, frame_url: String(location.href), page_url: pageUrl()
        };
        var contacts = extractContacts(resume);
        for (var k in contacts) { if (contacts.hasOwnProperty(k)) body[k] = contacts[k]; }
        var stText = pick(document, [".resume-detail-right-side .status", ".status-text", ".status"]);
        if (/未通过|不合适/.test(resume) || /不合适|未通过/.test(stText)) body.resume_pass = 0;
        else if (/简历通过|已通过|通过初筛/.test(resume) || /通过|合适/.test(stText)) body.resume_pass = 1;
        resolve({ ok: true, body: body });
      });
    });
  }

  function searchChat(name) {
    var sels = [".chat-search input", ".search-input input", "input[placeholder*='搜索']",
      "input[placeholder*='姓名']", "[class*='search'] input"];
    for (var i = 0; i < sels.length; i++) {
      var input = null;
      try { input = document.querySelector(sels[i]); } catch (e) {}
      if (!input) continue;
      setNativeValue(input, name);
      try { input.focus(); } catch (e) {}
      dispatchInput(input);
      return waitFor(function () {
        return findCandidateNode("", name);
      }, 1800, 300);
    }
    return Promise.resolve(null);
  }

  function locate(payload) {
    return new Promise(function (resolve) {
      var risk = riskText();
      if (risk) { resolve({ ok: false, error: risk }); return; }
      var name = payload && payload.name;
      var bossId = payload && payload.boss_id;
      var el = findCandidateNode(bossId, name);
      if (el) {
        finishLocate(el, name);
        resolve({ ok: true, page: detectPage(), name: name });
        return;
      }
      if (detectPage() === "chat" && name) {
        searchChat(name).then(function (found) {
          if (found) {
            finishLocate(found, name);
            resolve({ ok: true, page: "chat", name: name, searched: true });
          } else {
            resolve({ ok: false, error: "聊天列表未找到：" + name + "，请确认会话存在", page: "chat" });
          }
        });
        return;
      }
      resolve({ ok: false, error: "当前列表未找到：" + (name || bossId || "候选人") + "，可能已滚出列表", page: detectPage() });
    });
  }

  function finishLocate(el, name) {
    try { el.scrollIntoView({ block: "center" }); } catch (e) {}
    highlight(el, "AI 已定位：" + (name || "候选人"));
    if (detectPage() === "chat") {
      try { el.click(); } catch (e) {}
    }
  }

  function highlight(el, label) {
    clearHighlight();
    if (!el) return;
    var oldOutline = el.style.outline;
    var oldShadow = el.style.boxShadow;
    el.style.outline = "3px solid #f59e0b";
    el.style.boxShadow = "0 0 0 4px rgba(245,158,11,.18)";
    HIGHLIGHT_EL = el;
    var box = document.createElement("div");
    box.id = "ai-boss-highlight-label";
    box.textContent = label || "AI 已定位";
    box.style.cssText = "position:fixed;z-index:2147483647;background:#f59e0b;color:#fff;" +
      "font:12px/1.4 'Microsoft YaHei',sans-serif;padding:5px 9px;border-radius:5px;" +
      "box-shadow:0 3px 10px rgba(0,0,0,.25);pointer-events:none;max-width:260px;";
    try {
      var r = el.getBoundingClientRect();
      box.style.left = Math.max(8, Math.min(window.innerWidth - 200, r.left + 8)) + "px";
      box.style.top = Math.max(8, r.top - 30) + "px";
    } catch (e) {}
    document.body.appendChild(box);
    HIGHLIGHT_TIMER = setTimeout(function () {
      try { el.style.outline = oldOutline; el.style.boxShadow = oldShadow; } catch (e) {}
      if (box && box.parentNode) box.parentNode.removeChild(box);
      HIGHLIGHT_EL = null;
      HIGHLIGHT_TIMER = null;
    }, 6000);
  }

  function clearHighlight() {
    if (HIGHLIGHT_TIMER) { clearTimeout(HIGHLIGHT_TIMER); HIGHLIGHT_TIMER = null; }
    if (HIGHLIGHT_EL) {
      try { HIGHLIGHT_EL.style.outline = ""; HIGHLIGHT_EL.style.boxShadow = ""; } catch (e) {}
      HIGHLIGHT_EL = null;
    }
    var old = document.getElementById("ai-boss-highlight-label");
    if (old && old.parentNode) old.parentNode.removeChild(old);
  }

  function setNativeValue(el, value) {
    if (!el) return;
    var proto = el.tagName === "TEXTAREA" ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    var desc = Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && desc.set) desc.set.call(el, value);
    else el.value = value;
  }

  function dispatchInput(el) {
    try { el.dispatchEvent(new Event("input", { bubbles: true })); } catch (e) {}
    try { el.dispatchEvent(new Event("change", { bubbles: true })); } catch (e) {}
  }

  function prefill(payload) {
    var risk = riskText();
    if (risk) return Promise.resolve({ ok: false, error: risk });
    var greeting = String((payload && payload.greeting) || "").trim();
    if (!greeting) return Promise.resolve({ ok: false, error: "话术为空" });
    var page = detectPage();
    var hasChat = page === "chat" ||
      !!document.querySelector(".chat-container, .conversation, .chat-input, [class*='chat-input'], [class*='input-area']");
    if (!hasChat) {
      return Promise.resolve({ ok: false, error: "请先打开该候选人的聊天窗口，再预填话术" });
    }
    var sels = [".chat-input textarea", ".chat-input [contenteditable='true']",
      ".input-area textarea", ".input-area [contenteditable='true']",
      "[class*='chat-input'] textarea", "[class*='chat-input'] [contenteditable='true']",
      "textarea[placeholder*='消息']", "[contenteditable='true'][data-placeholder]"];
    for (var i = 0; i < sels.length; i++) {
      var el = null;
      try { el = document.querySelector(sels[i]); } catch (e) {}
      if (!el) continue;
      if (el.getAttribute && el.getAttribute("contenteditable") === "true") {
        el.focus();
        el.innerText = greeting;
        dispatchInput(el);
      } else {
        setNativeValue(el, greeting);
        try { el.focus(); } catch (e) {}
        dispatchInput(el);
      }
      return Promise.resolve({ ok: true, page: page, mode: "filled" });
    }
    return Promise.resolve({ ok: false, error: "未找到聊天输入框，请先打开该候选人的聊天窗口" });
  }

  function snapshotFrame() {
    var html = "";
    try { html = document.documentElement.outerHTML || ""; } catch (e) {}
    if (html.length > 1900000) html = html.slice(0, 1900000);
    return { ok: true, url: String(location.href), page_type: detectPage(), html: html };
  }

  function ping() {
    return { ok: true, page: detectPage(), cards: collectCards().length,
             risk: riskText(), url: String(location.href) };
  }

  function send(msg) {
    return new Promise(function (resolve) {
      try {
        chrome.runtime.sendMessage(msg, function (res) {
          if (chrome.runtime.lastError) {
            resolve({ ok: false, error: chrome.runtime.lastError.message });
          } else {
            resolve(res || { ok: false, error: "无响应" });
          }
        });
      } catch (e) { resolve({ ok: false, error: String(e) }); }
    });
  }

  function ensureBadge() {
    if (!IS_TOP) return null;
    var b = document.getElementById("ai-boss-badge");
    if (b) return b;
    b = document.createElement("div");
    b.id = "ai-boss-badge";
    b.style.cssText = "position:fixed;right:18px;bottom:18px;z-index:2147483647;background:#fff;" +
      "border:1px solid #dcdfe6;border-radius:8px;box-shadow:0 4px 16px rgba(0,0,0,.15);" +
      "padding:10px 12px;font:12px/1.6 'Microsoft YaHei',sans-serif;color:#303133;max-width:340px;";
    b.innerHTML = "<div><b>AI招聘助手 V6.0</b> · <span style='color:#1a73e8'>BOSS 推荐牛人</span></div>" +
      "<div id='ai-boss-badge-text' style='margin-top:4px;color:#606266'>正在识别页面...</div>" +
      "<div style='margin-top:6px;display:flex;gap:6px;justify-content:flex-end'>" +
      "<button id='ai-boss-badge-btn' style='border:1px solid #1a73e8;background:#1a73e8;color:#fff;border-radius:5px;padding:4px 10px;cursor:pointer;font-size:12px'>扫描本页</button>" +
      "<button id='ai-boss-badge-close' style='border:1px solid #dcdfe6;background:#fff;color:#909399;border-radius:5px;padding:4px 8px;cursor:pointer;font-size:12px'>×</button>" +
      "</div>";
    document.body.appendChild(b);
    document.getElementById("ai-boss-badge-btn").addEventListener("click", function () {
      setBadge("正在扫描（含 iframe）...", false);
      chrome.storage.local.get(["bossTaskId"], function (r) {
        var tid = r && r.bossTaskId ? r.bossTaskId : "";
        if (!tid) {
          setBadge("请先在插件弹窗里选择 BOSS 任务", true);
          return;
        }
        send({ type: "BOSS_SCAN", taskId: tid }).then(function (res) {
          if (res && res.ok) setBadge("已采集 " + (res.count || 0) + " 人，回系统查看评分", false);
          else setBadge("扫描失败：" + ((res && res.error) || "未知"), true);
        });
      });
    });
    document.getElementById("ai-boss-badge-close").addEventListener("click", function () {
      b.style.display = "none";
    });
    return b;
  }

  function setBadge(msg, isErr) {
    if (!IS_TOP) return;
    ensureBadge();
    var el = document.getElementById("ai-boss-badge-text");
    if (el) {
      el.textContent = msg;
      el.style.color = isErr ? "#dc2626" : "#606266";
    }
  }

  chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
    if (!msg || !msg.type) return false;
    if (msg.type === "BOSS_COLLECT") {
      var risk = riskText();
      if (risk) {
        sendResponse({ ok: false, error: risk, page: detectPage(), url: String(location.href) });
        return false;
      }
      var cards = collectCards();
      sendResponse({ ok: true, page: detectPage(), url: String(location.href), cards: cards });
      return false;
    }
    if (msg.type === "BOSS_GRAB_RESUME" || msg.type === "BOSS_RESUME") {
      sendResponse(resumePayload());
      return false;
    }
    if (msg.type === "BOSS_OPEN_RESUME_FRAME") {
      openResume(msg.payload || {}).then(sendResponse);
      return true;
    }
    if (msg.type === "BOSS_LOCATE_FRAME") {
      locate(msg.payload || {}).then(sendResponse);
      return true;
    }
    if (msg.type === "BOSS_PREFILL_FRAME") {
      prefill(msg.payload || {}).then(sendResponse);
      return true;
    }
    if (msg.type === "BOSS_SNAPSHOT_FRAME") {
      sendResponse(snapshotFrame());
      return false;
    }
    if (msg.type === "BOSS_PING") {
      sendResponse(ping());
      return false;
    }
    return false;
  });

  document.addEventListener("click", function (e) {
    var el = e.target;
    while (el && el !== document.body) {
      if (el.getAttribute && (el.getAttribute("data-geek-id") || el.getAttribute("data-boss-id") ||
        el.getAttribute("data-encrypt-geek-id") || el.getAttribute("data-id"))) {
        var id = el.getAttribute("data-geek-id") || el.getAttribute("data-boss-id") ||
          el.getAttribute("data-encrypt-geek-id") || el.getAttribute("data-id");
        if (id) SELECTED = String(id).replace(/^_/, "");
        break;
      }
      el = el.parentNode;
    }
  }, true);

  function init() {
    if (!IS_TOP) return;
    ensureBadge();
    var page = detectPage();
    var n = collectCards().length;
    setBadge("页面：" + page + " · 识别 " + n + " 人（含 iframe）", false);
  }

  // 仅用于本地校准/自动化测试；不暴露任何发送能力
  try {
    window.__aiBossV6Api = {
      collectCards: collectCards,
      locate: locate,
      openResume: openResume,
      prefill: prefill,
      riskText: riskText,
      detectPage: detectPage
    };
  } catch (e) {}

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
