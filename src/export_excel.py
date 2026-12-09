# -*- coding: utf-8 -*-
"""Excel 导出/导入（openpyxl）"""
from datetime import datetime
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, Alignment, PatternFill

HEADERS = [
    ("id", "ID"), ("name", "姓名"), ("gender", "性别"), ("education", "学历"),
    ("school", "院校名称"), ("location", "现居地"), ("english_level", "英语等级"),
    ("years_exp", "工作年限"), ("skills", "技能标签"), ("intended_job", "意向岗位"),
    ("salary_expect", "期望薪资"), ("match_score", "匹配分"), ("match_result", "匹配结果"),
    ("status", "状态"), ("interview_time", "拟面试时间"), ("source", "来源"),
    ("phone", "手机"), ("wechat", "微信"), ("email", "邮箱"), ("notes", "备注"),
    ("created_at", "录入时间"), ("updated_at", "更新时间"),
]

JOB_HEADERS = [
    # V7.2：岗位批次编号排在前面，导出后可直接在 Excel 里维护
    ("job_no", "岗位编号"), ("batch", "招聘批次"),
    ("title", "岗位名称"), ("department", "部门"), ("salary_budget", "薪资预算"),
    ("education", "学历要求"), ("experience", "经验要求"), ("skills", "技能要求"),
    ("city", "工作城市"), ("headcount", "招聘人数"), ("owner", "负责人"),
    ("status", "状态"), ("deadline", "截止日期"), ("responsibility", "岗位职责"),
    ("requirement", "岗位要求"), ("notes", "备注"),
    ("talent_profile", "AI人才画像"), ("archived", "归档"),
]


def default_filename():
    return "在途候选人_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".xlsx"


def _style_header(ws, headers):
    header_fill = PatternFill("solid", fgColor="4472C4")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    for col, (_, cn) in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=cn)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _auto_width(ws, headers):
    for col, (_, cn) in enumerate(headers, 1):
        ws.column_dimensions[chr(64 + col) if col <= 26 else "A"].width = max(10, len(cn) * 2 + 4)


def export_candidates(candidates, filepath):
    wb = Workbook()
    ws = wb.active
    ws.title = "在途候选人"
    _style_header(ws, HEADERS)
    for row, c in enumerate(candidates, 2):
        for col, (key, _) in enumerate(HEADERS, 1):
            v = c.get(key)
            ws.cell(row=row, column=col, value=v if v is not None else "")
    _auto_width(ws, HEADERS)
    ws.freeze_panes = "A2"
    wb.save(filepath)
    return filepath


def export_jobs(jobs, filepath):
    wb = Workbook()
    ws = wb.active
    ws.title = "岗位管理"
    _style_header(ws, JOB_HEADERS)
    for row, j in enumerate(jobs, 2):
        for col, (key, _) in enumerate(JOB_HEADERS, 1):
            v = j.get(key)
            ws.cell(row=row, column=col, value=v if v is not None else "")
    _auto_width(ws, JOB_HEADERS)
    ws.freeze_panes = "A2"
    wb.save(filepath)
    return filepath


# ---------- Excel 导入：表头映射 ----------
CAND_HEADER_MAP = [
    ("姓名", "name"), ("name", "name"),
    ("性别", "gender"), ("gender", "gender"),
    ("现居地", "location"), ("城市", "location"), ("现居", "location"), ("location", "location"),
    ("院校", "school"), ("学校", "school"), ("school", "school"),
    ("学历", "education"), ("education", "education"),
    ("英语", "english_level"), ("english_level", "english_level"),
    ("年限", "years_exp"), ("工作年限", "years_exp"), ("years_exp", "years_exp"),
    ("意向岗位", "intended_job"), ("intended_job", "intended_job"),
    # V7.2：Excel 里写岗位编号即可把候选人归到指定招聘批次
    ("岗位编号", "job_no"), ("岗位批次编号", "job_no"), ("job_no", "job_no"),
    ("技能", "skills"), ("技能标签", "skills"), ("skills", "skills"),
    ("期望薪资", "salary_expect"), ("薪资", "salary_expect"), ("salary_expect", "salary_expect"),
    ("匹配分", "match_score"), ("match_score", "match_score"),
    ("匹配结果", "match_result"), ("match_result", "match_result"),
    ("状态", "status"), ("status", "status"),
    ("拟面试时间", "interview_time"), ("面试时间", "interview_time"), ("interview_time", "interview_time"),
    ("来源", "source"), ("source", "source"),
    ("手机", "phone"), ("电话", "phone"), ("phone", "phone"),
    ("微信", "wechat"), ("wechat", "wechat"),
    ("邮箱", "email"), ("email", "email"),
    ("备注", "notes"), ("notes", "notes"),
    ("工作经历", "work_experience"), ("work_experience", "work_experience"),
    ("项目经历", "project_experience"), ("project_experience", "project_experience"),
    ("录入时间", "created_at"), ("created_at", "created_at"),
]

JOB_HEADER_MAP = [
    # V7.2：岗位编号 / 招聘批次（同一岗位不同批次靠这两列区分）
    ("岗位编号", "job_no"), ("岗位批次编号", "job_no"), ("批次编号", "job_no"),
    ("编号", "job_no"), ("job_no", "job_no"), ("jobno", "job_no"),
    ("招聘批次", "batch"), ("批次名称", "batch"), ("批次", "batch"),
    ("batch", "batch"),
    ("岗位名称", "title"), ("岗位", "title"), ("职位", "title"), ("title", "title"),
    ("部门", "department"), ("department", "department"),
    ("薪资", "salary_budget"), ("薪资预算", "salary_budget"), ("salary_budget", "salary_budget"),
    ("学历", "education"), ("学历要求", "education"), ("education", "education"),
    ("经验", "experience"), ("经验要求", "experience"), ("experience", "experience"),
    ("技能", "skills"), ("技能要求", "skills"), ("skills", "skills"),
    ("城市", "city"), ("工作城市", "city"), ("工作地点", "city"), ("city", "city"),
    ("人数", "headcount"), ("招聘人数", "headcount"), ("headcount", "headcount"),
    ("负责人", "owner"), ("owner", "owner"),
    ("状态", "status"), ("status", "status"),
    ("截止", "deadline"), ("截止日期", "deadline"), ("deadline", "deadline"),
    ("职责", "responsibility"), ("岗位职责", "responsibility"), ("responsibility", "responsibility"),
    ("要求", "requirement"), ("岗位要求", "requirement"), ("requirement", "requirement"),
    ("备注", "notes"), ("notes", "notes"),
    ("AI人才画像", "talent_profile"), ("人才画像", "talent_profile"),
    ("talent_profile", "talent_profile"), ("talentprofile", "talent_profile"),
    ("归档", "archived"), ("已归档", "archived"), ("archived", "archived"),
]


def _norm_head(t):
    return str(t or "").strip().lower().replace(" ", "").replace("（", "(").replace("）", ")").replace("_", "")


def _best_field(h, header_map):
    """表头 → 字段：精确匹配优先；否则取最长命中的 key（避免「岗位」误吞「岗位要求」）"""
    hn = _norm_head(h)
    if not hn:
        return None
    best, best_len = None, 0
    for key, field in header_map:
        kn = _norm_head(key)
        if not kn:
            continue
        if hn == kn:
            return field
        if len(kn) <= best_len:
            continue
        if hn in kn or kn in hn:
            best, best_len = field, len(kn)
    return best


def _map_headers(raw_headers, header_map):
    """把 Excel 表头文本映射到数据库字段，返回 {字段: 列索引}"""
    result = {}
    for i, raw in enumerate(raw_headers):
        f = _best_field(raw, header_map)
        if f:
            result[f] = i
    return result


def read_excel_rows(fileobj):
    """读取第一个 sheet，返回 (字段dict列表, 错误信息)。表头按中英文映射。"""
    try:
        wb = load_workbook(fileobj, data_only=True, read_only=True)
    except Exception as e:
        return None, f"无法读取 Excel 文件: {e}"
    ws = wb.worksheets[0] if wb.worksheets else None
    if ws is None:
        return None, "Excel 中没有工作表"
    rows = list(ws.iter_rows(values_only=True))
    # 找表头行（第一个含文字的行）
    head_idx = None
    for idx, r in enumerate(rows):
        if any(str(v or "").strip() for v in r):
            head_idx = idx
            break
    if head_idx is None:
        return None, "Excel 为空"
    headers = [str(v or "").strip() for v in rows[head_idx]]
    data_rows = rows[head_idx + 1:]
    records = []
    for r in data_rows:
        if all(str(v or "").strip() == "" for v in r):
            continue
        records.append(dict(zip(headers, ["" if v is None else v for v in r])))
    if not records:
        return None, "Excel 中没有数据行（表头下方为空）"
    return records, ""


def to_field(records, header_map):
    """把原始行 dict 按表头映射转为 {字段: 值} 列表，同时返回原始文本行（供 AI 匹配）"""
    out = []
    for rec in records:
        fields = {}
        parts = []
        for h, v in rec.items():
            f = _best_field(h, header_map)
            if f:
                fields[f] = v
            sv = str(v or "").strip()
            if sv:
                parts.append(f"{h}:{sv}")
        out.append({"fields": fields, "text": " ".join(parts)})
    return out
