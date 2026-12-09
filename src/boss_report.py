# -*- coding: utf-8 -*-
"""V5.3 BOSS 运行报告"""
import json


def _f(v):
    return "" if v is None else str(v)


def build_report(run, task, candidates, events):
    total = len(candidates)
    by_dec = {"greet": 0, "review": 0, "skip": 0}
    imported = 0
    contacted = 0
    pending = 0
    for c in candidates:
        d = c.get("decision") or "skip"
        by_dec[d] = by_dec.get(d, 0) + 1
        if c.get("status") == "imported":
            imported += 1
        if c.get("status") == "contacted":
            contacted += 1
        if c.get("status") == "pending_reply":
            pending += 1
    risks = [e for e in events if (e.get("level") or "") in ("warn", "error")]
    filters = {}
    try:
        filters = json.loads(task.get("filters_json") or "{}")
    except Exception:
        pass

    lines = []
    lines.append("# BOSS 推荐牛人运行报告")
    lines.append("")
    lines.append("- 任务：%s" % _f(task.get("name")))
    lines.append("- 岗位：%s" % _f(task.get("job_title")))
    mode = _f(task.get("mode") or "lite")
    mode_label = "Standard 增强" if mode == "standard" else "Lite 只读"
    lines.append("- 模式：%s" % mode_label)
    lines.append("- 开始：%s" % _f(run.get("started_at") if run else ""))
    lines.append("- 状态：%s" % _f(run.get("status") if run else "running"))
    lines.append("")
    lines.append("## 本次结果")
    lines.append("")
    lines.append("| 指标 | 数量 |")
    lines.append("|---|---|")
    lines.append("| 采集候选人 | %d |" % total)
    lines.append("| 推荐 | %d |" % by_dec.get("greet", 0))
    lines.append("| 待确认 | %d |" % by_dec.get("review", 0))
    lines.append("| 不推荐 | %d |" % max(0, by_dec.get("skip", 0) - contacted - pending))
    lines.append("| 已看简历 | %d |" % len([c for c in candidates if c.get("resume_text")]))
    lines.append("| 待回复 | %d |" % pending)
    lines.append("| 已沟通 | %d |" % contacted)
    lines.append("| 已导入在途候选人 | %d |" % imported)
    lines.append("")
    if filters:
        lines.append("## 筛选条件")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(filters, ensure_ascii=False, indent=2))
        lines.append("```")
        lines.append("")
    lines.append("## 候选人明细")
    lines.append("")
    lines.append("| 姓名 | 年龄 | 学历 | 年限 | 城市 | 匹配分 | 结论 | 理由 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for c in candidates[:100]:
        reasons = {}
        try:
            reasons = json.loads(c.get("reason_json") or "{}")
        except Exception:
            pass
        risk = "；".join((reasons.get("warnings") or [])[:2])
        if not risk and reasons.get("llm"):
            risk = "；".join((reasons["llm"].get("risks") or [])[:2])
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            _f(c.get("name")), _f(c.get("age")), _f(c.get("education")),
            _f(c.get("years_exp")), _f(c.get("city")), _f(c.get("match_score")),
            _f(c.get("decision")), risk.replace("|", "/")[:80]))
    lines.append("")
    if risks:
        lines.append("## 风险 / 异常")
        lines.append("")
        for e in risks[:20]:
            lines.append("- [%s] %s" % (_f(e.get("level")), _f(e.get("message"))))
        lines.append("")
    lines.append("## 下一步")
    lines.append("")
    lines.append("- 本版本不会自动点“打招呼”，也不会发送任何消息；请人工复核“推荐 / 待确认”名单。")
    lines.append("- Standard 模式的“看简历”只在前台受控打开，单次最多 3 份、每天最多 10 份。")
    lines.append("- 若页面结构或 BOSS 提示异常，请立即停止任务并检查登录态。")
    return "\n".join(lines)


def summary(run, task, candidates, events):
    by_dec = {"greet": 0, "review": 0, "skip": 0}
    contacted = 0
    pending = 0
    for c in candidates:
        d = c.get("decision") or "skip"
        by_dec[d] = by_dec.get(d, 0) + 1
        if c.get("status") == "contacted":
            contacted += 1
        if c.get("status") == "pending_reply":
            pending += 1
    return {
        "task_id": task.get("id") if task else None,
        "run_id": run.get("id") if run else None,
        "total": len(candidates),
        "greet": by_dec.get("greet", 0),
        "review": by_dec.get("review", 0),
        "skip": max(0, by_dec.get("skip", 0) - contacted - pending),
        "recommended": by_dec.get("greet", 0),
        "resume_opened": len([c for c in candidates if c.get("resume_text")]),
        "contacted": contacted,
        "pending_reply": pending,
        "imported": len([c for c in candidates if c.get("status") == "imported"]),
        "risk_events": len([e for e in events if (e.get("level") or "") in ("warn", "error")]),
    }
