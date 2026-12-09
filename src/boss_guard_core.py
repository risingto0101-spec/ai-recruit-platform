# -*- coding: utf-8 -*-
"""V7.3 安全底座与业务规则：纯函数层。

设计约束：
- 不依赖 Flask / SQLite / requests，便于 TDD 与 Win7 + Python 3.8 运行；
- 所有「写动作」判定默认从严：不确定即拦；
- R-1（绝不发送）与 R-2（反封号）的规则集中在本文件，UI 与 API 只消费结果。
"""
import math
import random
import re
from datetime import datetime

# ---------------------------------------------------------------- 常量

#: 附录 A 视频话术 SOP（12 条），供所有 Prompt 与回复模板共享
REDLINES = """【核心规则 / 所有话术与 AI 回复共享】
1. 不报岗位名：不主动说出具体招聘岗位名称
2. 不复述待遇：不重复薪资、福利等数字
3. 岗位隔离：只依据当前会话所属岗位的知识库作答，不串岗
4. 不重复句式：同一候选人前后回复不得使用相同句式
5. 只答不聊：只回答对方问题，不主动展开闲聊、不反问过多
6. 不发号码：不输出手机号、微信号等联系方式
7. 不谈流程：不说明流程、审批环节、时间安排
8. 不承诺：不承诺薪资、机会、结果
9. 语气像真人 HR：口语化、简短、有礼貌，避免机器感与模板腔
【恢复会话】
10. 首句须承认此前已沟通过，说明本次是新的机会/新的批次
11. 明确给对方「不需要可以直接忽略」的退出选项
12. 不追问对方此前为何未回复"""

REPLY_KINDS = ("greet", "delivered", "polite_reject", "transfer", "revive", "followup")
CHANNELS = ("recommend", "delivered", "revived", "unknown")

#: 幂等更新时允许覆盖的岗位字段。绝不含 job_no / batch / status / owner（人工字段）
JD_UPDATE_FIELDS = (
    "title", "department", "salary_budget", "responsibility", "requirement",
    "education", "experience", "skills", "city", "headcount", "notes",
    "boss_job_status", "jd_raw", "jd_json", "salary_min", "salary_max",
    "must_have", "sync_source", "synced_at",
)
JD_FIELDS = (
    "title", "department", "salary_budget", "responsibility", "requirement",
    "education", "experience", "skills", "city", "headcount", "notes",
)

WRITE_BUTTON_WORDS = (
    "发送", "打招呼", "继续沟通", "立即沟通", "交换", "邀约", "投递",
    "拨打电话", "确认沟通", "约面试", "索要简历", "求沟通",
)
WRITE_EVENT_TYPES = (
    "input", "change", "submit", "beforeinput", "paste", "drop",
    "compositionend", "value_set", "reset", "formdata",
)
READONLY_EVENT_TYPES = (
    "scroll", "tab_switch", "expand", "wheel", "mousewheel", "pointermove",
    "mousemove", "focus", "blur", "select", "read",
)
RISK_PATTERNS = (
    (r"安全验证|请完成验证|人机验证|验证码", "安全验证/验证码"),
    (r"账号异常|账号被封|登录失效|登录已过期|请重新登录", "账号异常或登录失效"),
    (r"操作过于频繁|操作频繁|请求过于频繁", "操作过于频繁"),
    (r"访问受限|访问被拒绝|已被限制|禁止访问", "访问受限"),
    (r"今日查看.{0,8}上限|查看简历.{0,8}上限|已达.{0,6}上限", "查看额度已达上限"),
)
REDLINE_PATTERNS = (
    (r"保证入职|包过|保底|一定录用|承诺(薪资|面试|录用)|薪资可谈|待遇可谈", "不承诺"),
    (r"1[3-9]\d{9}|微信号?\s*[:：]?\s*\w{5,}|QQ号|加我微信", "不发号码"),
    (r"面试流程|审批环节|时间安排|几轮面试|笔试安排", "不谈流程"),
    (r"加薪|月薪\d|年薪\d|底薪\d|薪资\d+[kK万]", "不复述待遇"),
)
LAYER_LIMITS = {"R1": 3, "R2": 2, "R3": 1, "R4": 1}


# ---------------------------------------------------------------- 工具

def _int(v, default=0):
    try:
        if v is None or v == "":
            return default
        return int(v)
    except (TypeError, ValueError):
        return default


def _truthy(v):
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "y", "是", "on")
    return bool(v)


def _parse_dt(v):
    if isinstance(v, datetime):
        return v
    if not v:
        return None
    s = str(v).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19] if fmt.count(":") == 2 else
                                     s[:16] if fmt.count(":") == 1 else s[:10], fmt)
        except ValueError:
            continue
    return None


def _hhmm(v):
    m = re.match(r"^(\d{1,2}):(\d{2})", str(v or ""))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return h * 60 + mi if 0 <= h < 24 and 0 <= mi < 60 else None


# ---------------------------------------------------------------- 附录 C 默认参数

def guard_defaults():
    """反封号参数默认值，写入 boss_tasks.guard_config。"""
    return {
        "test_mode": 1,
        "allow_resume_read": 0,
        "min_interval_sec": 45,
        "max_interval_sec": 180,
        "work_start": "09:00",
        "work_end": "18:00",
        "page_dwell_min_sec": 3,
        "scroll_step_min_px": 300,
        "scroll_step_max_px": 1000,
        "scroll_wait_sec": 2,
        "resume_cap": 3,
        "resume_day_cap": 10,
        "daily_cap": 20,
        "per_run_cap": 3,
        "session_min_gap_sec": 120,
        "burst_n": 10,
        "burst_rest_min": 15,
        "daily_action_cap": 60,
        "risk_cooldown_min": 60,
        "gray_ratio": [0.1, 0.3, 1.0],
        "revive_enabled": 0,
        "revive_daily_cap": 10,
        "revive_batch_cap": 10,
        "revive_score_threshold": 60,
        "r1_hours": 2,
        "r2_days": 7,
        "r3_cooldown_days": 30,
        "r4_cooldown_days": 90,
        "reply_sla_minutes": 30,
    }


# ---------------------------------------------------------------- G1/G2 渠道判定（D7）

def classify_channel(payload):
    """按 D7 判定业务渠道。不确定一律 unknown，绝不误判老会话为已投递。"""
    p = payload or {}
    explicit = str(p.get("explicit_channel") or "").strip().lower()
    if explicit:
        # search（VIP 搜索）明确排除，仅预留枚举
        return explicit if explicit in CHANNELS else "unknown"
    if p.get("revive_of"):
        return "revived"
    sp = str(p.get("source_page") or "").strip().lower()
    if sp == "recommend":
        return "recommend"

    tab = str(p.get("tab") or "")
    has_tag = (_truthy(p.get("has_new_greeting_tag")) or "新招呼" in tab
               or "new-greeting" in tab.lower())
    unread = _int(p.get("unread"))
    has_resume = (_truthy(p.get("has_resume_card")) or bool(p.get("resume_text")))
    delivered_signal = bool(p.get("delivered_at") or p.get("applied_job"))
    if has_tag and unread > 0 and (has_resume or delivered_signal):
        return "delivered"
    return "unknown"


def channel_reason(payload):
    p = payload or {}
    ch = classify_channel(p)
    if ch == "recommend":
        return "recommend：来自推荐牛人列表"
    if ch == "delivered":
        return "delivered：新招呼标签 + 未读红点 + 在线简历/沟通职位三者齐备"
    if ch == "revived":
        return "revived：由恢复引擎重新激活"
    return ("unknown：缺少「新招呼 + 未读红点 + 在线简历」完整信号，"
            "按 D7 标 unknown 进待确认区，避免对老会话误发投递响应话术")


def consumes_greet_quota(channel):
    """FR：已投递渠道的回复不占招呼额度，只有推荐渠道打招呼才占。"""
    return str(channel or "").lower() == "recommend"


# ---------------------------------------------------------------- R-1 只读守卫

def is_write_action(event):
    """DOM 事件是否属于写动作。True = 必须拦截。"""
    e = event or {}
    t = str(e.get("type") or "").lower()
    if t in READONLY_EVENT_TYPES:
        return False
    if t in WRITE_EVENT_TYPES:
        return True
    if _truthy(e.get("value_set")):
        return True

    tag = str(e.get("tag") or e.get("target_type") or "").lower()
    editable = (tag in ("input", "textarea", "select", "contenteditable")
                or _truthy(e.get("contenteditable")))
    if t in ("keydown", "keypress", "keyup"):
        if not editable:
            return False
        key = str(e.get("key") or "")
        if key in ("Tab", "Escape", "PageDown", "PageUp", "ArrowDown",
                   "ArrowUp", "Home", "End", "Shift", "Control", "Alt"):
            return False
        return True
    if t == "click":
        text = str(e.get("text") or "")
        for w in WRITE_BUTTON_WORDS:
            if w in text:
                return True
        return False
    return False


def is_network_write(method, url):
    """网络请求是否应被拦截。zhipin.com 只允许 GET；本地平台通信放行。"""
    m = str(method or "GET").upper()
    u = str(url or "")
    host = ""
    mm = re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://([^/:?#]+)", u)
    if mm:
        host = mm.group(1).lower()
    if host in ("127.0.0.1", "localhost", "::1") or host.startswith("127."):
        return False
    if m in ("GET", "HEAD", "OPTIONS"):
        return False
    return True


def detect_risk(text):
    """L3：命中风险文案返回原因，否则 None。命中即全局急停，绝不重试/绕过。"""
    t = str(text or "")
    for pat, reason in RISK_PATTERNS:
        if re.search(pat, t):
            return reason
    return None


def apply_guard(cfg, intended_action, stopped=False, risk=None):
    """平台侧写动作短路。返回 dry_run 响应 dict，或 None（不短路）。

    优先级：风险信号 > 全局急停 > test_mode。缺省 test_mode 视为 1（安全默认）。
    """
    def _dry(blocked_by, detail):
        return {
            "dry_run": True,
            "intended_action": intended_action,
            "blocked_by": blocked_by,
            "detail": detail,
            "log": {"intended_action": intended_action,
                    "blocked_by": blocked_by, "detail": detail},
        }
    if risk:
        return _dry("risk_signal", str(risk))
    if stopped:
        return _dry("kill_switch", "全局急停中，冷却期内禁止自动恢复")
    if _int((cfg or {}).get("test_mode"), 1):
        return _dry("test_mode", "只读测试模式：不落库、不发送、不点击")
    return None


# ---------------------------------------------------------------- L1 / L2 节奏与额度

def human_delay(cfg=None, rng=None):
    """对数正态抖动间隔（非匀速），clamp 到 min/max_interval_sec。"""
    c = dict(guard_defaults())
    c.update(cfg or {})
    lo = float(_int(c.get("min_interval_sec"), 45))
    hi = float(_int(c.get("max_interval_sec"), 180))
    if hi < lo:
        lo, hi = hi, lo
    mid = max(1.0, (lo + hi) / 2.0)
    r = rng or random
    try:
        z = float(r.gauss(0.0, 1.0))
    except (AttributeError, TypeError):
        z = 0.0
    val = math.exp(math.log(mid) + 0.45 * z)
    return round(max(lo, min(hi, val)), 2)


def within_work_window(cfg=None, now=None):
    c = dict(guard_defaults())
    c.update(cfg or {})
    n = now or datetime.now()
    a, b = _hhmm(c.get("work_start")), _hhmm(c.get("work_end"))
    if a is None or b is None:
        return True
    cur = n.hour * 60 + n.minute
    if a <= b:
        return a <= cur <= b
    return cur >= a or cur <= b


def quota_check(cfg=None, counters=None):
    """L2 额度熔断，返回 (allowed, reason)。"""
    c = dict(guard_defaults())
    c.update(cfg or {})
    n = counters or {}
    checks = (
        ("used_run_resume", "resume_cap", 3, "本次运行简历额度已用完（resume_cap）"),
        ("used_day_resume", "resume_day_cap", 10, "今日简历查看额度已用完（resume_day_cap）"),
        ("used_day_actions", "daily_action_cap", 60, "今日总动作上限已达（daily_action_cap）"),
        ("greeted_today", "daily_cap", 20, "今日打招呼额度已用完（daily_cap）"),
    )
    for key, limit_key, default, reason in checks:
        if _int(n.get(key)) >= _int(c.get(limit_key), default):
            return False, reason
    if n.get("seconds_since_last") is not None:
        if _int(n["seconds_since_last"]) < _int(c.get("session_min_gap_sec"), 120):
            return False, "距离上次动作过短，需满足会话最小间隔"
    if _int(n.get("burst_count")) >= _int(c.get("burst_n"), 10):
        return False, "连续动作已达上限，需强制休息 %s 分钟" % c.get("burst_rest_min", 15)
    return True, ""


# ---------------------------------------------------------------- G0 岗位同步

def _first(patterns, text):
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            v = (m.group(1) or "").strip()
            if v:
                return v
    return None


def normalize_jd(raw, structured=None):
    """合并 AI 结构化结果与 JD 原文兜底，计算字段完整度与 must_have。"""
    t = str(raw or "")
    st = dict(structured or {})
    out = {}
    for k in JD_FIELDS:
        out[k] = st.get(k)
    out["salary_min"] = st.get("salary_min")
    out["salary_max"] = st.get("salary_max")
    out["must_have"] = list(st.get("must_have") or [])

    fallbacks = {
        "title": [r"(?:岗位|职位)(?:名称)?\s*[:：]\s*([^\n，,]{2,20})"],
        "department": [r"(?:所属部门|部门)\s*[:：]\s*([^\n，,]{2,20})"],
        "salary_budget": [r"(?:薪资|薪酬|工资|月薪|薪资范围)\s*[:：]\s*([^\n，,]{2,30})"],
        "responsibility": [r"(?:岗位职责|职位描述|工作职责|工作内容)\s*[:：]\s*([^\n]+)"],
        "requirement": [r"(?:任职要求|岗位要求|职位要求|任职资格)\s*[:：]\s*([^\n]+)"],
        "city": [r"(?:工作城市|城市|工作地点|地点)\s*[:：]\s*([^\n，,]{2,20})"],
        "experience": [r"(?:工作经验|经验要求|经验)\s*[:：]?\s*(\d+\s*[-—~至]?\s*\d*\s*年(?:以上)?)"],
        "headcount": [r"(?:招聘人数|招\s*(\d+)\s*人|招聘(\d+)人)"],
        "skills": [r"(?:技能要求|技能|熟悉|精通)\s*[:：]\s*([^\n]+)"],
    }
    for k, pats in fallbacks.items():
        if not out.get(k):
            out[k] = _first(pats, t)
    if not out.get("education"):
        out["education"] = _first([r"(博士|硕士|本科|大专|中专|高中|初中|学历不限)"], t)
    if not out.get("notes"):
        out["notes"] = st.get("notes")

    sm = re.search(r"(\d+)\s*[-—~至]\s*(\d+)\s*[kK万]?", t)
    if sm:
        out["salary_min"] = out["salary_min"] or sm.group(1)
        out["salary_max"] = out["salary_max"] or sm.group(2)

    filled = sum(1 for k in JD_FIELDS if out.get(k) not in (None, "", [], {}))
    out["field_completeness"] = int(round(filled * 100.0 / len(JD_FIELDS)))
    out["jd_raw"] = t
    return out


def map_job(posting, local_jobs):
    """幂等映射：boss_job_id 命中→update；唯一同岗位→link；多候选→conflict；无→create。"""
    p = posting or {}
    bid = str(p.get("boss_job_id") or "").strip()
    if not bid:
        return {"action": "skip", "job_id": None, "candidates": [],
                "reason": "缺少 BOSS 职位 ID，跳过"}
    rows = list(local_jobs or [])
    for r in rows:
        if str(r.get("boss_job_id") or "").strip() == bid:
            return {"action": "update", "job_id": r.get("id"),
                    "candidates": [r.get("id")],
                    "reason": "boss_job_id 已存在：仅更新 JD 字段，保留 job_no/batch/status"}
    title = str(p.get("title") or "").strip()
    salary = str(p.get("salary_text") or p.get("salary_budget") or "").strip()
    city = str(p.get("city") or "").strip()
    matched = []
    for r in rows:
        if title and str(r.get("title") or "").strip() != title:
            continue
        local_salary = str(r.get("salary_budget") or "").strip()
        if salary and local_salary and local_salary != salary:
            continue
        local_city = str(r.get("city") or "").strip()
        if city and local_city and local_city != city:
            continue
        matched.append(r)
    ids = [r.get("id") for r in matched]
    if len(matched) > 1:
        return {"action": "conflict", "job_id": None, "candidates": ids,
                "reason": "同标题/薪资/城市存在多个在招批次，需人工确认映射"}
    if len(matched) == 1:
        return {"action": "link", "job_id": ids[0], "candidates": ids,
                "reason": "唯一同岗位批次：关联 boss_job_id，不新建重复岗位"}
    return {"action": "create", "job_id": None, "candidates": [],
            "reason": "新职位：自动分配 JOB-YYYY-NNNN，默认第1批"}


# ---------------------------------------------------------------- 话术模板

_TEMPLATES = {
    "greet": (
        "您好{name}，看到您的经历和我们这边在找的方向挺契合，"
        "想先跟您简单聊聊，方便的时候回我一句就行。"
    ),
    "delivered": (
        "您好{name}，已收到您的投递，资料我们看过了，"
        "有几个小点想跟您确认下，方便时回复我就好。"
    ),
    "polite_reject": (
        "您好{name}，感谢您投递，资料我们认真看过了。"
        "目前这个方向的名额暂时排满，我们先把您的资料留在人才库，"
        "有更贴合的机会再联系您。祝求职顺利！"
    ),
    "transfer": (
        "您好{name}，收到您的投递啦。您这个背景我们另一个方向可能更合适，"
        "如果您愿意，我把情况同步给那边的同事看看，您看可以吗？"
    ),
    "revive": (
        "您好{name}，之前我们沟通过，这次是新一批的机会，想起您就再来问一句。"
        "如果不需要，可以直接忽略这条消息，不打扰啦。"
    ),
}
_FOLLOWUPS = (
    "您好{name}，怕消息被刷下去了，再冒个泡，有空回我一句就好。",
    "您好{name}，上次那条不知道有没有看到，您方便时再说，不着急。",
    "您好{name}，最后跟您确认一下，如果暂时不考虑直接忽略就好，祝顺利。",
)


def reply_template(kind, ctx=None):
    """生成话术草稿（永不自动发送）。按渠道区分破冰型/响应型/婉拒/转岗/恢复/追问。"""
    c = ctx or {}
    name = c.get("name") or ""
    label = (" " + name) if name else ""
    if kind == "followup":
        try:
            idx = (int(c.get("round") or 1) - 1) % len(_FOLLOWUPS)
        except (TypeError, ValueError):
            idx = 0
        return _FOLLOWUPS[idx].format(name=label)
    tpl = _TEMPLATES.get(kind) or _TEMPLATES["delivered"]
    return tpl.format(name=label)


def validate_reply(text, kind=None):
    """红线校验，返回违规项列表；空列表 = 通过。"""
    t = str(text or "")
    return [name for pat, name in REDLINE_PATTERNS if re.search(pat, t)]


# ---------------------------------------------------------------- G3 恢复引擎

def score_band(score):
    if score is None or score == "":
        return "未评分"
    try:
        s = float(score)
    except (TypeError, ValueError):
        return "未评分"
    if s >= 85:
        return "5★"
    if s >= 70:
        return "4★"
    if s >= 60:
        return "3★"
    return "不合格"


def revive_layer(cand, now=None, cfg=None):
    """按需求文档 5.4 判定 R1–R5；None 表示当前不应恢复。"""
    c = cand or {}
    n = now or datetime.now()
    cf = dict(guard_defaults())
    cf.update(cfg or {})
    st = str(c.get("status") or "").lower()
    msg = str(c.get("last_message") or "")

    if (st in ("blocked", "hired", "rejected_by_candidate")
            or _truthy(c.get("blacklisted"))
            or re.search(r"别再联系|不要再联系|请勿打扰|不需要了|已找到工作", msg)):
        return "R5"
    if st in ("approved", "closed", "done"):
        return None

    last_them = _parse_dt(c.get("last_them_msg_at"))
    contacted = _parse_dt(c.get("contacted_at") or c.get("greeted_at"))
    if st == "contacted":
        base = last_them or contacted
        if base and (n - base).total_seconds() >= _int(cf.get("r1_hours"), 2) * 3600:
            return "R1"
        return None
    if msg and last_them and (n - last_them).days >= _int(cf.get("r2_days"), 7):
        return "R2"
    if st in ("rejected", "skipped"):
        if _int(c.get("match_score")) >= _int(cf.get("revive_score_threshold"), 60):
            return "R3"
        return None
    if st == "imported" or _int(c.get("archived")):
        return "R4"
    return None


def revive_allowed(cand, layer, cfg=None, counters=None, now=None, stopped=False):
    """四重上限 + 冷却 + 急停，返回 (allowed, reason)。"""
    if not layer or layer == "R5":
        return False, "永久排除人群（R5），不恢复"
    if layer not in LAYER_LIMITS:
        return False, "未知恢复层"
    if stopped:
        return False, "全局急停中"
    cf = dict(guard_defaults())
    cf.update(cfg or {})
    if not _int(cf.get("revive_enabled")):
        return False, "恢复功能未开启，需显式开启"
    c = cand or {}
    n = now or datetime.now()
    cnt = counters or {}
    cd = _parse_dt(c.get("cooldown_until"))
    if cd and cd > n:
        return False, "冷却期内，暂不恢复"
    if _int(c.get("revive_count")) >= LAYER_LIMITS[layer]:
        return False, "该层每人恢复次数已达上限"
    if _int(cnt.get("revive_today")) >= _int(cf.get("revive_daily_cap"), 10):
        return False, "今日恢复额度已用完"
    if _int(cnt.get("batch_used")) >= _int(cf.get("revive_batch_cap"), 10):
        return False, "本批次恢复额度已用完"
    return True, ""
