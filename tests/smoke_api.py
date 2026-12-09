# -*- coding: utf-8 -*-
"""V7.3 API 端到端冒烟验证（标准库，无依赖）。

用法：
    python smoke_api.py                       # 默认 127.0.0.1:8000
    python smoke_api.py http://127.0.0.1:8080  # 办公电脑上平台自动换端口时

会写入少量测试配置/知识库并在末尾删除，不改动 V7.2 任何业务表。
"""
import io
import json
import sys
import time
import urllib.request
import urllib.error
import urllib.parse
import uuid

import os
BASE = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("AI_BASE", "http://127.0.0.1:8000")).rstrip("/")
# 用法：python smoke_api.py http://127.0.0.1:8080
PASS, FAIL = [], []


def req(path, method="GET", body=None, raw=False, headers=None):
    data = None
    hd = dict(headers or {})
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hd["Content-Type"] = "application/json; charset=utf-8"
    r = urllib.request.Request(BASE + path, data=data, method=method, headers=hd)
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            payload = resp.read()
            return resp.status, (payload if raw else json.loads(payload.decode("utf-8")))
    except urllib.error.HTTPError as e:
        payload = e.read()
        try:
            return e.code, json.loads(payload.decode("utf-8"))
        except Exception:
            return e.code, payload.decode("utf-8", "replace")


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [OK]   " if cond else "  [FAIL] ") + name + ("  " + str(detail) if detail else ""))


def multipart(path, filename, content, job_key):
    boundary = "----V73BOUND" + uuid.uuid4().hex
    parts = []
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"job_key\"\r\n\r\n%s\r\n"
                  % (boundary, job_key)).encode("utf-8"))
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
                  "Content-Type: text/plain\r\n\r\n" % (boundary, filename)).encode("utf-8"))
    parts.append(content.encode("utf-8"))
    parts.append(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
    data = b"".join(parts)
    return req(path, "POST", raw=True, headers={
        "Content-Type": "multipart/form-data; boundary=" + boundary,
    }) if False else _raw_post(path, data, boundary)


def _raw_post(path, data, boundary):
    r = urllib.request.Request(BASE + path, data=data, method="POST", headers={
        "Content-Type": "multipart/form-data; boundary=" + boundary})
    with urllib.request.urlopen(r, timeout=20) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


# 等待服务
ready = False
for _ in range(30):
    try:
        s, d = req("/api/health")
        ready = (s == 200 and d.get("data", {}).get("version") == "7.3.0")
        if ready:
            break
    except Exception:
        time.sleep(0.4)
check("服务启动 /api/health = 7.3.0", ready)
if not ready:
    print("服务未就绪，退出"); sys.exit(1)

s, page = req("/", raw=True)
check("首页可访问", s == 200)
check("首页含 AI 助手导航", b"AI \xe5\x8a\xa9\xe6\x89\x8b" in page)
s, js = req("/static/ai_assistant.js?v=7.3.0", raw=True)
check("前端脚本可访问", s == 200 and b"loadAll" in js and b"XMLHttpRequest" in js)
s, css = req("/static/ai_assistant.css?v=7.3.0", raw=True)
check("前端样式可访问", s == 200 and b"ai-hero" in css)

s, d = req("/api/ai/status")
check("状态接口", d.get("success") and "model_connected" in d.get("data", {}),
      d.get("data", {}).get("version"))

s, d = req("/api/ai/jobs")
check("岗位列表含通用", d.get("success") and "通用" in d.get("data", {}).get("jobs", []))

s, d = req("/api/ai/rules")
rules = d.get("data", {}).get("rules", "")
check("推荐版 11 条规则", all(t in rules for t in
      ["不提岗位名", "不发票码", "不承诺", "语气"]))

cfg = {
    "requirements": {"salary_min": "3", "salary_max": "10", "education": "本科及以上",
                     "gender": "男", "exp_min": "1", "exp_max": "5",
                     "age_min": "20", "age_max": "35", "activity": "不限",
                     "skills": "档案管理,公文写作,数据录入", "notes": "行政基础工作"},
    "scoring": {"enabled": True, "threshold": 60, "greeting_mode": "default"},
    "auto_reply": {"enabled": False, "auto_send": False, "followup_enabled": True,
                   "followup_hours": 2, "followup_text": ""},
    "instructions": {"extra": "你是真人HR，回复简短。", "miss": "可以发一份简历，让我们领导看一下。"},
    "exchange": {"enabled": True, "want": ["wechat", "phone"], "threshold": "asked",
                 "stop_on_receive": True, "stop_kinds": ["wechat", "phone"]},
    "interview": {"enabled": False},
}
s, d = req("/api/ai/config", "POST", {"job_key": "项目社工", "config": cfg})
check("保存岗位配置", d.get("success") and
      d.get("data", {}).get("config", {}).get("requirements", {}).get("education") == "本科及以上")
s, d = req("/api/ai/config?job_key=" + urllib.parse.quote("项目社工"))
check("回读岗位配置", d.get("data", {}).get("config", {}).get("scoring", {}).get("threshold") == 60)

kb = ("第一条：项目社工岗位薪资 3000-5000 元/月，试用期三个月。\n" * 8 +
      "第二条：月休四天，缴纳五险，上班时间 9:00-18:00。\n" * 8 +
      "第三条：工作地点贵阳市南明区，学历要求本科及以上。\n" * 8)
s, d = multipart("/api/ai/knowledge/upload", "项目社工-知识库.txt", kb, "项目社工")
chunks = d.get("data", {}).get("chunks", 0)
check("上传知识库并切块", d.get("success") and chunks >= 2, "chunks=%s" % chunks)

s, d = req("/api/ai/knowledge?job_key=" + urllib.parse.quote("项目社工"))
check("知识库列表", len(d.get("data", {}).get("docs", [])) == 1)

s, d = req("/api/ai/knowledge/preview", "POST", {"job_key": "项目社工", "query": "薪资多少？"})
hits = d.get("data", {}).get("hits", [])
check("知识库检索命中薪资块", bool(hits) and "薪资" in hits[0]["text"])

s, d = req("/api/ai/score", "POST", {
    "job_key": "项目社工", "name": "杨智源",
    "profile": {"education": "本科", "years_exp": 3, "age": 28, "salary_expect": "5K",
                "skills": "档案管理,公文写作,数据录入", "activity": "刚刚活跃"}})
sc = d.get("data", {})
check("AI 评分 - 合格候选人", sc.get("score", 0) >= 60 and bool(sc.get("greeting")),
      "score=%s decision=%s" % (sc.get("score"), sc.get("decision")))
s, d2 = req("/api/ai/score", "POST", {
    "job_key": "项目社工", "name": "李四",
    "profile": {"education": "初中", "years_exp": 12, "age": 45, "salary_expect": "20K",
                "skills": "", "activity": ""}})
check("AI 评分 - 低分被 skip", d2["data"]["score"] < sc["score"] and
      d2["data"]["decision"] in ("review", "skip"),
      "score=%s" % d2["data"]["score"])

s, d = req("/api/ai/reply", "POST", {
    "job_key": "项目社工", "name": "杨智源", "incoming": "请问薪资多少？", "history": []})
r = d.get("data", {})
check("自动回复 - 薪资问题", d.get("success") and r.get("reply") and
      r.get("hit", 0) > 0, "mode=%s reply=%s" % (r.get("mode"), (r.get("reply") or "")[:40]))

s, d = req("/api/ai/reply", "POST", {
    "job_key": "项目社工", "name": "钱晓旺", "incoming": "我电话13812345678，微信 hr_test_2026",
    "history": []})
r = d.get("data", {})
check("收到联系方式即停回复", r.get("stop") is True and len(r.get("contacts", [])) >= 2,
      "contacts=%s" % r.get("contacts"))

s, d = req("/api/ai/contacts")
check("联系方式已入库", d.get("data", {}).get("count", 0) >= 2)
s, csvbytes = req("/api/ai/contacts/export", raw=True)
check("导出 CSV 带 BOM", s == 200 and csvbytes.startswith(b"\xef\xbb\xbf") and
      b"\xe7\x94\xb5\xe8\xaf\x9d" in csvbytes)

s, d = req("/api/ai/followup", "POST", {"job_key": "项目社工", "last_ts": "2026-11-07 10:00:00"})
check("追问时机接口", d.get("success") and "should_followup" in d.get("data", {}))

s, d = req("/api/ai/run", "POST", {"action": "start", "job_key": "项目社工"})
check("开始运行", d.get("data", {}).get("running") is True)
s, d = req("/api/ai/log", "POST", {"level": "info", "message": "[内网] 获取 15 个候选人",
                                   "job_key": "项目社工"})
s, d = req("/api/ai/logs?since_id=0&limit=50")
check("运行日志可查询", len(d.get("data", {}).get("logs", [])) > 0)
s, d = req("/api/ai/run", "POST", {"action": "stop"})
check("停止运行", d.get("data", {}).get("running") is False)

s, d = req("/api/ai/interview", "POST", {"job_key": "项目社工", "name": "杨智源",
                                         "action": "invite", "detail": "下周二上午"})
s, d = req("/api/ai/interviews")
check("面试邀约记录", len(d.get("data", {}).get("rows", [])) >= 1)

s, d = req("/api/ai/knowledge/delete", "POST", {"id": 1})
check("删除知识库", d.get("success"))
s, d = req("/api/ai/config/delete", "POST", {"job_key": "项目社工"})
check("删除岗位配置", d.get("success"))

print("\n===== 结果：%d 通过 / %d 失败 =====" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败项：" + ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
