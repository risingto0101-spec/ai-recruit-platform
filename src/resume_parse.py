# -*- coding: utf-8 -*-
"""V7.4 简历识别：文件名规则 + 正文抽取 + AI 兜底。

识别顺序（便宜到贵）：
  1. 文件名：手机、邮箱、姓名、岗位、学历、年限；
  2. 正文：PDF / DOCX / TXT，交给现有候选人解析规则；
  3. 置信度不足且启用 AI：仅补缺失字段，不覆盖已识别字段。

所有函数都允许 AI 关闭；没有 Key / 网络失败时不影响归档。
"""
import json
import os
import re

import ai_client
import local_parser

# 常见姓氏（覆盖绝大多数中文姓名；复姓单独处理）
SURNAMES = set(
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
)
COMPOUND_SURNAMES = (
    "欧阳", "司马", "上官", "诸葛", "东方", "皇甫", "尉迟", "公孙", "慕容",
    "长孙", "宇文", "司徒", "令狐", "夏侯", "轩辕", "端木", "独孤", "南宫",
)

STOP_WORDS = set(
    "简历 个人简历 求职简历 应聘简历 候选人 应聘 求职 招聘 附件 下载 最新 更新 "
    "完整 版本 副本 姓名 电话 手机 邮箱 学历 本科 大专 专科 硕士 博士 研究生 "
    "男 女 未知 无 简历编号 编号 应聘者 人员".split()
)

EDU_WORDS = ["博士", "硕士", "研究生", "本科", "大专", "专科", "高中", "中专", "初中", "MBA", "EMBA"]
EDU_ALIAS = {"专科": "大专", "研究生": "硕士", "MBA": "硕士", "EMBA": "硕士"}

JOB_HINTS = (
    "工程师", "专员", "主管", "经理", "助理", "会计", "出纳", "销售", "客服",
    "文员", "采购", "人事", "行政", "质检", "品控", "操作工", "技术员", "设计师",
    "开发", "测试", "运营", "司机", "仓管", "电工", "焊工", "数控", "车床",
)

FILENAME_PARSE_PROMPT = """你是一名招聘 HR 助理。用户只给你一个简历文件名（可能含姓名、岗位、手机、学历、年限）。
请提取 JSON，未提供的信息填 null，不得编造：
{"name":"","phone":"","email":"","intended_job":"","education":"","years_exp":null,"gender":"","school":"","location":""}
规则：
1. 姓名只取 2-4 个汉字，不要把“简历/应聘/个人简历”当姓名；
2. 岗位取文件名中出现的职位名，不要臆造；
3. 只输出 JSON。"""


def _s(v):
    return str(v if v is not None else "").strip()


def _clean_value(v):
    s = _s(v)
    if s in ("未知", "未提供", "None", "null", "NULL", "-", "—"):
        return ""
    return s


def clean_text(text):
    t = str(text or "").replace("\x00", " ")
    t = re.sub(r"\r\n?", "\n", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def extract_text(path, max_chars=30000):
    """抽取简历正文；失败返回空字符串（归档不受影响）。"""
    p = str(path or "")
    ext = os.path.splitext(p)[1].lower()
    text = ""
    try:
        if ext in (".txt", ".md", ".csv"):
            with open(p, "rb") as fh:
                raw = fh.read()
            for enc in ("utf-8", "utf-8-sig", "gbk", "gb18030"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
        elif ext == ".pdf":
            try:
                from pypdf import PdfReader
                reader = PdfReader(p)
                parts = []
                for page in reader.pages:
                    try:
                        parts.append(page.extract_text() or "")
                    except Exception:
                        continue
                text = "\n".join(parts)
            except Exception:
                text = ""
        elif ext == ".docx":
            try:
                import docx
                d = docx.Document(p)
                parts = [para.text for para in d.paragraphs]
                # 表格里的简历也常见
                for table in d.tables:
                    for row in table.rows:
                        parts.append(" ".join(c.text for c in row.cells))
                text = "\n".join(parts)
            except Exception:
                text = ""
    except Exception:
        text = ""
    return clean_text(text)[:max_chars]


def find_phone(text):
    m = re.search(r"(?<!\d)(1[3-9]\d{9})(?!\d)", text or "")
    if not m:
        m = re.search(r"(?<!\d)(0\d{2,3}[-\s]?\d{7,8})(?!\d)", text or "")
    return m.group(1) if m else ""


def find_email(text):
    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text or "")
    return m.group(0) if m else ""


def find_education(text):
    for w in EDU_WORDS:
        if w in (text or ""):
            return EDU_ALIAS.get(w, w)
    return ""


def find_years(text):
    t = text or ""
    m = re.search(r"(\d{1,2})\s*年(?:以上)?(?:工作|相关|从业)?经验", t)
    if not m:
        m = re.search(r"(?:工作年限|工作经验|从业年限)[:：\s]*(\d{1,2})", t)
    if not m:
        m = re.search(r"(\d{1,2})\s*年(?:经验|工作|从业)?", t)
    if m:
        try:
            n = int(m.group(1))
            if 0 <= n <= 50:
                return n
        except Exception:
            pass
    return None


def _title_stem(title):
    t = _s(title)
    for suf in ("工程师", "专员", "主管", "经理", "助理", "技术员", "设计师"):
        if t.endswith(suf) and len(t) > len(suf) + 1:
            return t[:-len(suf)]
    return t


def find_job(text, jobs):
    """在文本/文件名中找岗位库标题，返回 (标题, 岗位 dict 或 None)。"""
    t = (text or "").lower()
    if not t:
        return "", None
    best = None
    for job in jobs or []:
        title = _s(job.get("title"))
        if len(title) < 2:
            continue
        if title.lower() in t:
            if best is None or len(title) > len(best[0]):
                best = (title, job)
    if best:
        return best
    for job in jobs or []:
        title = _s(job.get("title"))
        stem = _title_stem(title)
        if len(stem) >= 2 and stem.lower() in t:
            if best is None or len(stem) > len(best[0]):
                best = (title, job)
    return best or ("", None)


def _valid_name(tok):
    if not tok or tok in STOP_WORDS:
        return False
    if not re.match(r"^[\u4e00-\u9fa5]{2,4}$", tok):
        return False
    if tok[:2] in COMPOUND_SURNAMES:
        return len(tok) >= 3
    return tok[0] in SURNAMES


def find_name(text, jobs=None):
    """从文件名/短文本中提取姓名。"""
    t = _s(text)
    if not t:
        return ""
    # 1) 明确的“姓名：张三”
    m = re.search(r"姓名[:：\s]*([\u4e00-\u9fa5]{2,4})", t)
    if m and _valid_name(m.group(1)):
        return m.group(1)
    # 2) 去掉岗位标题后再切词，避免把岗位当姓名
    job_title, _ = find_job(t, jobs or [])
    cleaned = t
    if job_title:
        cleaned = re.sub(re.escape(job_title), " ", cleaned, flags=re.IGNORECASE)
    tokens = [x for x in re.split(r"[_\-\s—–·.,，、()（）【】\[\]{}]+", cleaned) if x]
    candidates = []
    for idx, tok in enumerate(tokens):
        # 去掉手机、邮箱、学历、年限等噪声
        tok = re.sub(r"1[3-9]\d{9}", "", tok)
        tok = re.sub(r"\d{1,2}\s*年", "", tok)
        if not _valid_name(tok):
            continue
        score = 0
        if idx == 0:
            score += 3
        if idx <= 2:
            score += 1
        if len(tok) in (2, 3):
            score += 1
        # 姓名后紧跟岗位/电话，通常更可信
        if idx + 1 < len(tokens):
            nxt = tokens[idx + 1]
            if nxt == job_title or re.match(r"^1[3-9]\d{9}$", nxt) or find_education(nxt):
                score += 2
        candidates.append((score, idx, tok))
    if candidates:
        candidates.sort(key=lambda x: (-x[0], x[1]))
        return candidates[0][2]
    # 3) 无分隔符：张三Java开发 / 李四138...
    m = re.match(r"^([\u4e00-\u9fa5]{2,3})(?=([A-Za-z]|1[3-9]\d{9}))", t)
    if m and _valid_name(m.group(1)):
        return m.group(1)
    # 4) 纯中文开头
    m = re.match(r"^([\u4e00-\u9fa5]{2,3})(?=[_\-\s]|$)", t)
    if m and _valid_name(m.group(1)):
        return m.group(1)
    return ""


def find_residual_job(text, jobs, name=""):
    """文件名里没有命中岗位库时，从剩余片段猜一个岗位名。"""
    t = _s(text)
    if not t:
        return ""
    if name:
        t = t.replace(name, " ")
    t = re.sub(r"1[3-9]\d{9}", " ", t)
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", " ", t)
    t = re.sub(r"\d{1,2}\s*年", " ", t)
    for w in EDU_WORDS:
        t = t.replace(w, " ")
    tokens = [x.strip() for x in re.split(r"[_\-\s—–·.,，、()（）【】\[\]]+", t) if x.strip()]
    best = ""
    for tok in tokens:
        tok = re.sub(r"[（(].*?[）)]", "", tok).strip()
        if len(tok) < 2 or len(tok) > 24:
            continue
        if tok in STOP_WORDS or tok == name:
            continue
        if any(h in tok for h in JOB_HINTS) and len(tok) > len(best):
            best = tok
    return best


def parse_filename(filename, jobs=None):
    """只根据文件名识别。返回字段 + 置信度。"""
    from resume_naming import clean_stem

    stem = clean_stem(filename)
    jobs = jobs or []
    phone = find_phone(stem)
    email = find_email(stem)
    name = find_name(stem, jobs)
    job_title, job = find_job(stem, jobs)
    if not job_title:
        job_title = find_residual_job(stem, jobs, name)
    edu = find_education(stem)
    years = find_years(stem)
    gender = "男" if re.search(r"(?:性别[:：]?)?男(?:性)?", stem) else (
        "女" if re.search(r"(?:性别[:：]?)?女(?:性)?", stem) else ""
    )
    fields = {
        "name": name,
        "phone": phone,
        "email": email,
        "intended_job": job_title,
        "education": edu,
        "years_exp": years,
        "gender": gender,
        "school": "",
        "location": "",
    }
    if name and (job_title or phone):
        confidence = "high"
    elif name:
        confidence = "medium"
    else:
        confidence = "low"
    fields["_confidence"] = confidence
    fields["_cleaned"] = stem
    if job:
        fields["_job_id"] = job.get("id")
    return fields


def _normalize_exp(fields):
    for k in ("work_experience", "project_experience"):
        v = fields.get(k)
        if isinstance(v, list):
            fields[k] = json.dumps(v, ensure_ascii=False)
        elif v in (None, ""):
            fields[k] = "[]"
        elif not isinstance(v, str):
            fields[k] = json.dumps(v, ensure_ascii=False)
    return fields


def _clean_fields(fields):
    out = {}
    for k, v in (fields or {}).items():
        if k.startswith("_"):
            continue
        if isinstance(v, (list, dict)):
            out[k] = json.dumps(v, ensure_ascii=False)
        elif v is None:
            out[k] = ""
        else:
            s = str(v).strip()
            out[k] = "" if s in ("Unknown", "unknown", "None", "null", "NULL") else s
    _normalize_exp(out)
    return out


def merge_fields(primary, secondary, overwrite=False):
    """合并字段。默认 primary 非空优先，secondary 只补空。"""
    out = dict(primary or {})
    for k, v in (secondary or {}).items():
        if k.startswith("_"):
            continue
        sv = _clean_value(v)
        if not sv:
            continue
        if overwrite or not _clean_value(out.get(k)):
            out[k] = sv
    return _normalize_exp(out)


def parse_text(cfg, text, use_ai=True):
    """正文解析：沿用现有 AI / 本地规则。返回 (fields, mode, warning)。"""
    t = clean_text(text)
    if not t:
        return {}, "none", ""
    ai_ready = (use_ai and str(cfg.get("ai_enabled") or "1") == "1"
                and (cfg.get("deepseek_api_key") or "").strip())
    warning = ""
    if ai_ready:
        try:
            data = ai_client.chat_json(cfg, ai_client.CANDIDATE_PARSE_PROMPT, t[:8000])
            return _normalize_exp(_clean_fields(data)), "ai", ""
        except ai_client.AIError as e:
            warning = str(e)
    data = local_parser.parse_candidate_text(t)
    if not _clean_value(data.get("intended_job")):
        m = re.search(r"(?:应聘岗位|意向岗位|求职意向|期望职位|应聘职位|职位)[:：\s]*([^\n，,；;]{2,24})", t)
        if m:
            data["intended_job"] = m.group(1).strip()
    return _normalize_exp(_clean_fields(data)), "local", warning


def ai_parse_filename(cfg, filename, text="", jobs=None):
    """文件名置信度低时，用 AI 只补字段。"""
    if str(cfg.get("ai_enabled") or "1") != "1" or not (cfg.get("deepseek_api_key") or "").strip():
        return {}, ""
    user = "文件名：%s\n简历正文片段：%s" % (filename, (text or "")[:1500])
    try:
        data = ai_client.chat_json(cfg, FILENAME_PARSE_PROMPT, user)
        return _clean_fields(data), ""
    except ai_client.AIError as e:
        return {}, str(e)


def choose_job(cfg, text, fields, jobs, use_ai=True):
    """确定意向岗位和 job_id。返回 (岗位名, job_id, 来源提示)。"""
    import matcher

    jobs = jobs or []
    if not jobs:
        return _s(fields.get("intended_job")), None, ""
    stated = _s(fields.get("intended_job"))
    for job in jobs:
        title = _s(job.get("title"))
        if stated and title and (stated == title or stated in title or title in stated):
            return title, job.get("id"), "岗位库"
    c = dict(cfg or {})
    if not use_ai:
        c["ai_enabled"] = "0"
    title, src = matcher.suggest_intended_job(c, text or "", fields, jobs)
    if title:
        for job in jobs:
            if _s(job.get("title")) == title:
                return title, job.get("id"), ("AI 建议" if src == "ai" else "岗位库")
        return title, None, ("AI 建议" if src == "ai" else "岗位库")
    return stated, None, ""


def parse_resume_file(cfg, path, filename="", jobs=None, use_ai=True):
    """解析一个简历文件，返回 dict：
    {fields, mode, warning, text_len, confidence, cleaned}
    """
    filename = filename or os.path.basename(path)
    base = parse_filename(filename, jobs)
    text = extract_text(path)
    fields = dict(base)
    mode = "filename"
    warning = ""
    if text:
        parsed, pmode, warn = parse_text(cfg, text, use_ai=use_ai)
        # 文件名中的姓名/岗位/电话通常比正文里的“姓名：”更贴近归档目的，优先保留
        fields = merge_fields(fields, parsed, overwrite=False)
        mode = pmode
        warning = warn
    # 置信度低：文件名 AI 兜底（只补空）
    if base.get("_confidence") == "low" and use_ai:
        ai_fields, ai_warn = ai_parse_filename(cfg, filename, text, jobs)
        if ai_fields:
            fields = merge_fields(fields, ai_fields, overwrite=False)
            mode = "ai" if mode == "filename" else mode
        if ai_warn and not warning:
            warning = ai_warn
    # 岗位：结合岗位库确认
    title, jid, hint = choose_job(cfg, text or base.get("_cleaned", ""), fields, jobs, use_ai=use_ai)
    if title:
        fields["intended_job"] = title
    if jid:
        fields["_job_id"] = jid
    if hint:
        fields["_job_hint"] = hint
    fields["_confidence"] = base.get("_confidence", "low")
    fields["_text_len"] = len(text)
    fields["_mode"] = mode
    if warning:
        fields["_warning"] = warning
    return {
        "fields": _clean_fields(fields),
        "mode": mode,
        "warning": warning,
        "text_len": len(text),
        "confidence": base.get("_confidence", "low"),
        "cleaned": base.get("_cleaned", ""),
        "job_id": jid,
    }
