# -*- coding: utf-8 -*-
"""V5.3 BOSS 候选人筛选：硬规则 + 规则评分 + AI 复核 + 话术草稿"""
import json
import re

import ai_client
import matcher

EDU_LEVEL = {"未知": 0, "其他": 0, "初中": 1, "中专": 2, "高中": 3,
             "大专": 4, "本科": 5, "硕士": 6, "博士": 7}
EDU_ALIAS = {"专科": "大专", "研究生": "硕士", "MBA": "硕士", "EMBA": "硕士"}

GREET_THRESHOLD = 80
REVIEW_THRESHOLD = 65


def _txt(v):
    return str(v or "").strip()


def _int(v):
    m = re.search(r"\d+", str(v or ""))
    return int(m.group(0)) if m else None


def norm_edu(v):
    s = _txt(v)
    return EDU_ALIAS.get(s, s)


def edu_level(v):
    return EDU_LEVEL.get(norm_edu(v), 0)


def years_of(c):
    y = c.get("years_exp")
    if y not in (None, ""):
        try:
            return int(float(y))
        except Exception:
            pass
    text = _txt(c.get("resume_text"))
    m = re.search(r"(\d{1,2})\s*年(?:以上)?(?:工作|相关)?经验", text)
    return int(m.group(1)) if m else None


def salary_range(v):
    s = _txt(v).replace(" ", "").upper()
    if not s:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-~—至]\s*(\d+(?:\.\d+)?)\s*[Kk千]", s)
    if m:
        return float(m.group(1)), float(m.group(2))
    m = re.search(r"(\d+(?:\.\d+)?)\s*[Kk千]", s)
    if m:
        return float(m.group(1)), float(m.group(1))
    return None


def _job_min_years(job):
    m = re.findall(r"(\d+)", str(job.get("experience") or ""))
    return int(m[0]) if m else None


def _active_ok(c, required):
    req = _txt(required)
    if not req:
        return True, ""
    act = _txt(c.get("active_status"))
    if not act:
        return True, "活跃度未知，未参与硬筛"
    if req in act:
        return True, ""
    # “本周活跃/今日活跃/在线”宽松判断
    if ("本周" in req or "近期" in req) and ("今" in act or "周" in act or "在线" in act or "小时" in act or "天" in act):
        return True, ""
    if "在线" in req and ("在线" in act or "刚刚" in act):
        return True, ""
    return False, "活跃度不匹配（%s）" % act


def _keyword_hit(c, keyword):
    kw = _txt(keyword)
    if not kw:
        return True, ""
    hay = " ".join([
        _txt(c.get("name")), _txt(c.get("tags")), _txt(c.get("resume_text")),
        _txt(c.get("school")), _txt(c.get("city")),
    ]).lower()
    parts = [p.strip().lower() for p in re.split(r"[,，;；\s]+", kw) if p.strip()]
    if not parts:
        return True, ""
    if not hay.strip():
        return True, "暂无可检索文本，关键词未参与硬筛"
    hit = [p for p in parts if p in hay]
    return (bool(hit), "命中关键词：%s" % "、".join(hit) if hit else "未命中关键词：%s" % kw)


def hard_filter(job, cand, filters):
    """返回 (passed, checks, warnings)。只对确定不匹配的硬条件判失败。"""
    f = filters or {}
    checks, warnings = [], []
    failed = False

    # 学历：任务里的「学历硬筛」优先；留空则按岗位学历
    req_edu = norm_edu(f.get("education")) or norm_edu(job.get("education"))
    c_edu = norm_edu(cand.get("education"))
    if req_edu and req_edu not in ("不限", "未知"):
        if not c_edu or c_edu == "未知":
            warnings.append("候选人学历未知，未参与硬筛")
            checks.append({"name": "学历", "ok": True, "detail": "学历未知"})
        elif edu_level(c_edu) < edu_level(req_edu):
            failed = True
            checks.append({"name": "学历", "ok": False, "detail": "%s < 要求 %s" % (c_edu, req_edu)})
        else:
            checks.append({"name": "学历", "ok": True, "detail": "%s ≥ %s" % (c_edu, req_edu)})
    else:
        checks.append({"name": "学历", "ok": True, "detail": "不限学历"})

    # 年龄
    amin, amax = _int(f.get("age_min")), _int(f.get("age_max"))
    age = _int(cand.get("age"))
    if amin or amax:
        if age is None:
            warnings.append("候选人年龄未知，未参与硬筛")
            checks.append({"name": "年龄", "ok": True, "detail": "年龄未知"})
        elif (amin and age < amin) or (amax and age > amax):
            failed = True
            checks.append({"name": "年龄", "ok": False,
                           "detail": "%s 岁不在 %s-%s" % (age, amin or "-", amax or "-")})
        else:
            checks.append({"name": "年龄", "ok": True, "detail": "%s 岁" % age})

    # 经验
    min_years = _int(f.get("years_min")) or _job_min_years(job)
    years = years_of(cand)
    if min_years:
        if years is None:
            warnings.append("候选人经验未知，未参与硬筛")
            checks.append({"name": "经验", "ok": True, "detail": "经验未知"})
        elif years < min_years:
            failed = True
            checks.append({"name": "经验", "ok": False, "detail": "%s 年 < %s 年" % (years, min_years)})
        else:
            checks.append({"name": "经验", "ok": True, "detail": "%s 年 ≥ %s 年" % (years, min_years)})

    # 城市
    jc, cc = _txt(job.get("city")), _txt(cand.get("city"))
    if jc and cc:
        ok = jc in cc or cc in jc
        if not ok and _txt(f.get("city_strict")) in ("1", "true", "True"):
            failed = True
        checks.append({"name": "城市", "ok": ok or _txt(f.get("city_strict")) not in ("1", "true", "True"),
                       "detail": "%s / 岗位 %s" % (cc, jc)})

    # 活跃度
    if f.get("active"):
        ok, detail = _active_ok(cand, f.get("active"))
        if not ok:
            failed = True
        checks.append({"name": "活跃度", "ok": ok, "detail": detail or "符合"})

    # 关键词
    if f.get("keyword"):
        ok, detail = _keyword_hit(cand, f.get("keyword"))
        if not ok:
            failed = True
        checks.append({"name": "关键词", "ok": ok, "detail": detail})

    # 简历通过（不直接判失败，转 review）
    if str(f.get("resume_pass") or "") in ("1", "true", "True"):
        ok = bool(cand.get("resume_pass"))
        checks.append({"name": "简历通过", "ok": ok, "detail": "已通过" if ok else "尚未确认简历通过"})
        if not ok:
            warnings.append("要求简历通过后才打招呼，当前未确认")

    # 黑名单由调用方处理
    return (not failed), checks, warnings


def _skill_score(job, c):
    js = [s.strip().lower() for s in _txt(job.get("skills")).replace("，", ",").split(",") if s.strip()]
    hay = " ".join([_txt(c.get("tags")), _txt(c.get("resume_text")), _txt(c.get("school"))]).lower()
    if not js:
        return 18, []
    if not hay.strip():
        return 10, []
    hit = [s for s in js if s in hay]
    ratio = len(hit) / float(len(js))
    return int(round(30 * min(1.0, ratio + 0.15))), hit


def _salary_score(job, c):
    jr = salary_range(job.get("salary_budget"))
    cr = salary_range(c.get("salary"))
    if not jr or not cr:
        return 6
    # 候选人期望下限在岗位预算内视为匹配
    if cr[0] <= jr[1] and cr[1] >= jr[0]:
        return 10
    if cr[0] <= jr[1] * 1.2:
        return 6
    return 2


def rule_score(job, c, filters=None):
    """BOSS 专用规则分（0-100），用于无 AI/成本控制时的兜底。"""
    edu = 8
    f = filters or {}
    je = norm_edu(f.get("education")) or norm_edu(job.get("education"))
    ce = norm_edu(c.get("education"))
    if je and je not in ("不限", "未知") and ce and ce != "未知":
        diff = edu_level(ce) - edu_level(je)
        edu = 15 if diff >= 0 else (10 if diff == -1 else 3)
    elif not je or je in ("不限", "未知"):
        edu = 12

    min_years = _job_min_years(job)
    years = years_of(c)
    if not min_years:
        exp = 15
    elif years is None:
        exp = 10
    elif years >= min_years:
        exp = 20
    elif years >= min_years - 1:
        exp = 12
    else:
        exp = 4

    skills, hits = _skill_score(job, c)

    jc, cc = _txt(job.get("city")), _txt(c.get("city"))
    city = 10 if (not jc or not cc or jc in cc or cc in jc) else 4

    salary = _salary_score(job, c)

    age = 6
    # 年龄只做轻微加权，硬条件由 filters 控制
    a = _int(c.get("age"))
    if a and 22 <= a <= 45:
        age = 10
    elif a:
        age = 5

    active = 3
    act = _txt(c.get("active_status"))
    if any(k in act for k in ("在线", "刚刚", "今日", "本周", "小时")):
        active = 5

    resume = 5 if _txt(c.get("resume_text")) else 2

    total = edu + exp + skills + city + salary + age + active + resume
    breakdown = {
        "学历": edu, "经验": exp, "技能": skills, "城市": city,
        "薪资": salary, "年龄": age, "活跃": active, "简历完整度": resume,
    }
    return max(0, min(100, int(round(total)))), breakdown, hits


def _fmt_candidate(c):
    return "\n".join([
        "姓名:%s 年龄:%s 性别:%s 学历:%s 院校:%s" % (
            c.get("name"), c.get("age"), c.get("gender"), c.get("education"), c.get("school")),
        "年限:%s 城市:%s 期望薪资:%s 活跃:%s" % (
            c.get("years_exp") or years_of(c), c.get("city"), c.get("salary"), c.get("active_status")),
        "标签:%s" % c.get("tags"),
        "简历:%s" % _txt(c.get("resume_text"))[:3000],
    ])


def _fmt_job(job):
    return "\n".join([
        "岗位:%s 部门:%s 城市:%s 薪资:%s" % (job.get("title"), job.get("department"), job.get("city"), job.get("salary_budget")),
        "学历:%s 经验:%s 技能:%s" % (job.get("education"), job.get("experience"), job.get("skills")),
        "职责:%s" % _txt(job.get("responsibility"))[:1200],
        "要求:%s" % _txt(job.get("requirement"))[:1200],
        "其他要求:%s" % _txt(job.get("notes"))[:800],
        "AI人才画像:%s" % _txt(job.get("talent_profile"))[:1200],
    ])


def _fallback_greeting(job, c, template=""):
    title = _txt(job.get("title")) or "该岗位"
    name = _txt(c.get("name"))
    years = years_of(c)
    tags = _txt(c.get("tags"))
    skill = ""
    if tags:
        skill = re.split(r"[,，;；\s]+", tags)[0]
    if template:
        s = template
        s = s.replace("{name}", name).replace("{job}", title)
        s = s.replace("{city}", _txt(c.get("city"))).replace("{years}", str(years or ""))
        s = s.replace("{skills}", tags).replace("{skill}", skill)
        s = s.replace("{company}", "")
    else:
        parts = []
        if years:
            parts.append("您有 %s 年相关经验" % years)
        if skill:
            parts.append("做过 %s" % skill)
        mid = "，".join(parts) if parts else "您的经历"
        s = "您好，看到%s，和我们「%s」岗位比较匹配。方便了解一下您现在是否看机会吗？" % (mid, title)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:120]


FORBIDDEN = ["包过", "保offer", "保证入职", "保证面试", "薪资可谈", "随时面试", "一定录用"]


def clean_greeting(text, job, c, template=""):
    s = re.sub(r"\s+", " ", _txt(text)).strip()
    if len(s) < 12 or len(s) > 140:
        s = _fallback_greeting(job, c, template)
    for w in FORBIDDEN:
        if w in s:
            s = _fallback_greeting(job, c, template)
            break
    return s


def ai_screen(cfg, job, c, filters):
    """调用 DeepSeek 复核；失败返回 None。"""
    prompt = ai_client.BOSS_SCREEN_PROMPT
    prompt = prompt.replace("{job}", _fmt_job(job))
    prompt = prompt.replace("{candidate}", _fmt_candidate(c))
    prompt = prompt.replace("{filters}", json.dumps(filters or {}, ensure_ascii=False))
    data = ai_client.chat_json(cfg, "你是一名严谨的招聘筛选助手。", prompt)
    return data


def screen(cfg, job, cand, filters=None, use_ai=True, template=""):
    """返回筛选结果 dict。不发送任何消息，只产出评分/结论/话术草稿。"""
    filters = filters or {}
    passed, checks, warnings = hard_filter(job, cand, filters)
    rs, breakdown, hits = rule_score(job, cand, filters)

    result = {
        "score": rs,
        "decision": "skip",
        "confidence": 0.6,
        "matched": [],
        "risks": [],
        "greeting": "",
        "reasons": {
            "hard": checks,
            "warnings": warnings,
            "breakdown": breakdown,
            "skill_hits": hits,
            "llm": None,
            "filters": filters,
        },
    }
    if not passed:
        result["risks"] = [c["detail"] for c in checks if not c["ok"]]
        result["decision"] = "skip"
        result["score"] = min(rs, 40)
        result["greeting"] = ""
        return result

    if use_ai and cfg.get("ai_enabled") == "1" and (cfg.get("deepseek_api_key") or "").strip() and rs >= 50:
        try:
            data = ai_screen(cfg, job, cand, filters)
            if isinstance(data, dict):
                sc = data.get("score")
                if isinstance(sc, (int, float)):
                    result["score"] = max(0, min(100, int(round(float(sc) * 0.6 + rs * 0.4))))
                dec = _txt(data.get("decision")).lower()
                if dec in ("greet", "review", "skip"):
                    result["decision"] = dec
                result["confidence"] = float(data.get("confidence") or 0.7)
                result["matched"] = data.get("matched") or []
                result["risks"] = data.get("risks") or []
                result["reasons"]["llm"] = data
                result["greeting"] = clean_greeting(data.get("greeting") or "", job, cand, template)
        except ai_client.AIError:
            pass

    # 规则兜底结论
    if not result["reasons"]["llm"]:
        if result["score"] >= GREET_THRESHOLD and not warnings:
            result["decision"] = "greet"
        elif result["score"] >= REVIEW_THRESHOLD or warnings:
            result["decision"] = "review"
        else:
            result["decision"] = "skip"
        result["matched"] = (["技能命中：" + "、".join(hits)] if hits else []) + \
                            (["活跃：" + _txt(cand.get("active_status"))] if cand.get("active_status") else [])
        result["risks"] = list(warnings)

    # 简历通过是 review 闸门：不直接拒，但不自动 greet
    if str(filters.get("resume_pass") or "") in ("1", "true", "True") and not cand.get("resume_pass"):
        if result["decision"] == "greet":
            result["decision"] = "review"

    if result["decision"] != "skip" and not result["greeting"]:
        result["greeting"] = _fallback_greeting(job, cand, template)
    if result["decision"] == "skip":
        result["greeting"] = ""

    return result
