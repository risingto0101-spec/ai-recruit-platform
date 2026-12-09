# -*- coding: utf-8 -*-
"""V7.3.2 API 端到端冒烟验证（标准库，无依赖，48 项）。

用法：
    python smoke_v732_api.py                        # 默认 127.0.0.1:8000
    python smoke_v732_api.py http://127.0.0.1:8080  # 办公电脑自动换端口时
    AI_BASE=http://127.0.0.1:8080 python smoke_v732_api.py
    AI_DB=D:/path/to/data.db python smoke_v732_api.py  # 手工指定数据库

注意：会写入少量测试数据（V732-SMOKE-* 岗位、v732-* 候选人、
临时切换 test_mode 后会复原）。建议只在验收副本上运行，不要直接跑生产库。
"""
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else
        os.environ.get("AI_BASE", "http://127.0.0.1:8000")).rstrip("/")
_HERE = os.path.dirname(os.path.abspath(__file__))
_CANDIDATES = [
    os.environ.get("AI_DB"),
    os.path.join(_HERE, "..", "data.db"),          # EXE 模式：EXE 同目录
    os.path.join(_HERE, "..", "src", "data.db"),  # 源码模式：src 目录
]
DB = next((p for p in _CANDIDATES if p and os.path.isfile(p)), "")
if not DB:
    print("[WARN] 未找到 data.db；需要数据库直连的检查项将不可用。")
    print("       请用 AI_DB 环境变量指定路径，或在 EXE/源码目录下运行本脚本。")

PASS = []
FAIL = []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("[OK]   " if cond else "[FAIL] ") + name + (("  | " + str(extra)) if extra else ""))


def req(path, method="GET", body=None, raw=False):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            b = resp.read()
            return resp.status, (b if raw else json.loads(b.decode("utf-8")))
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b.decode("utf-8"))
        except Exception:
            return e.code, b.decode("utf-8", "replace")
    except Exception as e:
        return 0, {"error": str(e)}


def d(path, method="GET", body=None):
    s, j = req(path, method, body)
    return s, (j.get("data") if isinstance(j, dict) else None), j


print("=" * 66)
print("  V7.3.2 API 端到端验证   BASE =", BASE)
print("=" * 66)

# ---------- 基础 ----------
s, j = req("/api/health")
check("健康检查 & 版本号 7.3.2", s == 200 and j.get("data", {}).get("version") == "7.3.2",
      j.get("data"))
s, html = req("/", raw=True)
check("首页含 BOSS 工作台导航", s == 200 and b"BOSS \xe5\xb7\xa5\xe4\xbd\x9c\xe5\x8f\xb0" in html
      or (s == 200 and "BOSS 工作台" in html.decode("utf-8", "replace")))
for u in ("/static/boss_v732.js?v=7.3.2", "/static/boss_v732.css?v=7.3.2",
          "/static/ai_assistant.js"):
    s, b = req(u, raw=True)
    check("静态资源 " + u.split("?")[0], s == 200 and len(b) > 500, len(b))

# ---------- P0 安全底座 ----------
s, st, _ = d("/api/boss/guard/state")
check("guard/state 默认 test_mode=1", s == 200 and st.get("test_mode") == 1, st.get("test_mode"))
check("guard/state D12 二级开关默认关", st.get("allow_resume_read") == 0)
check("guard/state 架构级只读保证", st.get("readonly_hard_guarantee") is True)
check("guard/state 带 guard_config", isinstance(st.get("guard_config"), dict)
      and st["guard_config"].get("daily_action_cap") == 60)

s, cfg, _ = d("/api/boss/guard/config")
check("guard/config GET", s == 200 and isinstance(cfg, dict))

s, cfg2, _ = d("/api/boss/guard/config", "POST",
               {"test_mode": 1, "allow_resume_read": 1,
                "guard_config": {"daily_action_cap": 55}})
check("test_mode=1 强制关闭 D12 二级开关", cfg2.get("allow_resume_read") == 0)
check("guard_config 参数可写", cfg2["guard_config"].get("daily_action_cap") == 55)

# 即使把 test_mode 关掉，发送类动作也必须被架构级红线拦下
d("/api/boss/guard/config", "POST", {"test_mode": 0})
s, dr, _ = d("/api/boss/actions/dispatch", "POST", {"action": "send_message", "detail": "x"})
check("R-1 发送动作在 test_mode=0 仍被硬拦",
      s == 200 and dr.get("dry_run") is True and dr.get("blocked_by") == "readonly_guard",
      dr.get("blocked_by"))
d("/api/boss/guard/config", "POST", {"test_mode": 1})

s, dr2, _ = d("/api/boss/revive/execute", "POST", {"ids": [1], "layer": "R3"})
check("test_mode=1 恢复执行短路为 dry_run", s == 200 and dr2.get("dry_run") is True,
      dr2.get("blocked_by"))

s, ev, _ = d("/api/boss/guard/event", "POST",
             {"intended_action": "click", "blocked_by": "readonly_guard",
              "detail": "尝试点击打招呼按钮", "url": "https://www.zhipin.com/x"})
check("guard/event 拦截事件上报", s == 200 and ev.get("logged") is True)

s, ev2, _ = d("/api/boss/guard/event", "POST",
              {"intended_action": "scan", "blocked_by": "risk_signal",
               "detail": "页面出现：操作过于频繁"})
check("L3 风险文案触发全局急停", s == 200 and ev2.get("stopped") is True, ev2.get("risk"))
s, _, j = d("/api/boss/revive/scan")
check("急停期间扫描被拒绝", s == 423, j.get("error"))
s, rs, _ = d("/api/boss/guard/resume", "POST", {"confirm": 1})
check("人工解除急停", s == 200 and rs.get("stopped") is False)

s, rep, _ = d("/api/boss/guard/report")
check("干跑报告零发送断言", s == 200 and rep.get("zero_send_assert") is True,
      "total=%s actual_sends=%s" % (rep.get("total"), rep.get("actual_sends")))
check("干跑报告按 blocked_by 分组", isinstance(rep.get("by_blocked_by"), dict)
      and len(rep["by_blocked_by"]) > 0)

# ---------- P1 岗位同步 ----------
postings = [{
    "boss_job_id": "V732-SMOKE-001", "title": "Java 工程师",
    "salary_text": "15-25K", "city": "深圳", "status": "招聘中",
    "jd_raw": ("岗位名称：Java 工程师\n薪资：15-25K\n工作城市：深圳\n"
               "岗位职责：负责后端服务开发与维护\n"
               "任职要求：本科以上，3年经验，熟悉 Spring Boot\n"
               "招聘人数：2 人"),
}, {
    "boss_job_id": "V732-SMOKE-002", "title": "招聘专员",
    "salary_text": "8-12K", "city": "深圳", "status": "招聘中",
    "jd_raw": "岗位名称：招聘专员\n薪资：8-12K\n工作城市：深圳\n任职要求：大专以上",
}]
s, ca, _ = d("/api/boss/jobs/cache", "POST", {"postings": postings})
check("jobs/cache 缓存插件采集", s == 200 and ca.get("cached") == 2)

s, r1, _ = d("/api/boss/jobs/sync", "POST",
             {"account_tag": "smoke", "postings": postings})
rep1 = r1.get("report") or r1
check("jobs/sync 首次同步新增岗位", s == 200 and rep1.get("created") == 2,
      "created=%s updated=%s failed=%s" % (rep1.get("created"), rep1.get("updated"),
                                           rep1.get("failed")))
check("同步报告含字段完整度", all(x.get("field_completeness", 0) > 0
                          for x in rep1.get("details", []) if x.get("action") != "failed"))

s, r2, _ = d("/api/boss/jobs/sync", "POST",
             {"account_tag": "smoke", "postings": postings})
rep2 = r2.get("report") or r2
check("重复同步不新增（幂等）", s == 200 and rep2.get("created") == 0
      and rep2.get("updated") == 2,
      "created=%s updated=%s" % (rep2.get("created"), rep2.get("updated")))

con = sqlite3.connect(DB)
# 老库可能已有历史 open_resume 动作；只检查本次冒烟是否「新增」，避免假阳性
BASELINE_RESUME = con.execute(
    "SELECT COUNT(*) FROM boss_actions WHERE action='open_resume'").fetchone()[0]
n = con.execute("SELECT COUNT(*) FROM jobs WHERE boss_job_id=?",
                ("V732-SMOKE-001",)).fetchone()[0]
check("数据库同一 boss_job_id 仅 1 行", n == 1, "rows=%d" % n)
row = con.execute("SELECT id,job_no,responsibility,requirement,salary_budget,city "
                  "FROM jobs WHERE boss_job_id=?", ("V732-SMOKE-001",)).fetchone()
check("JD 字段成功写入 jobs", bool(row and row[2] and row[3] and row[4] and row[5]),
      "job_no=%s" % (row[1] if row else None))
manual_no = "JOB-MANUAL-KEEP"
con.execute("UPDATE jobs SET job_no=? WHERE boss_job_id=?",
            (manual_no, "V732-SMOKE-001"))
con.commit()
d("/api/boss/jobs/sync", "POST", {"account_tag": "smoke", "postings": postings})
kept = con.execute("SELECT job_no FROM jobs WHERE boss_job_id=?",
                   ("V732-SMOKE-001",)).fetchone()[0]
check("人工修改的 job_no 不被覆盖", kept == manual_no, kept)

s, pl, _ = d("/api/boss/jobs/postings")
check("jobs/postings 快照列表", s == 200 and len(pl.get("postings", [])) >= 2,
      len(pl.get("postings", [])))
pid = next((x["id"] for x in pl["postings"]
            if x["boss_job_id"] == "V732-SMOKE-002"), None)
s, _, j = d("/api/boss/jobs/postings/%s/confirm" % pid, "POST",
            {"job_id": row[0]})
check("已绑定岗位再关联被正确拒绝", s == 400 and "新建岗位" in str(j.get("error", "")),
      j.get("error"))
s, cf, _ = d("/api/boss/jobs/postings/%s/confirm" % pid, "POST",
             {"create_new": True})
cf = cf or {}
check("冲突映射可新建岗位单独建档", s == 200 and isinstance(cf.get("job_id"), int),
      cf.get("job_id"))

# ---------- P2 / P3 渠道 ----------
s, cc, _ = d("/api/boss/channels/config")
check("channels/config 双策略档", s == 200 and "recommend" in (cc.get("config") or cc)
      and "delivered" in (cc.get("config") or cc))
c2 = cc.get("config") or cc
check("auto_send 恒为 false（R-1）", c2["recommend"]["auto_send"] is False
      and c2["delivered"]["auto_send"] is False)
s, cc2, _ = d("/api/boss/channels/config", "POST",
              {"delivered": {"reply_sla_minutes": 25}})
check("策略档可写且 auto_send 不可开", s == 200 and
      (cc2["config"]["delivered"]["reply_sla_minutes"] == 25) and
      cc2["config"]["delivered"]["auto_send"] is False)

s, pr, _ = d("/api/boss/channels/priority?channel=delivered")
check("channels/priority 接口可用", s == 200 and isinstance(pr.get("items"), list))

# 造一个岗位 + 任务，用于 ingest 验证四路分流
s, nj, _ = d("/api/jobs", "POST", {"title": "V732测试岗位", "status": "招聘中"})
jid = (nj or {}).get("id")
if not jid:
    row2 = con.execute("SELECT id FROM jobs WHERE title=?", ("V732测试岗位",)).fetchone()
    jid = row2[0] if row2 else row[0]
s, nt, _ = d("/api/boss/tasks", "POST", {"job_id": jid, "name": "V732冒烟任务"})
tid = (nt or {}).get("id")
ingest = [
    {"boss_id": "v732-del-1", "name": "投递者甲", "source_page": "inbox",
     "source_channel": "delivered", "unread": 1, "has_new_greeting_tag": True,
     "has_resume_card": True, "applied_job": "V732测试岗位",
     "delivered_at": "2026-11-08 09:00:00", "resume_text": "本科 5年 Java 经验",
     "education": "本科", "years_exp": 5},
    {"boss_id": "v732-old-1", "name": "老会话乙", "source_page": "chat",
     "unread": 0, "last_sender": "me", "last_message": "上次聊过"},
    {"boss_id": "v732-rec-1", "name": "推荐者丙", "source_page": "recommend",
     "education": "本科", "years_exp": 4},
]
s, ig, _ = d("/api/boss/ingest", "POST",
             {"task_id": tid, "candidates": ingest})
items = (ig or {}).get("items", [])
check("ingest 四路分流返回渠道", s == 200 and len(items) == 3,
      [(x.get("channel"), x.get("score")) for x in items])
by_name = dict((x.get("name"), x) for x in items)
check("delivered 走完整评分（B1 解锁）",
      by_name.get("投递者甲", {}).get("channel") == "delivered"
      and isinstance(by_name.get("投递者甲", {}).get("score"), int),
      by_name.get("投递者甲"))
check("老会话无红点判 unknown（D7）",
      by_name.get("老会话乙", {}).get("channel") == "unknown"
      and by_name.get("老会话乙", {}).get("score") is None,
      by_name.get("老会话乙"))
check("recommend 仍正常评分", by_name.get("推荐者丙", {}).get("channel") == "recommend")

s, pend, _ = d("/api/boss/inbox/pending")
pend = pend or {"items": [], "unknown": []}
check("inbox/pending 含已投递待处理", s == 200 and
      any(x.get("name") == "投递者甲" for x in pend.get("items", [])),
      pend.get("count"))
check("unknown 单独列入待确认区", pend.get("unknown_count", 0) >= 1,
      pend.get("unknown_count"))
cid = next((x["id"] for x in pend["items"] if x.get("name") == "投递者甲"), None)
s, mk, _ = d("/api/boss/inbox/mark", "POST", {"ids": [cid]})
check("inbox/mark 红点清零台账", s == 200 and mk.get("marked") == 1)
uid = next((x["id"] for x in pend["unknown"] if x.get("name") == "老会话乙"), None)
s, cfch, _ = d("/api/boss/inbox/confirm-channel", "POST",
               {"id": uid, "channel": "delivered"})
check("unknown 人工确认渠道", s == 200 and cfch.get("channel") == "delivered")

# delivered 分支不写 open_resume 动作（不占 resume_cap 额度）
acts = con.execute("SELECT COUNT(*) FROM boss_actions WHERE action='open_resume'").fetchone()[0]
delta = acts - BASELINE_RESUME
check("delivered 读简历不占 open_resume 额度", delta == 0,
      "本次新增=%d（历史基线=%d）" % (delta, BASELINE_RESUME))

# ---------- P4 恢复 ----------
s, sc, _ = d("/api/boss/revive/scan")
check("revive/scan 五层分组", s == 200 and set(["R1", "R2", "R3", "R4", "R5"])
      .issubset(set((sc.get("counts") or {}).keys())), sc.get("counts"))
s, pv, _ = d("/api/boss/revive/preview?layer=R3")
check("revive/preview 只读且不落状态", s == 200 and pv.get("dry_run") is True)
s, ex, _ = d("/api/boss/revive/exclude", "POST", {"id": uid, "reason": "冒烟测试排除"})
check("revive/exclude 加入不恢复名单", s == 200 and ex.get("excluded") is True)

# ---------- V7.2 / V7.3 老接口回归 ----------
old = ["/api/settings", "/api/jobs", "/api/jobs/next-no", "/api/candidates",
       "/api/overview", "/api/boss/tasks", "/api/boss/stats", "/api/boss/queue",
       "/api/offer/info", "/api/ai/status", "/api/health"]
good = 0
for p in old:
    s, j = req(p)
    okk = s == 200 and isinstance(j, dict) and j.get("success") is True
    good += 1 if okk else 0
    if not okk:
        print("      老接口异常:", p, s, str(j)[:120])
check("V7.2/V7.3 老接口回归 %d/%d" % (good, len(old)), good == len(old))
s, b = req("/api/export/jobs", raw=True)
check("Excel 导出仍可用", s == 200 and b[:2] == b"PK", len(b))

con.close()
print("=" * 66)
print("  通过 %d 项 / 失败 %d 项" % (len(PASS), len(FAIL)))
if FAIL:
    print("  失败清单:", FAIL)
print("=" * 66)
sys.exit(1 if FAIL else 0)
