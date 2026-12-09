/* AI招聘助手 V7.4 - background service worker
   统一代理本地 API；跨 iframe 采集 / 定位 / 受控打开简历 / 预填话术。
   新增：监听浏览器下载完成，把简历路径回传本机平台归档。
   不发送消息：只做 read + 定位 + 打开简历 + 填话术。 */
"use strict";

const DEFAULT_API = "http://127.0.0.1:8000";
const API_PORTS = [8000, 8080, 8128, 5000, 8010];
const RESUME_EXTS = [".pdf", ".docx", ".doc", ".txt", ".md", ".rtf"];
const RESUME_MIN = 20 * 1024;

let apiCache = { base: "", at: 0 };
let tokenCache = { base: "", token: "", at: 0 };

function apiBase() {
  return apiCache.base || DEFAULT_API;
}

function probeApi(base, timeoutMs) {
  return new Promise(function (resolve) {
    let done = false;
    let ctrl = null;
    try { ctrl = new AbortController(); } catch (e) { ctrl = null; }
    const timer = setTimeout(function () {
      if (done) return;
      done = true;
      if (ctrl) { try { ctrl.abort(); } catch (e) {} }
      resolve("");
    }, timeoutMs || 900);
    fetch(base + "/api/health", { cache: "no-store", signal: ctrl ? ctrl.signal : undefined })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        if (done) return;
        done = true;
        clearTimeout(timer);
        resolve(j && j.success ? base : "");
      })
      .catch(function () {
        if (done) return;
        done = true;
        clearTimeout(timer);
        resolve("");
      });
  });
}

function discoverApi(force) {
  if (!force && apiCache.base && Date.now() - apiCache.at < 10 * 60 * 1000) {
    return Promise.resolve(apiCache.base);
  }
  let i = 0;
  function next() {
    if (i >= API_PORTS.length) {
      return Promise.resolve(DEFAULT_API);
    }
    const base = "http://127.0.0.1:" + API_PORTS[i++];
    return probeApi(base, 900).then(function (hit) {
      if (hit) {
        apiCache = { base: hit, at: Date.now() };
        return hit;
      }
      return next();
    });
  }
  return next();
}

function postApi(path, body) {
  return discoverApi().then(function (base) {
    return fetch(base + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    });
  }).then(function (r) {
    return r.json().then(function (j) {
      if (!r.ok || !j.success) throw new Error((j && j.error) || ("HTTP " + r.status));
      return j;
    });
  });
}

function getTab(tabId) {
  return new Promise(function (resolve) {
    chrome.tabs.get(tabId, function (tab) {
      if (chrome.runtime.lastError) resolve(null);
      else resolve(tab);
    });
  });
}

function queryTabs(q) {
  return new Promise(function (resolve) {
    chrome.tabs.query(q, function (tabs) { resolve(tabs || []); });
  });
}

function activeTab() {
  return queryTabs({ active: true, currentWindow: true }).then(function (tabs) {
    return tabs[0] || null;
  });
}

function isBossUrl(url) {
  url = String(url || "");
  return url.indexOf("https://www.zhipin.com/") === 0 ||
    /^https:\/\/[^/]+\.zhipin\.com\//.test(url) ||
    url.indexOf("http://127.0.0.1:8000/static/mock/") === 0 ||
    url.indexOf("http://localhost:8000/static/mock/") === 0;
}

function focusTab(tab) {
  return new Promise(function (resolve) {
    if (!tab) { resolve(); return; }
    chrome.tabs.update(tab.id, { active: true }, function () {
      if (tab.windowId) chrome.windows.update(tab.windowId, { focused: true }, function () { resolve(); });
      else resolve();
    });
  });
}

function waitComplete(tabId, timeout) {
  timeout = timeout || 15000;
  var started = Date.now();
  return new Promise(function (resolve) {
    function poll() {
      getTab(tabId).then(function (tab) {
        if (!tab) { resolve(null); return; }
        if (tab.status === "complete") { resolve(tab); return; }
        if (Date.now() - started > timeout) { resolve(tab); return; }
        setTimeout(poll, 400);
      });
    }
    poll();
  });
}

function findBossTab() {
  return queryTabs({
    url: ["https://www.zhipin.com/*", "https://*.zhipin.com/*"]
  }).then(function (tabs) {
    if (!tabs.length) return null;
    for (var i = 0; i < tabs.length; i++) {
      if (tabs[i].active) return tabs[i];
    }
    return tabs[0];
  });
}

function ensureBossTab(sourcePage) {
  return findBossTab().then(function (tab) {
    var url = sourcePage === "chat"
      ? "https://www.zhipin.com/web/chat/index"
      : "https://www.zhipin.com/web/chat/recommend";
    if (!tab) {
      return new Promise(function (resolve, reject) {
        chrome.tabs.create({ url: url, active: true }, function (t) {
          if (chrome.runtime.lastError || !t) { reject(new Error("无法打开 BOSS 页面")); return; }
          waitComplete(t.id, 20000).then(function () {
            setTimeout(function () { resolve(t); }, 1200);
          });
        });
      });
    }
    var u = String(tab.url || "");
    var onRecommend = u.indexOf("/web/chat/recommend") >= 0 || u.indexOf("/web/frame/recommend") >= 0;
    var onChat = u.indexOf("/web/chat") >= 0 && !onRecommend;
    var need = (sourcePage === "chat" && !onChat) || (sourcePage !== "chat" && !onRecommend);
    if (!need) return focusTab(tab).then(function () { return tab; });
    return new Promise(function (resolve, reject) {
      chrome.tabs.update(tab.id, { url: url, active: true }, function (t) {
        if (chrome.runtime.lastError || !t) { reject(new Error("无法切换 BOSS 页面")); return; }
        waitComplete(t.id, 20000).then(function () {
          focusTab(t).then(function () {
            setTimeout(function () { resolve(t); }, 1200);
          });
        });
      });
    });
  });
}

function getFrames(tabId) {
  return new Promise(function (resolve) {
    if (!chrome.webNavigation || !chrome.webNavigation.getAllFrames) {
      resolve([{ frameId: 0, url: "" }]);
      return;
    }
    chrome.webNavigation.getAllFrames({ tabId: tabId }, function (frames) {
      if (chrome.runtime.lastError || !frames) {
        resolve([{ frameId: 0, url: "" }]);
        return;
      }
      frames = frames.filter(function (f) {
        var u = String(f.url || "");
        return u && u.indexOf("http") === 0;
      });
      frames.sort(function (a, b) { return (a.frameId || 0) - (b.frameId || 0); });
      if (!frames.length) frames = [{ frameId: 0, url: "" }];
      resolve(frames);
    });
  });
}

function sendFrame(tabId, frameId, msg) {
  return new Promise(function (resolve) {
    chrome.tabs.sendMessage(tabId, msg, { frameId: frameId }, function (res) {
      if (chrome.runtime.lastError) {
        resolve({ ok: false, error: chrome.runtime.lastError.message });
      } else {
        resolve(res || { ok: false, error: "无响应" });
      }
    });
  });
}

function collectFrames(tabId, type, payload) {
  return getFrames(tabId).then(function (frames) {
    var out = [];
    var chain = Promise.resolve();
    frames.forEach(function (f) {
      chain = chain.then(function () {
        return sendFrame(tabId, f.frameId, { type: type, payload: payload }).then(function (r) {
          if (r && r.ok) {
            r.frameId = f.frameId;
            r.frame_url = f.url;
            out.push(r);
          }
        });
      });
    });
    return chain.then(function () { return out; });
  });
}

function mergeCards(results) {
  var map = {}, out = [];
  function score(c) {
    var n = 0;
    ["name", "age", "education", "years_exp", "city", "salary", "active_status", "tags"].forEach(function (k) {
      if (c[k] !== null && c[k] !== undefined && c[k] !== "") n++;
    });
    return n;
  }
  results.forEach(function (r) {
    (r.cards || []).forEach(function (c) {
      if (!c || !c.name) return;
      var key = c.boss_id ? ("id:" + c.boss_id) : ("nm:" + c.name + "|" + (c.age || "") + "|" + (c.city || ""));
      if (!map[key]) { map[key] = c; out.push(c); return; }
      var old = map[key];
      Object.keys(c).forEach(function (k) {
        if ((old[k] === null || old[k] === undefined || old[k] === "") &&
          c[k] !== null && c[k] !== undefined && c[k] !== "") old[k] = c[k];
      });
      if (score(c) > score(old)) {
        var idx = out.indexOf(old);
        if (idx >= 0) out[idx] = c;
        map[key] = c;
      }
    });
  });
  return out;
}

function scanTab(tab, taskId) {
  if (!tab) return Promise.reject(new Error("没有可扫描的标签页"));
  if (!isBossUrl(tab.url)) return Promise.reject(new Error("请先打开 BOSS 推荐牛人页或聊天页"));
  return collectFrames(tab.id, "BOSS_COLLECT").then(function (results) {
    var cards = mergeCards(results);
    if (!cards.length) {
      var pages = results.map(function (r) { return r.page; }).join(",");
      throw new Error("未识别到候选人卡片（页面：" + (pages || "未知") + "）。请确认列表已加载，或先保存页面结构校准。");
    }
    return postApi("/api/boss/ingest", {
      task_id: +taskId,
      candidates: cards,
      use_ai: false
    }).then(function (j) {
      var d = j.data || {};
      return {
        ok: true,
        count: d.count || cards.length,
        cards: cards.length,
        pages: results.map(function (r) { return r.page; }),
        frames: results.length
      };
    });
  });
}

function grabResumeTab(tab, taskId) {
  if (!tab) return Promise.reject(new Error("没有可采集的标签页"));
  return collectFrames(tab.id, "BOSS_GRAB_RESUME").then(function (results) {
    for (var i = 0; i < results.length; i++) {
      if (results[i].ok && results[i].body && results[i].body.resume_text) {
        var body = results[i].body;
        body.task_id = +taskId;
        return postApi("/api/boss/resume", body).then(function (j) {
          return { ok: true, candidate: j.data };
        });
      }
    }
    var err = (results[0] && results[0].error) || "未读到简历文本，请先点开在线简历";
    throw new Error(err);
  });
}

function recordAction(payload, action, result, detail) {
  if (!payload || !payload.task_id) return Promise.resolve();
  return postApi("/api/boss/actions", {
    task_id: +payload.task_id,
    candidate_id: payload.candidate_id ? +payload.candidate_id : null,
    run_id: payload.run_id ? +payload.run_id : null,
    action: action,
    result: result,
    detail: detail || ""
  }).catch(function () {});
}

function locateCandidate(payload) {
  return ensureBossTab(payload.source_page).then(function (tab) {
    return focusTab(tab).then(function () {
      return new Promise(function (resolve) { setTimeout(resolve, 900); });
    }).then(function () {
      return collectFrames(tab.id, "BOSS_LOCATE_FRAME", payload);
    }).then(function (results) {
      for (var i = 0; i < results.length; i++) {
        if (results[i].ok) {
          recordAction(payload, "locate", "ok", results[i].page || "");
          return { ok: true, page: results[i].page, name: results[i].name, searched: !!results[i].searched };
        }
      }
      var err = (results[0] && results[0].error) || "当前 BOSS 列表未找到该候选人";
      recordAction(payload, "locate", "fail", err);
      return { ok: false, error: err };
    });
  }).catch(function (e) {
    recordAction(payload, "locate", "fail", String(e));
    return { ok: false, error: String(e) };
  });
}

function openResumeCandidate(payload) {
  return ensureBossTab("recommend").then(function (tab) {
    return focusTab(tab).then(function () {
      return new Promise(function (resolve) { setTimeout(resolve, 900); });
    }).then(function () {
      return collectFrames(tab.id, "BOSS_OPEN_RESUME_FRAME", payload);
    }).then(function (results) {
      for (var i = 0; i < results.length; i++) {
        if (results[i].ok && results[i].body && results[i].body.resume_text) {
          var body = results[i].body;
          body.task_id = +payload.task_id;
          body.candidate_id = payload.candidate_id ? +payload.candidate_id : null;
          return postApi("/api/boss/resume", body).then(function (j) {
            recordAction(payload, "open_resume", "ok", body.frame_url || "");
            return { ok: true, candidate: j.data };
          });
        }
      }
      var err = (results[0] && results[0].error) || "未检测到在线简历，请手动点开后用插件采集";
      recordAction(payload, "open_resume", "fail", err);
      return { ok: false, error: err };
    });
  }).catch(function (e) {
    recordAction(payload, "open_resume", "fail", String(e));
    return { ok: false, error: String(e) };
  });
}

function prefillCandidate(payload) {
  return ensureBossTab(payload.source_page || "chat").then(function (tab) {
    return focusTab(tab).then(function () {
      return new Promise(function (resolve) { setTimeout(resolve, 700); });
    }).then(function () {
      return collectFrames(tab.id, "BOSS_PREFILL_FRAME", payload);
    }).then(function (results) {
      for (var i = 0; i < results.length; i++) {
        if (results[i].ok) {
          recordAction(payload, "prefill", "ok", results[i].page || "");
          return { ok: true, mode: results[i].mode || "filled" };
        }
      }
      var err = (results[0] && results[0].error) || "未找到聊天输入框";
      recordAction(payload, "prefill", "fail", err);
      return { ok: false, error: err };
    });
  }).catch(function (e) {
    recordAction(payload, "prefill", "fail", String(e));
    return { ok: false, error: String(e) };
  });
}

function snapshotAll(tab) {
  if (!tab) return Promise.reject(new Error("没有可保存的标签页"));
  return collectFrames(tab.id, "BOSS_SNAPSHOT_FRAME").then(function (results) {
    var frames = [];
    results.forEach(function (r) {
      frames.push({ url: r.url || "", page_type: r.page_type || "frame", html: r.html || "" });
    });
    if (!frames.length) throw new Error("没有可保存的页面");
    return postApi("/api/boss/snapshot", { page_type: "boss", frames: frames }).then(function (j) {
      return { ok: true, file: j.data.file, count: j.data.count, frames: j.data.frames };
    });
  });
}

chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
  if (!msg || !msg.type) return false;

  if (msg.type === "BOSS_API") {
    var url = msg.url || "";
    if (url.indexOf("http://127.0.0.1:") !== 0 && url.indexOf("http://localhost:") !== 0) {
      sendResponse({ ok: false, error: "只允许访问本地服务" });
      return false;
    }
    var opt = { method: msg.method || "GET", headers: { "Content-Type": "application/json" } };
    if (msg.body !== undefined && msg.body !== null) {
      opt.body = typeof msg.body === "string" ? msg.body : JSON.stringify(msg.body);
    }
    fetch(url, opt).then(function (r) { return r.json(); })
      .then(function (data) { sendResponse({ ok: true, data: data }); })
      .catch(function (e) { sendResponse({ ok: false, error: String(e) }); });
    return true;
  }

  if (msg.type === "BOSS_SCAN") {
    var p = msg.tabId ? getTab(msg.tabId) : activeTab();
    p.then(function (tab) {
      if (!msg.taskId) throw new Error("请先在插件里选择 BOSS 任务");
      return scanTab(tab, msg.taskId);
    }).then(sendResponse).catch(function (e) {
      sendResponse({ ok: false, error: String(e && e.message || e) });
    });
    return true;
  }

  if (msg.type === "BOSS_RESUME") {
    var p2 = msg.tabId ? getTab(msg.tabId) : activeTab();
    p2.then(function (tab) {
      if (!msg.taskId) throw new Error("请先在插件里选择 BOSS 任务");
      return grabResumeTab(tab, msg.taskId);
    }).then(sendResponse).catch(function (e) {
      sendResponse({ ok: false, error: String(e && e.message || e) });
    });
    return true;
  }

  if (msg.type === "BOSS_SNAPSHOT_ALL") {
    var p3 = msg.tabId ? getTab(msg.tabId) : activeTab();
    p3.then(snapshotAll).then(sendResponse).catch(function (e) {
      sendResponse({ ok: false, error: String(e && e.message || e) });
    });
    return true;
  }

  if (msg.type === "BOSS_LOCATE") {
    locateCandidate(msg.payload || {}).then(sendResponse);
    return true;
  }

  if (msg.type === "BOSS_OPEN_RESUME") {
    openResumeCandidate(msg.payload || {}).then(sendResponse);
    return true;
  }

  if (msg.type === "BOSS_PREFILL") {
    prefillCandidate(msg.payload || {}).then(sendResponse);
    return true;
  }

  if (msg.type === "BOSS_PING") {
    activeTab().then(function (tab) {
      if (!tab) { sendResponse({ ok: false, error: "无标签页" }); return; }
      return collectFrames(tab.id, "BOSS_PING").then(function (rs) {
        sendResponse({ ok: true, frames: rs });
      });
    }).catch(function (e) { sendResponse({ ok: false, error: String(e) }); });
    return true;
  }

  return false;
});

// ================= V7.4：简历下载归档 =================
function storageGet(keys) {
  return new Promise(function (resolve) {
    chrome.storage.local.get(keys, function (r) { resolve(r || {}); });
  });
}

function storageSet(obj) {
  return new Promise(function (resolve) {
    chrome.storage.local.set(obj, function () { resolve(); });
  });
}

function extAllowed(name) {
  const low = String(name || "").toLowerCase();
  for (let i = 0; i < RESUME_EXTS.length; i++) {
    if (low.endsWith(RESUME_EXTS[i])) return true;
  }
  return false;
}

function siteFromUrl(url) {
  try {
    const host = new URL(url).hostname.toLowerCase();
    if (host.indexOf("zhipin") >= 0) return "BOSS直聘";
    if (host.indexOf("zhaopin") >= 0) return "智联招聘";
    if (host.indexOf("liepin") >= 0) return "猎聘";
    if (host.indexOf("51job") >= 0) return "前程无忧";
    if (host.indexOf("lagou") >= 0) return "拉勾";
  } catch (e) {}
  return "";
}

function getResumeToken(base, force) {
  if (!force && tokenCache.base === base && tokenCache.token &&
      Date.now() - tokenCache.at < 30 * 60 * 1000) {
    return Promise.resolve(tokenCache.token);
  }
  return fetch(base + "/api/resume/token", { cache: "no-store" })
    .then(function (r) { return r.json(); })
    .then(function (j) {
      const token = (j && j.data && j.data.token) || "";
      tokenCache = { base: base, token: token, at: Date.now() };
      return token;
    });
}

function postResume(base, path, body, retried) {
  return getResumeToken(base, !!retried).then(function (token) {
    return fetch(base + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Resume-Token": token },
      body: JSON.stringify(body || {})
    });
  }).then(function (r) {
    if (r.status === 403 && !retried) return postResume(base, path, body, true);
    return r.json().then(function (j) {
      if (!r.ok || !j.success) throw new Error((j && j.error) || ("HTTP " + r.status));
      return j.data;
    });
  });
}

function updateBadge() {
  discoverApi().then(function (base) {
    return fetch(base + "/api/resume/items?status=pending&limit=1", { cache: "no-store" });
  }).then(function (r) { return r.json(); }).then(function (j) {
    const n = (j && j.data && j.data.counts && j.data.counts.pending) || 0;
    chrome.action.setBadgeBackgroundColor({ color: n ? "#e6a23c" : "#909399" });
    chrome.action.setBadgeText({ text: n > 99 ? "99+" : (n ? String(n) : "") });
  }).catch(function () {
    chrome.action.setBadgeText({ text: "" });
  });
}

function openConfirmWindow(id) {
  discoverApi().then(function (base) {
    chrome.windows.create({
      url: base + "/resume/confirm/" + id,
      type: "popup",
      width: 640,
      height: 800
    }, function () {});
  });
}

function ignoreResume(id) {
  discoverApi().then(function (base) {
    return postResume(base, "/api/resume/items/" + id + "/ignore", {});
  }).then(function () {
    updateBadge();
  }).catch(function () {});
}

function notifyResume(item, base, autoArchived) {
  const nid = "resume-" + item.id;
  const name = (item.parsed && item.parsed.name) || "未识别姓名";
  let title = autoArchived ? "简历已自动归档" : "检测到简历";
  let msg = name + " · " + (item.stored_name || item.suggested_name || item.original_name || "");
  if (autoArchived && item.candidate_id) msg += "（已导入候选人）";
  const opts = {
    type: "basic",
    iconUrl: chrome.runtime.getURL("icon128.png"),
    title: title,
    message: msg.substring(0, 180),
    contextMessage: (item.source || "") + (autoArchived ? "" : " · 点击选择归档位置"),
    priority: 2
  };
  if (!autoArchived) {
    opts.buttons = [{ title: "选择归档位置" }, { title: "忽略" }];
  }
  chrome.notifications.create(nid, opts, function () {});
}

function queueDownload(rec) {
  return storageGet(["resumeQueue"]).then(function (d) {
    const q = d.resumeQueue || [];
    if (q.some(function (x) { return x.download_id && x.download_id === rec.download_id; })) return;
    q.push(rec);
    while (q.length > 50) q.shift();
    return storageSet({ resumeQueue: q });
  });
}

function handleDownload(it) {
  if (!it || !it.filename) return;
  if (it.byExtensionId === chrome.runtime.id) return;
  if (!extAllowed(it.filename)) return;
  const size = Number(it.fileSize || it.totalBytes || 0);
  if (size > 0 && size < RESUME_MIN) return;
  const url = String(it.url || it.finalUrl || "");
  if (!url || url.indexOf("chrome-extension://") === 0) return;
  if (url.indexOf("http://127.0.0.1") === 0 || url.indexOf("http://localhost") === 0) return;

  const rec = {
    download_id: String(it.id || ""),
    path: it.filename,
    filename: it.filename.split(/[\\/]/).pop(),
    url: url,
    site: siteFromUrl(url),
    page_title: "",
    size: size,
    ts: Date.now()
  };

  storageGet(["resumePausedUntil", "resumeSeen"]).then(function (d) {
    if (d.resumePausedUntil && Date.now() < d.resumePausedUntil) return;
    const seen = d.resumeSeen || {};
    if (rec.download_id && seen[rec.download_id]) return;
    seen[rec.download_id] = Date.now();
    const keys = Object.keys(seen);
    if (keys.length > 300) {
      keys.sort(function (a, b) { return seen[a] - seen[b]; });
      for (let i = 0; i < keys.length - 200; i++) delete seen[keys[i]];
    }
    return storageSet({ resumeSeen: seen }).then(function () {
      return discoverApi();
    }).then(function (base) {
      return postResume(base, "/api/resume/download", rec).then(function (data) {
        const item = data.item;
        const auto = !!data.auto_archived;
        notifyResume(item, base, auto);
        updateBadge();
      }).catch(function () {
        // 平台未启动/端口不通：排队，启动后补传
        queueDownload(rec);
      });
    });
  });
}

function flushResumeQueue() {
  return storageGet(["resumeQueue"]).then(function (d) {
    const q = d.resumeQueue || [];
    if (!q.length) return;
    return discoverApi().then(function (base) {
      let i = 0;
      function next() {
        if (i >= q.length) return storageSet({ resumeQueue: [] }).then(updateBadge);
        const rec = q[i++];
        return postResume(base, "/api/resume/download", rec).then(function (data) {
          notifyResume(data.item, base, !!data.auto_archived);
          return next();
        }).catch(function () {
          // 保留剩余记录，等下次重试
          return storageSet({ resumeQueue: q.slice(i - 1) });
        });
      }
      return next();
    });
  });
}

chrome.downloads.onChanged.addListener(function (delta) {
  if (!delta || !delta.state || delta.state.current !== "complete") return;
  chrome.downloads.search({ id: delta.id }, function (items) {
    if (items && items[0]) handleDownload(items[0]);
  });
});

chrome.notifications.onClicked.addListener(function (nid) {
  if (String(nid).indexOf("resume-") !== 0) return;
  const id = parseInt(String(nid).slice(7), 10);
  if (id) openConfirmWindow(id);
  chrome.notifications.clear(nid, function () {});
});

chrome.notifications.onButtonClicked.addListener(function (nid, idx) {
  if (String(nid).indexOf("resume-") !== 0) return;
  const id = parseInt(String(nid).slice(7), 10);
  if (idx === 0) openConfirmWindow(id);
  else if (id) ignoreResume(id);
  chrome.notifications.clear(nid, function () {});
});

chrome.runtime.onInstalled.addListener(function () {
  chrome.alarms.create("resumeQueue", { periodInMinutes: 1 });
  flushResumeQueue();
  updateBadge();
});

chrome.runtime.onStartup.addListener(function () {
  chrome.alarms.create("resumeQueue", { periodInMinutes: 1 });
  flushResumeQueue();
  updateBadge();
});

chrome.alarms.onAlarm.addListener(function (alarm) {
  if (alarm && alarm.name === "resumeQueue") {
    flushResumeQueue();
    updateBadge();
  }
});

chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
  if (!msg || !msg.type) return false;
  if (msg.type === "apiBase") {
    discoverApi().then(function (base) { sendResponse({ base: base }); });
    return true;
  }
  if (msg.type === "resumeStatus") {
    discoverApi().then(function (base) {
      return fetch(base + "/api/resume/items?status=pending&limit=1", { cache: "no-store" })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          const counts = (j && j.data && j.data.counts) || {};
          return storageGet(["resumePausedUntil"]).then(function (d) {
            sendResponse({
              ok: true, base: base, pending: counts.pending || 0,
              paused: !!(d.resumePausedUntil && Date.now() < d.resumePausedUntil)
            });
          });
        });
    }).catch(function (e) {
      sendResponse({ ok: false, error: String(e) });
    });
    return true;
  }
  if (msg.type === "openResume") {
    discoverApi().then(function (base) {
      chrome.tabs.create({ url: base + "/#resume" });
    });
    return true;
  }
  if (msg.type === "pauseResume") {
    const minutes = Number(msg.minutes || 30);
    storageSet({ resumePausedUntil: Date.now() + minutes * 60 * 1000 }).then(function () {
      sendResponse({ ok: true, paused: true });
    });
    return true;
  }
  return false;
});
