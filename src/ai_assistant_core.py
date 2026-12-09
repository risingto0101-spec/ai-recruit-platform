# -*- coding: utf-8 -*-
"""AI 招聘助手 V7.3 —— 核心纯函数层。

设计约束（对应 Win7 / 低内存目标机）：
  * 只用 Python 3.8 标准库，不引入 numpy / pandas / 向量库等重依赖；
  * 本模块不做文件读写、不连数据库、不发网络请求、不读全局状态；
  * 所有判定都是确定性纯函数，可用 unittest 独立验证（见 tests/test_v73.py）。

功能对应参考视频：联系方式提取、知识库切块与检索、AI 智能评分、
追问时机、回复护栏、无 Key 时的本地话术降级、系统提示词组装。
"""
import re
from datetime import datetime, timedelta

# ---------------------------------------------------------------------------
# 一、联系方式提取（视频：候选人发来的联系方式 → 导出 CSV）
# ---------------------------------------------------------------------------
_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
_WECHAT_RE = re.compile(
    r"(?:微信|微信号|weixin|wechat|vx|v信|加微|加v)\s*(?:号)?\s*[:：是为]?\s*"
    r"([A-Za-z][A-Za-z0-9_-]{4,19})", re.I)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

CONTACT_KIND_CN = {"phone": "电话", "wechat": "微信", "email": "邮箱", "resume": "简历"}


def extract_contacts(text):
    """从文本中确定性提取联系方式，返回 [{'kind','value'}]，去重且保序。"""
    if not text:
        return []
    text = str(text)
    out, seen = [], set()
    for kind, pattern, group in (
        ("phone", _PHONE_RE, 1),
        ("wechat", _WECHAT_RE, 1),
        ("email", _EMAIL_RE, 0),
    ):
        for m in pattern.finditer(text):
            value = (m.group(group) or "").strip()
            key = (kind, value)
            if not value or key in seen:
                continue
            seen.add(key)
            out.append({"kind": kind, "value": value})
    return out


def redact_contacts(text):
    """把文本里的联系方式替换为 [已隐藏]，用于回复护栏兜底。"""
    if not text:
        return "" if text is None else text
    text = str(text)
    text = _PHONE_RE.sub("[已隐藏]", text)
    text = _EMAIL_RE.sub("[已隐藏]", text)
    text = _WECHAT_RE.sub(
        lambda m: m.group(0).replace(m.group(1), "[已隐藏]"), text)
    return text


# ---------------------------------------------------------------------------
# 二、知识库切块与检索（视频：上传 txt/pdf/docx → 自动切分 4 块）
# ---------------------------------------------------------------------------
def split_chunks(text, max_chars=360, overlap=48):
    """按句边界把长文本切成不超过 max_chars 的块，相邻块保留 overlap 字符重叠。

    纯函数：相同输入恒定输出；不修改入参。
    """
    if not text:
        return []
    text = re.sub(r"\r\n?", "\n", str(text)).strip()
    if not text:
        return []
    units = [u.strip() for u in re.split(r"(?<=[。！？\n；;])", text) if u.strip()]
    if not units:
        units = [text]
    max_chars = max(60, int(max_chars or 360))
    overlap = max(0, min(int(overlap or 0), max_chars // 2))

    chunks, start, guard = [], 0, 0
    while start < len(units) and guard < 10000:
        guard += 1
        cur, i = "", start
        while i < len(units) and len(cur) + len(units[i]) <= max_chars:
            cur += units[i]
            i += 1
        if not cur:
            # 单句超过上限：硬截断，剩余部分留在原位置继续下一轮
            cur = units[start][:max_chars]
            units[start] = units[start][max_chars:]
            i = start if units[start] else start + 1
        if cur.strip():
            chunks.append(cur.strip())
        if i >= len(units):
            break
        # 回退若干句形成重叠窗口，同时保证 start 严格前进（防死循环）
        used, j = 0, i - 1
        while j >= start and used < overlap:
            used += len(units[j])
            j -= 1
        start = max(j + 1, start + 1)
    # 去掉连续重复块（重叠窗口可能产生相同内容）
    out = []
    for c in chunks:
        if not out or c != out[-1]:
            out.append(c)
    return out


def _tokens(text):
    """中文二元组 + 英文/数字词，作为轻量检索特征。"""
    text = str(text or "").lower()
    tokens = []
    for seg in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(seg) == 1:
            tokens.append(seg)
        else:
            for i in range(len(seg) - 1):
                tokens.append(seg[i:i + 2])
    tokens.extend(re.findall(r"[a-z0-9]{2,}", text))
    return tokens


def keyword_score(query, chunk):
    """查询与知识块的确定性相关度得分（>=0）。"""
    q, c = _tokens(query), _tokens(chunk)
    if not q or not c:
        return 0
    freq = {}
    for t in c:
        freq[t] = freq.get(t, 0) + 1
    score = 0
    for t in set(q):
        if t in freq:
            score += 1 + min(freq[t] - 1, 2)
    return score


def retrieve(query, chunks, top_k=3, min_score=1):
    """检索最相关的知识块，返回 [{'text','score'}]，同分按原顺序。"""
    scored = []
    for idx, item in enumerate(chunks or []):
        text = item.get("text", "") if isinstance(item, dict) else str(item)
        score = keyword_score(query, text)
        if score >= min_score:
            scored.append((score, idx, text))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [{"text": t, "score": s} for s, _i, t in scored[:max(0, int(top_k or 3))]]


# ---------------------------------------------------------------------------
# 三、AI 智能评分（视频：78分 [skip] / 匹配阈值 60）
# ---------------------------------------------------------------------------
_EDU_RANK = {
    "博士": 6, "硕士": 5, "本科": 4, "大专": 3, "高中": 2,
    "中专": 2, "初中": 1, "其他": 1, "不限": 0, "未知": 0,
}


def education_rank(value):
    """学历文本 → 等级整数；无法识别返回 0。"""
    s = str(value or "")
    for key in sorted(_EDU_RANK, key=len, reverse=True):
        if key in s:
            return _EDU_RANK[key]
    return 0


def to_int(value, default=None):
    """从 '3K' / '3-10' / '20岁' 里取首个整数，取不到返回 default。"""
    if value is None:
        return default
    m = re.search(r"\d+", str(value))
    return int(m.group()) if m else default


def _split_skills(value):
    parts = re.split(r"[,，、;；/\s]+", str(value or ""))
    return [p.strip() for p in parts if len(p.strip()) >= 2]


def score_candidate(profile, req):
    """确定性规则评分：返回 score / decision / matched / risks / reason。

    profile: name, education, years_exp, age, salary_expect, skills, activity,
             gender, raw_text
    req:     education, exp_min, exp_max, age_min, age_max, salary_min,
             salary_max, skills, activity, gender, notes

    注意：gender 仅记录、不参与评分（与 V7.2 反歧视规则一致）。
    """
    profile = profile or {}
    req = req or {}
    score, matched, risks = 40, [], []

    # 学历
    need_edu = education_rank(req.get("education"))
    got_edu = education_rank(profile.get("education"))
    if need_edu > 0:
        if got_edu >= need_edu:
            score += 15
            matched.append("学历符合要求")
        elif got_edu == 0:
            risks.append("学历信息缺失，需人工确认")
        else:
            score -= 20
            risks.append("学历不符合要求（要求 %s，实际 %s）" % (
                req.get("education"), profile.get("education")))

    # 工作年限
    exp_min, exp_max = to_int(req.get("exp_min")), to_int(req.get("exp_max"))
    years = to_int(profile.get("years_exp"))
    if exp_min is not None or exp_max is not None:
        lo = exp_min if exp_min is not None else 0
        hi = exp_max if exp_max is not None else 99
        if lo > hi:
            lo, hi = hi, lo
        if years is None:
            risks.append("工作年限缺失，需人工确认")
        elif lo <= years <= hi:
            score += 15
            matched.append("工作年限符合要求")
        else:
            score -= 15
            risks.append("工作年限 %s 年不在要求区间 %s-%s 年" % (years, lo, hi))

    # 年龄
    age_min, age_max = to_int(req.get("age_min")), to_int(req.get("age_max"))
    age = to_int(profile.get("age"))
    if (age_min is not None or age_max is not None) and age is not None:
        lo = age_min if age_min is not None else 0
        hi = age_max if age_max is not None else 99
        if lo > hi:
            lo, hi = hi, lo
        if lo <= age <= hi:
            score += 10
            matched.append("年龄在要求区间")
        else:
            score -= 10
            risks.append("年龄 %s 岁不在要求区间 %s-%s 岁" % (age, lo, hi))

    # 期望薪资（单位 K/月）
    sal_min, sal_max = to_int(req.get("salary_min")), to_int(req.get("salary_max"))
    expect = to_int(profile.get("salary_expect"))
    if (sal_min is not None or sal_max is not None) and expect is not None:
        lo = sal_min if sal_min is not None else 0
        hi = sal_max if sal_max is not None else 999
        if lo > hi:
            lo, hi = hi, lo
        if lo <= expect <= hi:
            score += 10
            matched.append("期望薪资在预算内")
        else:
            score -= 8
            risks.append("期望薪资 %sK 超出预算 %s-%sK" % (expect, lo, hi))

    # 核心技能重合
    need_skills = _split_skills(req.get("skills"))
    if need_skills:
        haystack = "%s %s" % (profile.get("skills") or "", profile.get("raw_text") or "")
        hit = [s for s in need_skills if s in haystack]
        if hit:
            score += min(len(hit) * 4, 20)
            matched.append("命中核心技能：%s" % "、".join(hit[:4]))
        else:
            risks.append("未体现核心技能：%s" % "、".join(need_skills[:4]))

    # 活跃度
    activity_req = str(req.get("activity") or "").strip()
    if activity_req and activity_req not in ("不限", "全部"):
        if activity_req in str(profile.get("activity") or ""):
            score += 3
        else:
            score -= 5
            risks.append("活跃度与要求不符（要求 %s）" % activity_req)

    score = max(0, min(100, int(score)))
    decision = "greet" if score >= 60 else ("review" if score >= 40 else "skip")
    reason = "规则评分 %d 分，%s；%s" % (
        score, {"greet": "建议打招呼", "review": "需人工确认", "skip": "不建议"}[decision],
        "；".join(risks[:3]) if risks else "未发现明显不匹配项")
    return {"score": score, "decision": decision,
            "matched": matched, "risks": risks, "reason": reason}


def should_greet(score, threshold=60, enabled=True):
    """是否自动打招呼：评分达阈值且用户已开启 AI 评分。"""
    return bool(enabled) and int(score or 0) >= int(threshold or 60)


# ---------------------------------------------------------------------------
# 四、追问时机（视频：未回复时主动追问，默认 2 小时）
# ---------------------------------------------------------------------------
def should_followup(last_ts, hours=2, now=None):
    """最后一条候选人消息距今超过 hours 小时则需要追问。"""
    if not last_ts:
        return False
    raw = str(last_ts)[:19]
    try:
        moment = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        try:
            moment = datetime.fromisoformat(str(last_ts))
        except (ValueError, TypeError):
            return False
    now = now or datetime.now()
    try:
        gap = timedelta(hours=float(hours or 2))
    except (ValueError, TypeError):
        gap = timedelta(hours=2)
    return (now - moment) >= gap


# ---------------------------------------------------------------------------
# 五、回复护栏（视频推荐版「补充指令」的确定性实现）
# ---------------------------------------------------------------------------
_PROMISE_RE = re.compile(
    r"包过|保证入职|一定录用|100%|百分百|薪资可谈|绝对(能|会|可以)|承诺(转正|加薪|录用)")
_PROCESS_RE = re.compile(r"面试邀约|体检|入职流程|办理入职|offer|录用通知|发offer", re.I)
_PROCESS_ASK_RE = re.compile(r"面试|入职|offer|体检|流程|录用", re.I)


def guardrails(reply, cfg=None, recent_replies=None, incoming=""):
    """检查 AI 回复是否违反硬规则，返回 ok / violations / cleaned。

    护栏是「兜底」而非「替代」：即使模型忽略了提示词里的补充指令，
    这里也会确定性拦截承诺、直接发码、主动谈流程、开场重复、超长回复。
    """
    reply = str(reply or "")
    violations = []
    if _PROMISE_RE.search(reply):
        violations.append("含承诺类表述（不承诺）")
    if extract_contacts(reply):
        violations.append("回复中直接出现联系方式（不发票码）")
    if _PROCESS_RE.search(reply) and not _PROCESS_ASK_RE.search(str(incoming or "")):
        violations.append("未被问及却主动谈流程（不谈流程）")
    head = reply[:6]
    for prev in list(recent_replies or [])[-3:]:
        if prev and str(prev)[:6] == head:
            violations.append("与最近回复开场重复（不重复句式）")
            break
    if len(reply) > 200:
        violations.append("回复过长（短问短答）")
    cleaned = redact_contacts(reply)
    cleaned = _PROMISE_RE.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return {"ok": not violations, "violations": violations, "cleaned": cleaned}


# ---------------------------------------------------------------------------
# 六、无 Key 时的本地话术降级
# ---------------------------------------------------------------------------
_SHORT_WORDS = {
    "好的", "好", "谢谢", "感谢", "收到", "嗯", "嗯嗯", "ok", "okay",
    "好的谢谢", "知道了", "好的呢", "是的", "对", "好嘞",
}
_ACKS = ["好的，收到。", "嗯嗯，收到啦。", "好嘞，明白。",
         "收到，谢谢您。", "好的，那先这样。", "明白了，感谢。"]
_TOPIC_WORDS = {
    "薪资": ["薪资", "工资", "待遇", "多少钱", "月薪"],
    "学历": ["学历", "本科", "大专", "要求"],
    "时间": ["上班", "时间", "月休", "休息", "班时"],
    "地点": ["地址", "地点", "在哪", "位置"],
}


def local_reply(incoming, cfg, knowledge, req, history=None):
    """无 DeepSeek Key / 调用失败时的确定性话术降级。"""
    q = str(incoming or "").strip()
    cfg = cfg or {}
    instructions = cfg.get("instructions") or {}
    if q in _SHORT_WORDS or (len(q) <= 4 and "?" not in q and "？" not in q):
        # 轮转因子同时考虑当前消息与最近历史内容，避免连续几句回复完全一样
        seed = sum(ord(c) for c in q)
        for h in (history or []):
            seed += sum(ord(c) for c in str(h))
        idx = (seed + len(history or [])) % len(_ACKS)
        return _ACKS[idx]

    topic = None
    for key, words in _TOPIC_WORDS.items():
        if any(w in q for w in words):
            topic = key
            break

    hits = knowledge or []
    if hits:
        first = hits[0]
        text = first.get("text", "") if isinstance(first, dict) else str(first)
        sentences = [s.strip() for s in re.split(r"[。；;\n]", text) if s.strip()]
        pick = ""
        for s in sentences:
            if (topic and any(w in s for w in _TOPIC_WORDS[topic])) or \
               any(len(w) > 1 and w in s for w in re.findall(r"[\u4e00-\u9fff]{2,}", q)):
                pick = s
                break
        if not pick and sentences:
            pick = sentences[0]
        if pick:
            return pick[:120] + ("" if pick.endswith(("。", "！", "？")) else "。")

    if topic:
        return "这块我帮您确认一下，稍后回复您。"
    return instructions.get("miss") or "可以发一份简历，让我们领导看一下，合适会联系您。"


# ---------------------------------------------------------------------------
# 七、配置、推荐版补充指令、系统提示词
# ---------------------------------------------------------------------------
def default_config(job_key="通用"):
    """每个岗位一份配置；所有「会自动发消息」的开关默认关闭。"""
    return {
        "job_key": job_key or "通用",
        "requirements": {
            "salary_min": "", "salary_max": "", "education": "不限", "gender": "不限",
            "exp_min": "", "exp_max": "", "age_min": "", "age_max": "",
            "activity": "不限", "skills": "", "notes": "",
        },
        "scoring": {
            "enabled": True, "threshold": 60, "greeting_mode": "default",
            "greeting_custom": "", "append_score": False,
        },
        "auto_reply": {
            "enabled": False, "auto_send": False,
            "followup_enabled": False, "followup_hours": 2, "followup_text": "",
        },
        "instructions": {
            "extra": "",
            "miss": "可以发一份简历，让我们领导看一下，合适会联系您。",
        },
        "exchange": {
            "enabled": False, "want": ["wechat", "phone"], "threshold": "asked",
            "stop_on_receive": True, "stop_kinds": ["wechat", "phone"],
        },
        "interview": {"enabled": False},
        "model": {"name": "deepseek-chat", "max_tokens": 2000},
    }


RECOMMENDED_RULES = """粘贴位置：设置 → AI 自动回复 → 补充指令（正常回复时附加），优先级高于其他所有设定。
你正在以真人 HR 的身份聊天，不是客服机器人。以下要求优先于其他所有设定。

【不提岗位名】候选人已经知道你招的是哪个岗位，回复里不要出现岗位名称，也不要说「您做过XX」「这个岗位薪资XX、学历经验不限」这类复述；只有候选人主动问「是什么岗」的时候才说。
【不复述待遇】薪资、学历、经验这些，除非候选人问，否则一次都不要主动念；问过了也别每次重复报一个数，不要每次都用相同句式开头。
【短问短答】候选人只回「好的/谢谢/收到」这类一句话，就顺着简短回一句，不要长篇大论，也不要每次都追问「方便说说经历吗」。
【岗位隔离】按候选人应聘的岗位回答（岗位名仅作内部判断，不必念出来）；不要用另一个岗位的资料。
【不重复句式】开场、结尾、追问都换着说，避免和最近三条回复用同样的开头和句式；不要每次都以「您好，感谢关注」开头。
【只答不编】薪资、班时、月休、培训、学历、年龄、福利照资料原文说，不推算、不编造；资料里没写的统一回复「这块我帮您确认一下」。
【只在被问时说】候选人没问到的待遇项不要主动倒一遍，问到了再答。
【不发票码】不要在聊天里直接发手机号、微信号，统一回复「我发个微信/换电话申请给您，您点同意就行」。
【不谈流程】不要主动提面试、邀约、体检、入职安排、资质审核；候选人问起就回复「这部分会有 HR 跟您电话或微信沟通」。
【不承诺】资料里没写明的（转正、加薪、加班费标准、奖金、包过）一律不承诺、不推算。
【语气】像真人 HR、口语化、简短，可以带一点语气词；不要像客服机器人，也不要堆「亲/宝宝/家人」这种词。"""


def recommended_rules():
    """视频中演示的推荐版补充指令（11 条）。"""
    return RECOMMENDED_RULES


def build_system_prompt(cfg, knowledge_text, req, job_key):
    """组装回复生成用的系统提示词：硬规则 + 补充指令 + 知识库 + 岗位要求。"""
    cfg = cfg or {}
    instructions = cfg.get("instructions") or {}
    req = req or {}
    parts = [
        "你正在以真人 HR 的身份在招聘平台与候选人聊天，不是客服机器人。",
        "当前岗位（仅作内部判断，回复里不要出现岗位名称）：%s" % (job_key or "通用"),
        "【岗位隔离】只使用当前岗位的资料回答，不要引用其它岗位的内容。",
        "【只答不编】资料里写了才说，没写的一律回复「这块我帮您确认一下」，不推算、不编造。",
        "【不承诺】资料里没写明的转正、加薪、奖金、包过等一律不承诺。",
        "【不谈流程】不主动提面试、邀约、体检、入职安排。",
        "【不发票码】不直接发手机号、微信号，统一说「我发个微信/换电话申请给您」。",
        "【短问短答】对方只回「好的/谢谢/收到」就简短回一句，不长篇大论。",
        "【不重复句式】不要和最近三条回复用同样的开头。",
        "【语气】口语化、简短，像真人 HR，不要客服腔。",
        "",
        "【补充指令（用户设定，优先级最高）】",
        str(instructions.get("extra") or "（未设置）"),
        "",
        "【知识库资料】",
        str(knowledge_text or "（本岗位暂无知识库资料）"),
        "",
        "【岗位要求（仅内部参考，不要在回复里复述）】",
        "学历：%s；经验：%s-%s 年；年龄：%s-%s 岁；核心技能：%s" % (
            req.get("education") or "不限", req.get("exp_min") or "不限",
            req.get("exp_max") or "不限", req.get("age_min") or "不限",
            req.get("age_max") or "不限", req.get("skills") or "不限"),
        "",
        "只输出回复正文，不要解释、不要加引号、不要加前缀。",
    ]
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 八、知识库文件文本提取（txt / pdf / docx，≤2MB）
# ---------------------------------------------------------------------------
def extract_text(filename, data):
    """从上传文件的字节中提取纯文本；第三方库按需惰性导入。"""
    name = str(filename or "").lower()
    if not data:
        return ""
    if name.endswith((".txt", ".md", ".csv", ".log")):
        for enc in ("utf-8-sig", "gb18030", "utf-16", "latin-1"):
            try:
                return data.decode(enc)
            except (UnicodeDecodeError, LookupError):
                continue
        return data.decode("utf-8", "replace")
    if name.endswith(".pdf"):
        try:
            import io
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            return "\n".join((p.extract_text() or "") for p in reader.pages)
        except Exception:
            return ""
    if name.endswith((".docx", ".docm")):
        try:
            import io
            from docx import Document
            doc = Document(io.BytesIO(data))
            lines = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                for row in table.rows:
                    lines.append(" ".join(c.text for c in row.cells))
            return "\n".join(lines)
        except Exception:
            return ""
    return ""
