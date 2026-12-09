# -*- coding: utf-8 -*-
"""本地规则解析器：无 API Key / 无网络时的兜底方案（正则提取）"""
import re

EDU_WORDS = ["博士", "硕士", "研究生", "本科", "大专", "专科",
             "高中", "中专", "初中", "MBA", "EMBA"]
# 归一到系统统一的学历选项（人才库 / 岗位管理共用）
EDU_ALIAS = {"专科": "大专", "研究生": "硕士", "MBA": "硕士", "EMBA": "硕士"}
EN_WORDS = ["CET-4", "CET-6", "CET4", "CET6", "四级", "六级", "专四", "专八", "雅思", "托福", "TEM-4", "TEM-8"]
COMMON_SKILLS = ["Excel", "Word", "PPT", "Python", "Java", "CAD", "SolidWorks", "UG", "PLC",
                 "Photoshop", "PS", "AutoCAD", "SAP", "ERP", "CRM", "SQL", "项目管理",
                 "机械设计", "电气", "焊接", "数控", "CNC", "质检", "招聘", "薪酬", "绩效"]


def parse_candidate_text(text):
    """从简历文本中用正则提取常见字段"""
    t = text or ""
    result = {
        "name": None, "gender": None, "location": None, "school": None,
        "education": None, "english_level": None, "years_exp": None,
        "skills": None, "salary_expect": None, "phone": None,
        "wechat": None, "email": None, "intended_job": None,
        "work_experience": None, "project_experience": None,
    }
    # 手机
    m = re.search(r"(1[3-9]\d{9})", t)
    if m:
        result["phone"] = m.group(1)
    # 邮箱
    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", t)
    if m:
        result["email"] = m.group(0)
    # 微信
    m = re.search(r"(?:微信|wechat|WeChat)[:：\s]*([A-Za-z0-9_-]{5,20})", t)
    if m:
        result["wechat"] = m.group(1)
    # 性别
    if re.search(r"(?:性别|男)[：:\s]*男", t) or re.search(r"^男\s", t):
        result["gender"] = "男"
    elif re.search(r"(?:性别|女)[：:\s]*女", t) or re.search(r"^女\s", t):
        result["gender"] = "女"
    # 学历
    for w in EDU_WORDS:
        if w in t:
            result["education"] = EDU_ALIAS.get(w, w)
            break
    # 英语
    for w in EN_WORDS:
        if w in t:
            result["english_level"] = w.upper().replace("CET", "CET-") if w.startswith("CET") and "-" not in w else w
            break
    # 工作年限
    m = re.search(r"(\d{1,2})\s*年(?:以上)?(?:工作|相关)?经验", t)
    if not m:
        m = re.search(r"工作(?:年限|经验)[:：\s]*(\d{1,2})", t)
    if m:
        result["years_exp"] = int(m.group(1))
    # 院校（含"大学/学院"的行）
    m = re.search(r"([\u4e00-\u9fa5]{2,20}(?:大学|学院|职业技术学院|高等专科学校))", t)
    if m:
        result["school"] = m.group(1)
    # 期望薪资
    m = re.search(r"(?:期望薪资|薪资要求|期望月薪)[:：\s]*([0-9kK\-~—至\s]+)", t)
    if m:
        result["salary_expect"] = m.group(1).strip()
    # 技能
    found = [s for s in COMMON_SKILLS if s.lower() in t.lower()]
    if found:
        result["skills"] = ",".join(dict.fromkeys(found))
    # 现居地
    m = re.search(r"(?:现居|居住地|所在城市|城市)[:：\s]*([\u4e00-\u9fa5]{2,10})", t)
    if m:
        result["location"] = m.group(1)
    # 姓名：取第一行或"姓名:xxx"
    m = re.search(r"姓名[:：\s]*([\u4e00-\u9fa5]{2,4})", t)
    if m:
        result["name"] = m.group(1)
    else:
        first = t.strip().split("\n")[0].strip()
        m2 = re.match(r"^([\u4e00-\u9fa5]{2,4})(?:\s|$|[，,])", first)
        if m2 and m2.group(1) not in ("简历", "求职", "应聘"):
            result["name"] = m2.group(1)
    # 工作经历 / 项目经历：按时间区间切块粗提取
    we, pe = _extract_experience(t)
    result["work_experience"] = we or []
    result["project_experience"] = pe or []
    return result


DATE_RANGE = re.compile(
    r"(\d{4}[年./\-]\s*\d{1,2}\s*[月./\-]?|(\d{4}年)?)\s*[-~—至到]+\s*"
    r"(\d{4}[年./\-]\s*\d{1,2}\s*[月./\-]?|至今|现在|目前)"
)


def _extract_experience(text):
    """按『时间区间』把文本切成若干块，分类为工作经历 / 项目经历。
    优先级：含『项目』→项目经历；含公司/职务特征词→工作经历；含『参与』→项目经历；否则→工作经历。
    每块保留时间+该行及后续1-2行摘要。"""
    COMPANY_HINT = ("公司", "有限", "厂", "集团", "任职", "担任", "职位", "岗位",
                    "工程师", "经理", "主管", "专员", "科技", "电子", "制造",
                    "软件", "硬件", "品质", "质检", "人事", "行政", "财务",
                    "会计", "采购", "仓储", "物流", "设计", "测试", "销售")
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    work, proj = [], []
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = DATE_RANGE.search(ln)
        if not m:
            i += 1
            continue
        period = m.group(0).replace(" ", "")
        block = [ln]
        j = i + 1
        while j < len(lines) and j <= i + 2 and not DATE_RANGE.search(lines[j]):
            block.append(lines[j])
            j += 1
        summary = "；".join(block)[:120]
        entry = {"period": period, "summary": summary}
        if "项目" in summary:
            proj.append(entry)
        elif any(h in summary for h in COMPANY_HINT):
            work.append(entry)
        elif "参与" in summary:
            proj.append(entry)
        else:
            work.append(entry)
        i = j
    # 去重（同时间区间）
    seen = set()
    for lst in (work, proj):
        out = []
        for e in lst:
            if e["period"] in seen:
                continue
            seen.add(e["period"])
            out.append(e)
        lst[:] = out
    return work, proj


def parse_job_text(text):
    """从岗位描述文本中正则提取字段"""
    t = text or ""
    result = {"title": None, "department": None, "salary_budget": None,
              "responsibility": None, "requirement": None, "education": None,
              "experience": None, "skills": None, "city": None, "headcount": None}
    m = re.search(r"(?:岗位|职位)(?:名称)?[:：\s]*([^\n，,]{2,20})", t)
    if m:
        result["title"] = m.group(1).strip()
    else:
        first = t.strip().split("\n")[0].strip()
        if 2 <= len(first) <= 20:
            result["title"] = first
    m = re.search(r"(\d+\s*[-~—至]\s*\d+\s*[kK])", t)
    if m:
        result["salary_budget"] = m.group(1).replace(" ", "")
    for w in EDU_WORDS:
        if w in t:
            result["education"] = EDU_ALIAS.get(w, w)
            break
    m = re.search(r"(\d+\s*[-~—至]\s*\d+\s*年|\d+\s*年以上)", t)
    if m:
        result["experience"] = m.group(1).replace(" ", "")
    found = [s for s in COMMON_SKILLS if s.lower() in t.lower()]
    if found:
        result["skills"] = ",".join(dict.fromkeys(found))
    m = re.search(r"(?:工作城市|工作地点|城市)[:：\s]*([\u4e00-\u9fa5]{2,10})", t)
    if m:
        result["city"] = m.group(1)
    m = re.search(r"(?:招聘|招)\s*(\d+)\s*(?:人|名)", t)
    if m:
        result["headcount"] = int(m.group(1))
    return result
