# -*- coding: utf-8 -*-
"""V7.4 简历归档：文件名模板、路径安全、重名与序号。

设计原则：
  * 纯标准库，Windows 7 / Python 3.8 可用；
  * 模板变量用 {姓名} 这种中文占位，便于用户理解和配置；
  * 所有落盘文件名都经过非法字符清洗、保留名处理、长度限制；
  * 目标路径必须落在规则配置的根目录内，禁止 .. / 盘符 / UNC 逃逸。
"""
import os
import re
from datetime import datetime

# Windows 文件名非法字符（含控制字符）
_ILLEGAL = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_VAR = re.compile(r"\{([^{}]+)\}")
_MULTI_SEP = re.compile(r"[_\-\s]{2,}")
_EDGE_SEP = re.compile(r"^[_\-\s]+|[_\-\s]+$")
_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}

# 站点前缀 / 下载器后缀
_SITE_PREFIX = re.compile(r"^\s*(?:【[^】]{1,24}】|\[[^\]]{1,24}\])\s*")
_COPY_SUFFIX = re.compile(r"(?:\s*[\(\（]\d{1,3}[\)\）])+\s*$")
_TAIL_WORDS = re.compile(
    r"(?:个人简历|求职简历|应聘简历|简历|附件|下载|副本|copy|最终版|最新版)$",
    re.IGNORECASE,
)
_LEAD_WORDS = re.compile(
    r"^(?:个人简历|求职简历|应聘简历|简历|候选人简历)[_\-\s]*", re.IGNORECASE
)

VARIABLES = [
    ("姓名", "候选人姓名"),
    ("应聘岗位", "意向岗位 / 规则默认岗位"),
    ("岗位编号", "岗位批次编号，如 JOB-2026-0001"),
    ("批次", "招聘批次，如 第1批"),
    ("学历", "最高学历"),
    ("学校", "院校"),
    ("工作年限", "整数年限"),
    ("电话", "手机号"),
    ("邮箱", "邮箱"),
    ("性别", "男 / 女"),
    ("现居地", "城市"),
    ("来源", "BOSS直聘 / 智联招聘 / 内推 等"),
    ("公司", "系统设置里的公司名称"),
    ("日期", "归档日期 YYYYMMDD"),
    ("时间", "归档时间 HHMMSS"),
    ("年", "四位年份"),
    ("月", "两位月份"),
    ("序号", "目标目录内同日最大序号 + 1，三位"),
    ("原文件名", "原始文件名（不含扩展名）"),
    ("扩展名", "小写扩展名，不含点"),
]


def clean_stem(name):
    """清洗原始文件名，得到适合识别/拼接的主干。"""
    s = os.path.basename(str(name or ""))
    s = os.path.splitext(s)[0]
    # 站点前缀可能有多层
    for _ in range(3):
        new = _SITE_PREFIX.sub("", s)
        if new == s:
            break
        s = new
    s = _COPY_SUFFIX.sub("", s)
    s = _TAIL_WORDS.sub("", s)
    s = _LEAD_WORDS.sub("", s)
    s = s.replace("（", "(").replace("）", ")")
    s = re.sub(r"\s+", " ", s).strip(" _-—·.,，")
    return s


def sanitize_component(value, max_len=120, fallback="未命名"):
    """清洗单个文件名/文件夹名片段。"""
    s = _ILLEGAL.sub("_", str(value if value is not None else ""))
    s = re.sub(r"\s+", " ", s).strip(" .")
    if not s:
        s = fallback
    # Win7 保留设备名不区分扩展名
    if s.upper() in _RESERVED:
        s = "_" + s
    if len(s) > max_len:
        s = s[:max_len].rstrip(" .")
    return s or fallback


def render_pattern(pattern, values, when=None):
    """渲染命名模板。缺失变量替换为空，并合并多余分隔符。"""
    when = when or datetime.now()
    p = str(pattern or "").strip()
    if not p:
        p = "{原文件名}"

    base = {
        "日期": when.strftime("%Y%m%d"),
        "时间": when.strftime("%H%M%S"),
        "年": when.strftime("%Y"),
        "月": when.strftime("%m"),
    }
    vals = dict(base)
    for k, v in (values or {}).items():
        if v is None:
            continue
        s = str(v).strip()
        if s and s not in ("未知", "未提供", "None", "null", "NULL", "-", "—"):
            vals[k] = s

    def repl(m):
        key = m.group(1).strip()
        return str(vals.get(key, ""))

    out = _VAR.sub(repl, p)
    out = _MULTI_SEP.sub(lambda m: m.group(0)[0], out)
    out = _EDGE_SEP.sub("", out)
    out = re.sub(r"[_\-\s]*([（(])\s*", r"\1", out)
    out = re.sub(r"\s*([）)])\s*", r"\1", out)
    out = re.sub(r"[_\-\s]+", lambda m: m.group(0)[0], out)
    out = re.sub(r"[_\-\s]{2,}", lambda m: m.group(0)[0], out)
    out = _EDGE_SEP.sub("", out)
    return out


def build_filename(pattern, values, ext, max_stem=120, when=None):
    """生成最终文件名（含扩展名），扩展名不允许被模板改变。"""
    ext = str(ext or "").lower().lstrip(".")
    stem = render_pattern(pattern, values, when=when)
    stem = sanitize_component(stem, max_len=max_stem)
    if not ext:
        return stem
    return stem + "." + ext


def resolve_target(folder, subfolder_pattern="", values=None, when=None):
    """计算目标目录；任何越界都抛 ValueError。"""
    root = os.path.abspath(os.path.expandvars(os.path.expanduser(str(folder or "").strip())))
    if not root:
        raise ValueError("归档目录为空")
    sub = render_pattern(subfolder_pattern, values or {}, when=when) if subfolder_pattern else ""
    target = root
    if sub:
        # 子目录模板按 / 或 \ 分段，逐段清洗，拒绝盘符/上级目录
        for part in re.split(r"[\\/]+", sub):
            part = part.strip()
            if not part:
                continue
            if part in (".", "..") or ":" in part:
                raise ValueError("子目录模板包含非法路径：%s" % part)
            target = os.path.join(target, sanitize_component(part, max_len=80))
    target = os.path.normpath(target)
    try:
        common = os.path.commonpath([os.path.normcase(root), os.path.normcase(target)])
    except ValueError:
        raise ValueError("目标路径与归档根目录不在同一盘符")
    if os.path.normcase(common) != os.path.normcase(root):
        raise ValueError("目标路径超出归档根目录")
    return target


def unique_path(path, collision="rename"):
    """返回可用路径。collision: rename / overwrite / skip。"""
    path = os.path.abspath(path)
    if not os.path.exists(path):
        return path
    if collision == "overwrite":
        return path
    if collision == "skip":
        return None
    stem, ext = os.path.splitext(path)
    for i in range(2, 1000):
        candidate = "%s_%d%s" % (stem, i, ext)
        if not os.path.exists(candidate):
            return candidate
    raise ValueError("同名文件过多，无法生成新文件名")


def _pattern_regex(pattern):
    """把模板转成正则，捕获 {序号}；其余变量用非贪婪通配。"""
    parts = re.split(r"(\{[^{}]+\})", str(pattern or ""))
    out = ["^"]
    for part in parts:
        if part == "{序号}":
            out.append(r"(\d{1,4})")
        elif part.startswith("{") and part.endswith("}"):
            out.append(r".+?")
        elif part:
            out.append(re.escape(part))
    out.append("$")
    return re.compile("".join(out), re.IGNORECASE)


def next_sequence(folder, pattern, ext=""):
    """目标目录内符合模板的最大序号 + 1；模板无 {序号} 时返回 1。"""
    if "{序号}" not in str(pattern or ""):
        return 1
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        return 1
    rx = _pattern_regex(pattern)
    best = 0
    try:
        names = os.listdir(folder)
    except OSError:
        return 1
    for name in names:
        if ext and not name.lower().endswith("." + str(ext).lower().lstrip(".")):
            continue
        m = rx.match(os.path.splitext(name)[0])
        if not m:
            continue
        try:
            best = max(best, int(m.group(1)))
        except (TypeError, ValueError):
            continue
    return best + 1


def sample_values():
    return {
        "姓名": "张三",
        "应聘岗位": "Java开发工程师",
        "岗位编号": "JOB-2026-0001",
        "批次": "第1批",
        "学历": "本科",
        "学校": "苏州大学",
        "工作年限": "5",
        "电话": "13800138000",
        "邮箱": "zhangsan@example.com",
        "性别": "男",
        "现居地": "苏州",
        "来源": "BOSS直聘",
        "公司": "示例科技",
        "原文件名": "张三-Java开发-5年",
        "扩展名": "pdf",
    }


def human_size(n):
    try:
        n = int(n or 0)
    except Exception:
        return ""
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%.1f MB" % (n / 1024.0 / 1024.0)


def is_subpath(path, root):
    try:
        common = os.path.commonpath([os.path.normcase(os.path.abspath(root)),
                                     os.path.normcase(os.path.abspath(path))])
        return common == os.path.normcase(os.path.abspath(root))
    except Exception:
        return False
