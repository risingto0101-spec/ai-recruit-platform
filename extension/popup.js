/* AI招聘助手 V7.4 - Edge 插件弹窗：抓取 / 粘贴 / AI 解析 / 确认导入在途候选人 + 简历收件箱状态 */
const DEFAULT_API = "http://127.0.0.1:8000";
let API = DEFAULT_API;
const $ = (id) => document.getElementById(id);
let parsedFields = null;

function discoverApi() {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage({ type: "apiBase" }, (res) => {
      if (res && res.base) API = res.base;
      resolve(API);
    });
  });
}

function refreshResumeStatus() {
  const el = $("resumeStatus");
  chrome.runtime.sendMessage({ type: "resumeStatus" }, (res) => {
    if (!res || !res.ok) {
      el.textContent = "未连接本地平台；下载会先排队";
      el.className = "status err";
      return;
    }
    if (res.paused) {
      el.textContent = "已暂停接收下载，30 分钟后恢复";
      el.className = "status loading";
      return;
    }
    el.textContent = res.pending > 0
      ? ("待确认 " + res.pending + " 份简历 · " + res.base)
      : ("暂无待确认 · " + res.base);
    el.className = res.pending > 0 ? "status loading" : "status ok";
  });
}

function setStatus(el, text, cls) {
  el.textContent = text;
  el.className = "status " + (cls || "");
  el.style.display = "block";
}

// 检测本地服务
async function checkService() {
  const el = $("svcStatus");
  try {
    await discoverApi();
    const r = await fetch(API + "/api/health", { signal: AbortSignal.timeout(3000) });
    const j = await r.json();
    if (j.success) {
      el.textContent = "本地服务已连接 ✓";
      el.className = "status ok";
      return true;
    }
  } catch (e) {}
  el.textContent = "未检测到本地服务，请先双击启动 AI招聘助手V6.0.exe";
  el.className = "status err";
  return false;
}

// 抓取当前页文本 → 填入输入框
$("btnGrab").addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) return;
  const st = $("parseStatus");
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => {
        const selectors = [
          ".resume-box", ".resume-content", ".resume-detail",
          "[class*='resume']", "[class*='detail-dialog']",
          ".boss-popup-container", "main", "body"
        ];
        for (const sel of selectors) {
          const el = document.querySelector(sel);
          if (el && el.innerText && el.innerText.trim().length > 50) {
            return el.innerText.trim();
          }
        }
        return document.body.innerText.trim();
      }
    });
    const text = (results[0] && results[0].result || "").slice(0, 15000);
    if (!text) {
      setStatus(st, "未抓到内容，请确认页面已加载完成", "err");
      return;
    }
    $("inputText").value = text;
    setStatus(st, "已抓取 " + text.length + " 字，请点「AI 解析」", "ok");
    $("inputText").focus();
  } catch (e) {
    setStatus(st, "抓取失败: " + e.message + "（请刷新页面后重试）", "err");
  }
});

// AI 解析
$("btnParse").addEventListener("click", async () => {
  const text = $("inputText").value.trim();
  if (!text) {
    setStatus($("parseStatus"), "请先粘贴候选人信息或抓取页面", "err");
    return;
  }
  const st = $("parseStatus");
  const btn = $("btnParse");
  btn.disabled = true;
  setStatus(st, "AI 解析中（约 3-25 秒，自动结合岗位库确认意向岗位）...", "loading");
  $("preview").style.display = "none";
  $("btnImport").style.display = "none";
  $("okMsg").style.display = "none";
  try {
    const r = await fetch(API + "/api/candidates/parse", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text })
    });
    const j = await r.json();
    if (!j.success) throw new Error(j.error);
    parsedFields = j.data.fields || {};
    const f = parsedFields;
    const rows = [
      ["姓名", f.name], ["性别", f.gender], ["学历", f.education],
      ["院校", f.school], ["现居地", f.location], ["英语", f.english_level],
      ["年限", f.years_exp], ["意向岗位", f.intended_job],
      ["期望薪资", f.salary_expect], ["手机", f.phone],
      ["微信", f.wechat], ["邮箱", f.email]
    ];
    let html = '<div class="pv-name">' + (f.name || "未命名") + "</div>";
    for (const [k, v] of rows) {
      if (v) html += '<div><span class="pv-k">' + k + "：</span>" + v + "</div>";
    }
    if (f.skills) html += '<div><span class="pv-k">技能：</span>' + f.skills + "</div>";
    if (j.data.intent_hint) html += '<div class="pv-hint">✓ ' + j.data.intent_hint + "</div>";
    $("preview").innerHTML = html;
    $("preview").style.display = "block";
    setStatus(st, "解析完成，请核对信息后导入", "ok");
    $("btnImport").style.display = "block";
  } catch (e) {
    setStatus(st, "解析失败: " + e.message, "err");
  }
  btn.disabled = false;
});

// 确认导入人才库
$("btnImport").addEventListener("click", async () => {
  if (!parsedFields) return;
  const btn = $("btnImport");
  btn.disabled = true;
  btn.textContent = "正在导入...";
  const f = parsedFields;
  const raw = $("inputText").value.trim().slice(0, 20000);
  try {
    const add = await fetch(API + "/api/candidates", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: f.name || "未命名",
        gender: f.gender, location: f.location, school: f.school,
        education: f.education, english_level: f.english_level,
        years_exp: f.years_exp, intended_job: f.intended_job,
        skills: f.skills, salary_expect: f.salary_expect,
        phone: f.phone, wechat: f.wechat, email: f.email,
        work_experience: f.work_experience || "[]",
        project_experience: f.project_experience || "[]",
        status: "待联系", source: "插件录入", raw_text: raw
      })
    });
    const aj = await add.json();
    if (!aj.success) throw new Error(aj.error);
    const okMsg = $("okMsg");
    okMsg.innerHTML = "✓ 已导入人才库：" + (f.name || "未命名") +
      '<div style="margin-top:6px"><button class="btn btn-plain" id="btnOpen2" style="margin-top:4px;width:auto;padding:6px 14px">去人才库查看</button></div>';
    okMsg.style.display = "block";
    setStatus($("parseStatus"), "导入成功", "ok");
    $("btnImport").style.display = "none";
    $("preview").style.display = "none";
    document.getElementById("btnOpen2").addEventListener("click", () => {
      chrome.tabs.create({ url: API + "/" });
    });
  } catch (e) {
    setStatus($("parseStatus"), "导入失败: " + e.message, "err");
  }
  btn.disabled = false;
  btn.textContent = "确认导入人才库";
});

// ---------------- BOSS 推荐牛人（V6.0） ----------------
function setBossStatus(text, cls) {
  const el = $("bossStatus");
  el.textContent = text;
  el.className = "status " + (cls || "");
  el.style.display = "block";
}

async function loadBossTasks() {
  const sel = $("bossTaskSelect");
  try {
    const r = await fetch(API + "/api/boss/tasks");
    const j = await r.json();
    const tasks = (j && j.data) || [];
    sel.innerHTML = "";
    if (!tasks.length) {
      const o = document.createElement("option");
      o.value = "";
      o.textContent = "（请先在系统里新建 BOSS 任务）";
      sel.appendChild(o);
      return;
    }
    for (const t of tasks) {
      const o = document.createElement("option");
      o.value = String(t.id);
      const mode = (t.mode === "standard") ? "Standard" : "Lite";
      o.textContent = (t.name || ("任务 " + t.id)) + " · " + (t.job_title || "未关联岗位") + " · " + mode;
      sel.appendChild(o);
    }
    const saved = await chrome.storage.local.get(["bossTaskId"]);
    if (saved && saved.bossTaskId && tasks.some((t) => String(t.id) === String(saved.bossTaskId))) {
      sel.value = String(saved.bossTaskId);
    }
    await chrome.storage.local.set({ bossTaskId: sel.value });
  } catch (e) {
    setBossStatus("读取 BOSS 任务失败: " + e.message, "err");
  }
}

async function bossSend(type) {
  const taskId = $("bossTaskSelect").value;
  if (!taskId) {
    setBossStatus("请先在系统「BOSS 招聘」新建任务，并在上方选择任务", "err");
    return;
  }
  await chrome.storage.local.set({ bossTaskId: taskId });
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) {
    setBossStatus("未找到当前标签页", "err");
    return;
  }
  try {
    const res = await chrome.runtime.sendMessage({ type: type, taskId: taskId, tabId: tab.id });
    if (res && res.ok) {
      if (type === "BOSS_SCAN") setBossStatus("已采集 " + (res.count || 0) + " 人（含 iframe），回到系统刷新查看", "ok");
      else if (type === "BOSS_RESUME") setBossStatus("简历已上报并重新评分", "ok");
      else setBossStatus("页面结构已保存（含 iframe）：" + (res.file || ""), "ok");
    } else {
      setBossStatus((res && res.error) || "页面未返回采集结果", "err");
    }
  } catch (e) {
    setBossStatus("请在 BOSS 页面或本地演示页使用（当前页面未注入采集脚本）", "err");
  }
}

$("btnBossScan").addEventListener("click", () => bossSend("BOSS_SCAN"));
$("btnBossResume").addEventListener("click", () => bossSend("BOSS_RESUME"));
$("btnBossSnapshot").addEventListener("click", () => bossSend("BOSS_SNAPSHOT_ALL"));
$("bossTaskSelect").addEventListener("change", async () => {
  await chrome.storage.local.set({ bossTaskId: $("bossTaskSelect").value });
  setBossStatus("已切换任务，请点扫描", "ok");
});

// 打开系统
$("btnOpen").addEventListener("click", () => {
  chrome.tabs.create({ url: API });
});

// 简历收件箱
$("btnOpenResume").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "openResume" });
});
$("btnPauseResume").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "pauseResume", minutes: 30 }, () => {
    refreshResumeStatus();
  });
});

checkService().then(loadBossTasks);
refreshResumeStatus();
