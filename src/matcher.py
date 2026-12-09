# -*- coding: utf-8 -*-
"""规则 + LLM 混合匹配评分"""
import ai_client


# 学历高低顺序（与人才库/岗位管理的学历选项保持一致）
EDU_ORDER = {
    "未知": 0, "其他": 0, "初中": 1, "中专": 2, "高中": 3,
    "大专": 4, "本科": 5, "硕士": 6, "博士": 7,
}


def _edu_score(cand_edu, job_edu):
    if not job_edu or job_edu == "未知":
        return 8  # 岗位无要求给中上分
    c = EDU_ORDER.get(cand_edu or "未知", 0)
    j = EDU_ORDER.get(job_edu or "未知", 0)
    if c >= j:
        return 10
    if c == j - 1:
        return 5
    return 1


def _exp_score(cand_years, job_exp_text):
    if not job_exp_text:
        return 12
    import re
    m = re.findall(r"(\d+)", str(job_exp_text))
    if not m:
        return 12
    low = int(m[0])
    y = cand_years or 0
    if y >= low:
        return 15
    if y >= low - 1:
        return 9
    return 3


def _skill_score(cand_skills, job_skills):
    if not job_skills:
        return 20
    cs = {s.strip().lower() for s in (cand_skills or "").replace("，", ",").split(",") if s.strip()}
    js = [s.strip().lower() for s in (job_skills or "").replace("，", ",").split(",") if s.strip()]
    if not js:
        return 20
    hit = sum(1 for s in js if any(s in c or c in s for c in cs))
    ratio = hit / len(js)
    return int(25 * min(1.0, ratio + 0.2))


def _city_score(cand_loc, job_city):
    if not job_city:
        return 8
    if cand_loc and job_city in cand_loc:
        return 10
    if cand_loc and cand_loc in job_city:
        return 10
    return 4


def rule_score(candidate, job):
    """纯规则打分（无网络/无 Key 时的兜底）"""
    s = 0
    s += _edu_score(candidate.get("education"), job.get("education"))
    s += _exp_score(candidate.get("years_exp"), job.get("experience"))
    s += _skill_score(candidate.get("skills"), job.get("skills"))
    # 岗位经验：意向岗位与岗位名相似
    ij = (candidate.get("intended_job") or "")
    jt = (job.get("title") or "")
    if ij and jt and (ij in jt or jt in ij):
        s += 13
    else:
        s += 6
    s += _city_score(candidate.get("location"), job.get("city"))
    s += 16  # 职责契合与综合分给基准分
    return min(100, s)


def _fmt_job(job):
    notes = job.get("notes") or ""
    notes_line = f"\n其他要求:{notes}" if notes else ""
    profile = job.get("talent_profile") or ""
    profile_line = f"\nAI人才画像（历史沉淀的匹配参考，优先级高于主观印象）:{profile}" if profile else ""
    return (f"岗位名称:{job.get('title')}\n部门:{job.get('department')}\n薪资:{job.get('salary_budget')}\n"
            f"职责:{job.get('responsibility')}\n要求:{job.get('requirement')}\n"
            f"学历:{job.get('education')} 经验:{job.get('experience')} 技能:{job.get('skills')} 城市:{job.get('city')}"
            f"{notes_line}{profile_line}")


def _fmt_cand(c):
    return (f"姓名:{c.get('name')} 性别:{c.get('gender')} 学历:{c.get('education')} 院校:{c.get('school')}\n"
            f"年限:{c.get('years_exp')} 现居:{c.get('location')} 英语:{c.get('english_level')}\n"
            f"技能:{c.get('skills')} 期望薪资:{c.get('salary_expect')} 意向:{c.get('intended_job')}")


def match(cfg, candidate, job, use_ai=True):
    """混合匹配：先规则分，再用 LLM 综合；AI 失败则回退纯规则"""
    rs = rule_score(candidate, job)
    result_band = "强烈推荐" if rs >= int(cfg.get("threshold_strong", 85)) else \
                  "建议沟通" if rs >= int(cfg.get("threshold_normal", 60)) else "暂不推荐"

    if not use_ai or cfg.get("ai_enabled") != "1":
        return {
            "score": rs, "result": result_band,
            "analysis": {"advantages": [], "risks": [], "missing": [],
                         "action": "（本地规则评分，未启用 AI 综合评估）"},
            "rule_score": rs, "ai_used": False,
        }
    try:
        prompt = ai_client.MATCH_PROMPT.replace("{rule_score}", str(rs))
        # MATCH_PROMPT 内含 {job} {candidate} 占位
        prompt = prompt.replace("{job}", _fmt_job(job)).replace("{candidate}", _fmt_cand(candidate))
        data = ai_client.chat_json(cfg, "你是一名资深招聘专家。", prompt)
        score = data.get("score")
        if not isinstance(score, int):
            score = rs
        return {
            "score": max(0, min(100, score)),
            "result": data.get("result") or result_band,
            "analysis": {
                "advantages": data.get("advantages") or [],
                "risks": data.get("risks") or [],
                "missing": data.get("missing") or [],
                "action": data.get("action") or "",
            },
            "rule_score": rs, "ai_used": True,
        }
    except ai_client.AIError:
        return {
            "score": rs, "result": result_band,
            "analysis": {"advantages": [], "risks": [], "missing": [],
                         "action": "（AI 调用失败，已用本地规则评分）"},
            "rule_score": rs, "ai_used": False,
        }


# ---------- 意向岗位确认（AI 解析时结合岗位库） ----------

# 常见岗位同义词/技能词映射（本地兜底用）
INTENT_SYNONYMS = {
    "程序员": ["计算机", "编程", "开发", "软件", "代码", "java", "python", "c++", "前端", "后端", "测试", "数据库"],
    "软件工程师": ["计算机", "编程", "开发", "软件", "代码", "java", "python", "c++", "测试"],
    "电气工程师": ["电气", "电路", "plc", "弱电", "强电", "电机", "继保"],
    "机械工程师": ["机械", "结构", "solidworks", "ug", "cad", "制图", "工艺"],
    "结构工程师": ["结构", "力学", "cad", "建模", "机械"],
    "品质工程师": ["品质", "质检", "质量", "qe", "qc", "sqe", "ipqc"],
    "采购": ["采购", "供应商", "sourcing", "询价"],
    "销售": ["销售", "业务", "客户", "市场", "营销"],
    "会计": ["会计", "财务", "记账", "总账", "出纳", "税务"],
    "出纳": ["出纳", "现金", "银行"],
    "人事": ["人事", "招聘", "hr", "人力资源", "考勤", "薪酬", "绩效"],
    "行政": ["行政", "后勤", "前台", "办公", "固定资产"],
    "文员": ["文员", "办公", "文档", "资料", "erp", "打字"],
    "仓管": ["仓管", "仓库", "物流", "erp", "盘点"],
    "焊工": ["焊", "焊接", "氩弧", "二保焊"],
    "电工": ["电工", "电路", "维修", "接线", "低压"],
    "数控": ["数控", "cnc", "加工中心", "车床", "铣床", "编程"],
    "普工": ["普工", "操作工", "车间", "产线", "组装"],
    "生产主管": ["生产", "车间", "管理", "计划", "排产"],
    "测试工程师": ["测试", "质检", "qc", "用例", "自动化测试"],
}

# 岗位名关键词 → 候选人技能/经历提示词（规则兜底，用于岗位库内匹配）
TITLE_TECH_HINTS = {
    "软件": ["python", "java", "c++", "sql", "开发", "编程", "前端", "后端", "算法",
             "代码", "测试", "数据库", "js", "html", "git", "linux", "数据分析"],
    "程序员": ["python", "java", "c++", "sql", "开发", "编程", "前端", "后端", "算法",
               "代码", "测试", "数据库", "js", "html"],
    "开发": ["python", "java", "c++", "sql", "编程", "前端", "后端", "算法", "代码",
             "js", "html", "git"],
    "硬件": ["电路", "pcb", "硬件", "模电", "数电", "嵌入式", "原理图", "layout"],
    "电子": ["电路", "pcb", "电子", "模电", "数电", "嵌入式", "单片机"],
    "电气": ["电气", "电路", "plc", "弱电", "强电", "电机", "继保", "接线"],
    "机械": ["机械", "结构", "solidworks", "ug", "cad", "制图", "工艺", "钳工"],
    "结构": ["结构", "力学", "cad", "建模", "机械", "solidworks"],
    "品质": ["品质", "质检", "质量", "qe", "qc", "sqe", "ipqc", "来料", "出货"],
    "质量": ["品质", "质检", "质量", "qe", "qc", "sqe", "ipqc"],
    "测试": ["测试", "用例", "qc", "自动化测试", "功能测试", "bug"],
    "采购": ["采购", "供应商", "sourcing", "询价", "物流"],
    "销售": ["销售", "业务", "客户", "市场", "营销", "跟单"],
    "客服": ["客服", "售后", "接待", "打字", "办公软件"],
    "财务": ["会计", "财务", "记账", "总账", "出纳", "税务", "报税"],
    "人事": ["人事", "招聘", "hr", "人力资源", "考勤", "薪酬", "绩效", "入职"],
    "行政": ["行政", "后勤", "前台", "办公", "固定资产", "采购"],
    "文员": ["文员", "办公", "文档", "资料", "erp", "打字", "office"],
    "仓管": ["仓管", "仓库", "物流", "erp", "盘点", "出入库"],
    "数控": ["数控", "cnc", "加工中心", "车床", "铣床", "编程", "操机"],
    "电工": ["电工", "电路", "维修", "接线", "低压", "电表"],
    "焊工": ["焊", "焊接", "氩弧", "二保焊", "气割"],
}


def suggest_intended_job(cfg, text, fields, jobs):
    """结合岗位库确认候选人的意向岗位。
    优先级：解析出的意向 → AI 结合岗位库确认 → 本地规则兜底。
    返回 (岗位名或 None, 来源描述)。来源描述用于前端提示。
    """
    titles = [j["title"] for j in jobs if (j.get("title") or "").strip()]
    if not titles:
        return None, ""
    stated = (fields.get("intended_job") or "").strip()

    # 1) 解析出的意向岗位本身已命中岗位库 → 直接确认
    if stated and stated != "未知":
        for t in titles:
            if stated == t or stated in t or t in stated:
                return t, "library"

    # 2) AI 结合岗位库确认
    ai_pick = None
    if cfg.get("ai_enabled") == "1" and (cfg.get("deepseek_api_key") or "").strip():
        try:
            job_list = "、".join(titles[:50])
            user = ("岗位库：" + job_list + "\n\n候选人信息：\n" +
                    (text or "")[:3000])
            data = ai_client.chat_json(cfg, ai_client.INTENDED_JOB_PROMPT, user)
            pick = (data.get("intended_job") or "").strip()
            if pick and pick != "未知":
                for t in titles:
                    if pick == t or pick in t or t in pick:
                        return t, "library"
                ai_pick = pick  # AI 给的新岗位名，仅作保底
        except ai_client.AIError:
            pass

    # 3) 本地规则：标题/词干/技能/备注关键词命中
    t = (text or "") + " " + (fields.get("skills") or "")
    best, best_score = None, 0
    for job in jobs:
        title = (job.get("title") or "").strip()
        if not title:
            continue
        score = 0
        if title in t:
            score += 6
        stem = title
        for suf in ("工程师", "专员", "主管", "经理", "助理", "员", "师"):
            if stem.endswith(suf) and len(stem) > len(suf):
                stem = stem[:-len(suf)]
                break
        if len(stem) >= 2 and stem in t:
            score += 4
        # 同义词/技能词
        syns = INTENT_SYNONYMS.get(title) or []
        for w in syns:
            if w.lower() in t.lower():
                score += 2
                break
        # 岗位技能词与候选人技能交集
        js = [s.strip().lower() for s in (job.get("skills") or "").replace("，", ",").split(",") if s.strip()]
        cs = [s.strip().lower() for s in (fields.get("skills") or "").replace("，", ",").split(",") if s.strip()]
        for s in js:
            if any(s in c or c in s for c in cs):
                score += 2
                break
        # 岗位名关键词 → 候选人技能/经历提示词（如 Python 技能命中「软件」类岗位）
        t_low = t.lower()
        for kw, hints in TITLE_TECH_HINTS.items():
            if kw in title and not any(h in t_low for h in hints):
                continue
            if kw in title:
                score += 3
                break
        # 备注（其他要求）关键词
        jn = (job.get("notes") or "")
        for s in (x.strip() for x in jn.replace("，", ",").split(",") if x.strip()):
            if len(s) >= 2 and s in t:
                score += 1
                break
        if score > best_score:
            best_score, best = score, title

    if best and best_score >= 3:
        return best, "library"
    # 4) 保底：优先 AI 给的新岗位名，其次原解析的意向岗位
    if ai_pick:
        return ai_pick, "ai"
    return (stated if stated and stated != "未知" else None), ""
