# -*- coding: utf-8 -*-
"""AI 招聘助手 - Flask 主入口
兼容 Windows 7 SP1 + Python 3.8
"""
import os
import sys
import json
import re
import threading
import webbrowser
import time
import glob
import subprocess
from datetime import datetime, timedelta

from flask import Flask, request, jsonify, send_file, send_from_directory

import database
import config as cfg_mod
import ai_client
import matcher
import local_parser
import export_excel
import boss_repository
import boss_screening
import boss_report
import boss_flow
# V7.3：AI 招聘助手（配置 / 知识库 / 评分 / 自动回复 / 日志 / 联系方式）
from ai_assistant_api import create_blueprint
# V7.3：只读守卫 / 岗位同步 / 双来源渠道 / 恢复候选人
import boss_guard_core as G
from boss_v732_api import create_blueprint as create_v732_blueprint
# V7.4：简历下载归档 / 命名规则 / 收件箱
from resume_flow import create_blueprint as create_resume_blueprint

# ---------- 路径处理（兼容 PyInstaller 打包） ----------
def resource_path(rel):
    """打包后资源在 _MEIPASS 临时目录"""
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, rel)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel)


def app_dir():
    """数据目录：EXE 同目录（打包后）或源码目录（开发时）"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


BASE_DIR = app_dir()
STATIC_DIR = resource_path("static")
DB_PATH = os.path.join(BASE_DIR, "data.db")
ENV_PATH = os.path.join(BASE_DIR, ".env")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
EXPORT_DIR = os.path.join(BASE_DIR, "exports")
BOSS_SNAPSHOT_DIR = os.path.join(BASE_DIR, "boss_snapshots")
APP_VERSION = "7.4.0"
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(EXPORT_DIR, exist_ok=True)
os.makedirs(BOSS_SNAPSHOT_DIR, exist_ok=True)

db = database.DB(DB_PATH)
boss_repo = boss_repository.BossRepo(db)
app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="/static")
# V7.3：只新增路由与数据表，不改 V7.2 任何已有接口
app.register_blueprint(create_blueprint(db, lambda: cfg_mod.get_all_settings(db, ENV_PATH),
                                        BASE_DIR, APP_VERSION))
# V7.3：只新增路由，不改 V7.2 / V7.3 任何已有接口
app.register_blueprint(create_v732_blueprint(
    db, lambda: cfg_mod.get_all_settings(db, ENV_PATH), boss_repo, APP_VERSION))
# V7.4：简历收件箱；只新增路由/数据表，不改已有接口
app.register_blueprint(create_resume_blueprint(
    db, lambda: cfg_mod.get_all_settings(db, ENV_PATH), BASE_DIR, STATIC_DIR, APP_VERSION))


def get_cfg():
    return cfg_mod.get_all_settings(db, ENV_PATH)


def ok(data=None, **kw):
    r = {"success": True}
    if data is not None:
        r["data"] = data
    r.update(kw)
    return jsonify(r)


def fail(msg, code=400):
    return jsonify({"success": False, "error": str(msg)}), code


def period_range(period):
    """看板统计周期 → (date_from, date_to)，返回 YYYY-MM-DD 或 None"""
    today = datetime.now().date()
    if period == "today":
        return str(today), str(today)
    if period == "week":  # 本周（周一起）
        monday = today - timedelta(days=today.weekday())
        return str(monday), str(today)
    if period == "month":
        return str(today.replace(day=1)), str(today)
    if period == "lastmonth":
        first = today.replace(day=1)
        last = first - timedelta(days=1)
        return str(last.replace(day=1)), str(last)
    if period == "7d":
        return str(today - timedelta(days=6)), str(today)
    if period == "30d":
        return str(today - timedelta(days=29)), str(today)
    return None, None


# ---------- 页面 ----------
@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


# ---------- 设置 ----------
@app.route("/api/settings", methods=["GET"])
def get_settings():
    cfg = get_cfg()
    # 不回传完整 key，只回传掩码
    masked = dict(cfg)
    k = masked.get("deepseek_api_key") or ""
    masked["deepseek_api_key"] = ("****" + k[-4:]) if len(k) > 4 else ("****" if k else "")
    masked["has_key"] = bool(k)
    return ok(masked)


@app.route("/api/settings", methods=["PUT"])
def put_settings():
    d = request.get_json(force=True) or {}
    for k in ("deepseek_api_key", "deepseek_base_url", "deepseek_model",
              "ai_enabled", "ai_timeout", "threshold_strong", "threshold_normal",
              "company_name", "offer_exe_path", "offer_output_dir", "hidden_nav_pages",
              "resume_enabled", "resume_confirm", "resume_auto_import",
              "resume_duplicate", "resume_collision", "resume_allowed_ext",
              "resume_min_kb", "resume_ignore_keywords", "resume_move",
              "resume_scan_depth", "resume_import_status"):
        if k in d and d[k] is not None:
            # 掩码 key 不覆盖
            if k == "deepseek_api_key" and str(d[k]).startswith("****"):
                continue
            db.set_setting(k, d[k])
    return ok()


# =====================================================================
# V7：录用流程 / 信息自动填写程序联动
# =====================================================================
def _offer_exe_path():
    """找到信息自动填写程序。返回 (路径, 是否存在)。

    查找顺序：
      1. 系统设置里手工填写的路径；
      2. 同一交付包内的 02_信息自动填写V7.4/信息自动填写V7.4.exe；
      3. 平台目录下的 信息自动填写V7.2.exe（单目录部署）；
      4. 兼容旧版 V7.1 / V7.0 目录（便于平滑升级）。
    """
    cfg = get_cfg()
    configured = (cfg.get("offer_exe_path") or "").strip()
    candidates = []
    if configured:
        candidates.append(configured if os.path.isabs(configured)
                          else os.path.join(BASE_DIR, configured))
    for rel in (
        # V7.4 交付包
        "../02_信息自动填写V7.4/信息自动填写V7.4.exe",
        # V7.3 交付包
        "../02_信息自动填写V7.3/信息自动填写V7.3.exe",
        # 兼容 V7.2 目录
        "../02_信息自动填写V7.2/信息自动填写V7.2.exe",
        "../02_信息自动填写V7.2/信息自动填写V7.1.exe",
        "../02_信息自动填写V7.2/信息自动填写V7.2/信息自动填写V7.2.exe",
        "../02_信息自动填写V7.2/信息自动填写V7.2/信息自动填写V7.1.exe",
        "../02_信息自动填写V7.3/信息自动填写V7.3.exe",
        "../02_信息自动填写V7.3/信息自动填写V7.1.exe",
        "../信息自动填写V7.2/信息自动填写V7.2.exe",
        "信息自动填写V7.2.exe",
        "../信息自动填写V7.2.exe",
        # 兼容旧 V7.1 / V7.0 目录（平滑升级）
        "../02_信息自动填写V7.1/信息自动填写V7.1.exe",
        "../02_信息自动填写V7.1/信息自动填写V7.1/信息自动填写V7.1.exe",
        "../信息自动填写V7.1/信息自动填写V7.1.exe",
        "信息自动填写V7.1.exe",
        "../信息自动填写V7.1.exe",
        "../02_信息自动填写V7.0/信息自动填写V7.0.exe",
        "../信息自动填写V7.0/信息自动填写V7.0.exe",
        "信息自动填写V7.0.exe",
    ):
        candidates.append(os.path.normpath(os.path.join(BASE_DIR, rel)))
    for p in candidates:
        p = os.path.normpath(os.path.abspath(p))
        if os.path.isfile(p):
            return p, True
    return (os.path.normpath(os.path.abspath(candidates[0])) if candidates else ""), False


def _offer_output_dir():
    cfg = get_cfg()
    configured = (cfg.get("offer_output_dir") or "").strip()
    if configured:
        return os.path.normpath(configured if os.path.isabs(configured)
                                else os.path.join(BASE_DIR, configured))
    for rel in ("../02_信息自动填写V7.4/输出", "../02_信息自动填写V7.3/输出"):
        p = os.path.normpath(os.path.join(BASE_DIR, rel))
        if os.path.isdir(p):
            return p
    return os.path.normpath(os.path.join(BASE_DIR, "..", "02_信息自动填写V7.4", "输出"))


@app.route("/api/offer/info", methods=["GET"])
def offer_info():
    exe, exists = _offer_exe_path()
    out = _offer_output_dir()
    return ok({
        "version": APP_VERSION,
        "exe_path": exe,
        "exe_exists": exists,
        "output_dir": out,
        "output_exists": os.path.isdir(out),
        "records": db.count_offer_records(),
    })


@app.route("/api/offer/launch", methods=["POST"])
def offer_launch():
    """启动信息自动填写程序，并带入候选人 ID。"""
    d = request.get_json(force=True) or {}
    try:
        cid = int(d.get("candidate_id"))
    except Exception:
        return fail("缺少 candidate_id")
    c = db.get_candidate(cid)
    if not c:
        return fail("候选人不存在：%s" % cid)

    exe, exists = _offer_exe_path()
    out = _offer_output_dir()
    if not exists:
        msg = ("未找到信息自动填写程序。请在「系统设置 → 录用流程」填写路径。\n"
               "预期位置：%s" % exe)
        db.add_offer_record(cid, c.get("name"), "launch", "failed",
                            msg, out, exe)
        return fail(msg)

    try:
        creationflags = 0x00000008 if os.name == "nt" else 0  # DETACHED_PROCESS
        subprocess.Popen(
            [exe, "--candidate-id", str(cid)],
            cwd=os.path.dirname(exe),
            close_fds=True,
            creationflags=creationflags,
        )
        db.add_offer_record(cid, c.get("name"), "launch", "success",
                            "已启动信息自动填写程序", out, exe)
        db.log(cid, "录用流程", "启动信息填写程序")
        return ok({
            "candidate_id": cid,
            "candidate_name": c.get("name"),
            "exe_path": exe,
            "output_dir": out,
            "message": "已启动信息自动填写程序",
        })
    except Exception as e:
        msg = "启动失败：%s" % e
        db.add_offer_record(cid, c.get("name"), "launch", "failed", msg, out, exe)
        return fail(msg)


@app.route("/api/offer/records", methods=["GET"])
def offer_records():
    cid = request.args.get("candidate_id")
    try:
        cid = int(cid) if cid not in (None, "") else None
    except Exception:
        cid = None
    try:
        limit = int(request.args.get("limit", "50"))
    except Exception:
        limit = 50
    return ok(db.list_offer_records(cid, limit))


@app.route("/api/offer/files", methods=["GET"])
def offer_files():
    """按候选人姓名在输出目录里找已生成的文件。"""
    cid = request.args.get("candidate_id")
    try:
        cid = int(cid)
    except Exception:
        return fail("缺少 candidate_id")
    c = db.get_candidate(cid)
    if not c:
        return fail("候选人不存在")
    name = (c.get("name") or "").strip()
    out = _offer_output_dir()
    files = []
    if name and os.path.isdir(out):
        try:
            pattern = os.path.join(out, "**", "*%s*" % name)
            for p in glob.glob(pattern, recursive=True):
                if not os.path.isfile(p):
                    continue
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                files.append({
                    "name": os.path.basename(p),
                    "path": p,
                    "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                })
        except Exception:
            pass
    files.sort(key=lambda x: x.get("mtime") or "", reverse=True)
    return ok({"output_dir": out, "files": files[:50]})


@app.route("/api/offer/board", methods=["GET"])
def offer_board():
    """录用办理看板：待录用候选人 + 最近办理记录。"""
    pending = db.list_candidates({"status": "待录用"})
    hired = db.list_candidates({"status": "已录用"})
    brief = []
    for c in pending:
        brief.append({
            "id": c.get("id"), "name": c.get("name"),
            "intended_job": c.get("intended_job"),
            "salary_expect": c.get("salary_expect"),
            "education": c.get("education"),
            "updated_at": c.get("updated_at"),
        })
    return ok({
        "pending": brief,
        "hired_count": len(hired),
        "records": db.list_offer_records(limit=20),
        "exe_path": _offer_exe_path()[0],
        "exe_exists": _offer_exe_path()[1],
        "output_dir": _offer_output_dir(),
    })


@app.route("/api/offer/open-output", methods=["POST"])
def offer_open_output():
    out = _offer_output_dir()
    try:
        os.makedirs(out, exist_ok=True)
        if os.name == "nt":
            os.startfile(out)
        else:
            webbrowser.open("file://" + out)
        return ok({"output_dir": out})
    except Exception as e:
        return fail("打开输出目录失败：%s" % e)


# ---------- 岗位 ----------
@app.route("/api/jobs", methods=["GET"])
def list_jobs():
    return ok(db.list_jobs(request.args.get("status"), request.args.get("archived")))


@app.route("/api/jobs/next-no", methods=["GET"])
def next_job_no():
    """V7.2：新增岗位批次时预填下一个岗位编号（JOB-YYYY-NNNN）。"""
    return ok({"job_no": db.next_job_no(), "batch": "第1批"})


@app.route("/api/jobs", methods=["POST"])
def add_job():
    d = request.get_json(force=True) or {}
    if not (d.get("title") or "").strip():
        return fail("岗位名称不能为空")
    try:
        jid = db.add_job(d)
    except ValueError as e:
        return fail(str(e))
    return ok(db.get_job(jid))


@app.route("/api/jobs/<int:jid>", methods=["PUT"])
def update_job(jid):
    d = request.get_json(force=True) or {}
    try:
        db.update_job(jid, d)
    except ValueError as e:
        return fail(str(e))
    return ok(db.get_job(jid))


@app.route("/api/jobs/<int:jid>/archive", methods=["POST"])
def archive_job(jid):
    if not db.get_job(jid):
        return fail("岗位不存在", 404)
    db.archive_job(jid, True)
    return ok()


@app.route("/api/jobs/<int:jid>/unarchive", methods=["POST"])
def unarchive_job(jid):
    if not db.get_job(jid):
        return fail("岗位不存在", 404)
    db.archive_job(jid, False)
    return ok()


@app.route("/api/jobs/<int:jid>", methods=["DELETE"])
def del_job(jid):
    db.del_job(jid)
    return ok()


@app.route("/api/jobs/parse", methods=["POST"])
def parse_job():
    d = request.get_json(force=True) or {}
    text = (d.get("text") or "").strip()
    if not text:
        return fail("请提供岗位描述文本")
    cfg = get_cfg()
    use_ai = cfg.get("ai_enabled") == "1" and (cfg.get("deepseek_api_key") or "").strip()
    if use_ai:
        try:
            data = ai_client.chat_json(cfg, ai_client.JD_PARSE_PROMPT, text)
            return ok({"fields": data, "mode": "deepseek"})
        except ai_client.AIError as e:
            # AI 失败回退本地解析，并告知用户
            data = local_parser.parse_job_text(text)
            return ok({"fields": data, "mode": "local", "warning": str(e)})
    data = local_parser.parse_job_text(text)
    return ok({"fields": data, "mode": "local"})


# ---------- 候选人 ----------
@app.route("/api/candidates", methods=["GET"])
def list_candidates():
    filters = {k: request.args.get(k) for k in
               ("status", "match_result", "intended_job", "education", "english_level",
                "location", "gender", "name", "school", "skills", "phone", "wechat",
                "email", "notes", "source", "score_min", "score_max", "years_min",
                "years_max", "keyword", "date_from", "date_to", "order", "archived")}
    filters = {k: v for k, v in filters.items() if v not in (None, "")}
    return ok(db.list_candidates(filters))


@app.route("/api/candidates", methods=["POST"])
def add_candidate():
    d = request.get_json(force=True) or {}
    if not (d.get("name") or "").strip():
        return fail("姓名不能为空")
    cid = db.add_candidate(d)
    return ok(db.get_candidate(cid))


@app.route("/api/candidates/<int:cid>", methods=["GET"])
def get_candidate(cid):
    c = db.get_candidate(cid)
    if not c:
        return fail("候选人不存在", 404)
    c["logs"] = db.get_logs(cid)
    return ok(c)


@app.route("/api/candidates/<int:cid>", methods=["PUT"])
def update_candidate(cid):
    d = request.get_json(force=True) or {}
    db.update_candidate(cid, d)
    return ok(db.get_candidate(cid))


@app.route("/api/candidates/<int:cid>", methods=["DELETE"])
def del_candidate(cid):
    db.del_candidate(cid)
    return ok()


@app.route("/api/candidates/<int:cid>/archive", methods=["POST"])
def archive_candidate(cid):
    if not db.get_candidate(cid):
        return fail("候选人不存在", 404)
    db.archive_candidate(cid, True)
    return ok()


@app.route("/api/candidates/<int:cid>/unarchive", methods=["POST"])
def unarchive_candidate(cid):
    if not db.get_candidate(cid):
        return fail("候选人不存在", 404)
    db.archive_candidate(cid, False)
    return ok()


@app.route("/api/interviews", methods=["GET"])
def interviews():
    """面试日程：按月份返回拟面试安排（YYYY-MM，默认当月）"""
    month = request.args.get("month") or datetime.now().strftime("%Y-%m")
    if not re.match(r"^\d{4}-\d{2}$", month):
        return fail("月份格式应为 YYYY-MM")
    return ok({"month": month, "items": db.list_interviews(month)})


@app.route("/api/candidates/<int:cid>/experiences", methods=["POST"])
def refresh_experiences(cid):
    """对已有候选人用 AI 重新整理工作/项目经历（需候选人原始文本）"""
    c = db.get_candidate(cid)
    if not c:
        return fail("候选人不存在", 404)
    text = (c.get("raw_text") or "").strip()
    if not text:
        return fail("该候选人没有原始文本，无法 AI 整理经历；请先在编辑中补充原始文本")
    cfg = get_cfg()
    use_ai = cfg.get("ai_enabled") == "1" and (cfg.get("deepseek_api_key") or "").strip()
    if use_ai:
        try:
            data = ai_client.chat_json(cfg, ai_client.CANDIDATE_PARSE_PROMPT, text[:8000])
        except ai_client.AIError:
            data = local_parser.parse_candidate_text(text)
    else:
        data = local_parser.parse_candidate_text(text)
    _norm_exp(data)
    upd = {
        "work_experience": data.get("work_experience") or "[]",
        "project_experience": data.get("project_experience") or "[]",
    }
    db.update_candidate(cid, upd, operator="系统")
    db.log(cid, "整理经历", "AI 整理工作/项目经历")
    return ok(upd)


def _confirm_intent(cfg, text, fields):
    """解析后结合岗位库确认意向岗位；返回 (fields, hint)"""
    jobs = db.list_jobs()
    pick, src = matcher.suggest_intended_job(cfg, text, fields, jobs)
    hint = ""
    if pick:
        fields["intended_job"] = pick
        if src == "library":
            hint = f"已根据岗位库确认意向岗位：{pick}"
        elif src == "ai":
            hint = f"AI 建议意向岗位：{pick}"
    _norm_exp(fields)
    return fields, hint


def _norm_exp(fields):
    """把 work_experience / project_experience 统一序列化为 JSON 字符串（前端直接展示）"""
    for k in ("work_experience", "project_experience"):
        v = fields.get(k)
        if isinstance(v, list):
            fields[k] = json.dumps(v, ensure_ascii=False)
        elif v in (None, ""):
            fields[k] = "[]"
    return fields


@app.route("/api/candidates/parse", methods=["POST"])
def parse_candidate():
    d = request.get_json(force=True) or {}
    text = (d.get("text") or "").strip()
    if not text:
        return fail("请提供候选人文本")
    cfg = get_cfg()
    use_ai = cfg.get("ai_enabled") == "1" and (cfg.get("deepseek_api_key") or "").strip()
    if use_ai:
        try:
            data = ai_client.chat_json(cfg, ai_client.CANDIDATE_PARSE_PROMPT, text)
            fields, hint = _confirm_intent(cfg, text, data)
            return ok({"fields": fields, "mode": "deepseek", "intent_hint": hint})
        except ai_client.AIError as e:
            data = local_parser.parse_candidate_text(text)
            fields, hint = _confirm_intent(cfg, text, data)
            return ok({"fields": fields, "mode": "local", "warning": str(e), "intent_hint": hint})
    data = local_parser.parse_candidate_text(text)
    fields, hint = _confirm_intent(cfg, text, data)
    return ok({"fields": fields, "mode": "local", "intent_hint": hint})


@app.route("/api/candidates/upload", methods=["POST"])
def upload_resume():
    """上传简历文件（txt/md 文本直读；pdf/docx 提示用粘贴）"""
    if "file" not in request.files:
        return fail("未收到文件")
    f = request.files["file"]
    if not f.filename:
        return fail("文件名为空")
    ext = os.path.splitext(f.filename)[1].lower()
    text = ""
    if ext in (".txt", ".md"):
        raw = f.read()
        for enc in ("utf-8", "gbk", "gb18030"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
    elif ext == ".pdf":
        text = _extract_pdf(f)
    elif ext == ".docx":
        text = _extract_docx(f)
    else:
        return fail(f"暂不支持 {ext} 格式，请使用「粘贴文本」方式")
    if not text.strip():
        return fail("未能从文件中提取到文字，请改用「粘贴文本」")
    # 保存原文件
    save_path = os.path.join(UPLOAD_DIR, f"{int(time.time())}_{f.filename}")
    f.seek(0)
    f.save(save_path)
    db.add_import_log("简历上传", f.filename, 1)
    # 直接复用解析逻辑
    cfg = get_cfg()
    use_ai = cfg.get("ai_enabled") == "1" and (cfg.get("deepseek_api_key") or "").strip()
    if use_ai:
        try:
            data = ai_client.chat_json(cfg, ai_client.CANDIDATE_PARSE_PROMPT, text[:8000])
            fields, hint = _confirm_intent(cfg, text, data)
            return ok({"fields": fields, "mode": "deepseek", "raw_text": text[:20000], "intent_hint": hint})
        except ai_client.AIError as e:
            data = local_parser.parse_candidate_text(text)
            fields, hint = _confirm_intent(cfg, text, data)
            return ok({"fields": fields, "mode": "local", "raw_text": text[:20000], "warning": str(e), "intent_hint": hint})
    data = local_parser.parse_candidate_text(text)
    fields, hint = _confirm_intent(cfg, text, data)
    return ok({"fields": fields, "mode": "local", "raw_text": text[:20000], "intent_hint": hint})


def _extract_pdf(f):
    try:
        import pdfplumber
        with pdfplumber.open(f) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    except ImportError:
        try:
            from pypdf import PdfReader
            r = PdfReader(f)
            return "\n".join((p.extract_text() or "") for p in r.pages)
        except Exception:
            return ""
    except Exception:
        return ""


def _extract_docx(f):
    try:
        import docx
        d = docx.Document(f)
        return "\n".join(p.text for p in d.paragraphs)
    except Exception:
        return ""


# ---------- 匹配 ----------
@app.route("/api/candidates/<int:cid>/match", methods=["POST"])
def match_candidate(cid):
    c = db.get_candidate(cid)
    if not c:
        return fail("候选人不存在", 404)
    d = request.get_json(force=True) or {}
    jid = d.get("job_id")
    job = db.get_job(jid) if jid else None
    if not job:
        # 没指定岗位：用意向岗位名在岗位池里找
        jobs = db.list_jobs()
        ij = (c.get("intended_job") or "")
        job = next((j for j in jobs if j["title"] and (j["title"] in ij or ij in j["title"])), None)
        if not job and jobs:
            job = jobs[0]
    if not job:
        return fail("岗位池为空，请先到「岗位管理」新增岗位")
    cfg = get_cfg()
    result = matcher.match(cfg, c, job, use_ai=True)
    analysis_text = json.dumps(result["analysis"], ensure_ascii=False)
    db.update_candidate(cid, {
        "match_score": result["score"],
        "match_result": result["result"],
        "match_analysis": analysis_text,
        "intended_job": c.get("intended_job") or job["title"],
    }, operator="系统")
    db.set_candidate_job_match(cid, job["id"], result["score"], result["result"], analysis_text)
    db.log(cid, "AI匹配", f"岗位「{job['title']}」得分 {result['score']}（{result['result']}）")
    return ok({"score": result["score"], "result": result["result"],
               "analysis": result["analysis"], "ai_used": result["ai_used"],
               "job_title": job["title"]})


# ---------- 话术 ----------
@app.route("/api/candidates/<int:cid>/talk", methods=["POST"])
def gen_talk(cid):
    c = db.get_candidate(cid)
    if not c:
        return fail("候选人不存在", 404)
    cfg = get_cfg()
    d = request.get_json(force=True) or {}
    jid = d.get("job_id")
    job = db.get_job(jid) if jid else None
    if not job:
        jobs = db.list_jobs()
        ij = (c.get("intended_job") or "")
        job = next((j for j in jobs if j["title"] and (j["title"] in ij or ij in j["title"])), None)
    company = cfg.get("company_name") or ""
    company_part = f"，来自{company}" if company else ""
    prompt = ai_client.TALK_PROMPT.replace("{company}", company_part)
    prompt = prompt.replace("{job}", matcher._fmt_job(job) if job else "（未指定岗位）")
    prompt = prompt.replace("{candidate}", matcher._fmt_cand(c))
    try:
        text = ai_client.chat(cfg, "你是一名招聘 HR。", prompt, json_mode=False)
        db.log(cid, "生成话术", "AI 生成首轮沟通话术")
        return ok({"talk": text.strip()})
    except ai_client.AIError as e:
        return fail(str(e))


# ---------- 总览 ----------
@app.route("/api/overview", methods=["GET"])
def overview():
    period = request.args.get("period") or "all"
    date_from, date_to = period_range(period)
    filters = {k: request.args.get(k) for k in ("status", "intended_job", "keyword")}
    filters = {k: v for k, v in filters.items() if v not in (None, "")}
    if date_from:
        filters["date_from"] = date_from
    if date_to:
        filters["date_to"] = date_to
    data = db.overview(filters)
    data["period"] = period
    data["date_from"] = date_from
    data["date_to"] = date_to
    return ok(data)


@app.route("/api/overview/advice", methods=["POST"])
def overview_advice():
    cfg = get_cfg()
    data = db.overview()
    summary = json.dumps(data["status_count"], ensure_ascii=False) + \
        f"\n总候选人: {data['total_candidates']}, 岗位数: {data['total_jobs']}"
    try:
        text = ai_client.chat(cfg, "你是一名招聘数据分析助手。",
                              ai_client.OVERVIEW_PROMPT.replace("{data}", summary),
                              json_mode=False)
        return ok({"advice": text.strip()})
    except ai_client.AIError as e:
        return fail(str(e))


# ---------- 导出 / 导入 ----------
@app.route("/api/export/candidates", methods=["GET"])
def export_candidates():
    filters = {k: request.args.get(k) for k in
               ("status", "match_result", "intended_job", "education", "english_level",
                "location", "gender", "name", "school", "skills", "phone", "wechat",
                "email", "notes", "source", "score_min", "score_max", "years_min",
                "years_max", "keyword", "date_from", "date_to", "archived")}
    filters = {k: v for k, v in filters.items() if v not in (None, "")}
    cands = db.list_candidates(filters)
    fname = export_excel.default_filename()
    fpath = os.path.join(EXPORT_DIR, fname)
    export_excel.export_candidates(cands, fpath)
    return send_file(fpath, as_attachment=True, download_name=fname)


@app.route("/api/export/jobs", methods=["GET"])
def export_jobs():
    # 与人才库一致：按当前视图导出（默认只导未归档岗位，archived=1 导已归档）
    jobs = db.list_jobs(None, request.args.get("archived") or "0")
    fname = f"岗位管理_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    fpath = os.path.join(EXPORT_DIR, fname)
    export_excel.export_jobs(jobs, fpath)
    return send_file(fpath, as_attachment=True, download_name=fname)


STATUS_LIST = ["待联系", "待推荐", "待部门反馈", "待面试", "面试中", "待录用", "已录用", "已拒绝", "不通过"]


def _clean_status(v):
    v = (v or "").strip()
    return v if v in STATUS_LIST else "待联系"


def _to_int(v):
    try:
        return int(float(str(v).strip()))
    except Exception:
        return None


@app.route("/api/import/candidates", methods=["POST"])
def import_candidates():
    """Excel 导入人才库：表头中英文自适应，逐行确认意向岗位并匹配评分（有 Key 时前 N 行走 AI）"""
    if "file" not in request.files:
        return fail("未收到文件")
    f = request.files["file"]
    if not f.filename:
        return fail("文件名为空")
    records, err = export_excel.read_excel_rows(f)
    if err:
        return fail(err)
    rows = export_excel.to_field(records, export_excel.CAND_HEADER_MAP)
    cfg = get_cfg()
    jobs = db.list_jobs()
    # V7.2：Excel 可写「岗位编号」列，把候选人直接归到对应招聘批次
    all_jobs = db.list_jobs(None, "all")
    job_no_map = {
        str(j.get("job_no") or "").strip(): j["id"]
        for j in all_jobs if str(j.get("job_no") or "").strip()
    }
    use_ai = cfg.get("ai_enabled") == "1" and (cfg.get("deepseek_api_key") or "").strip()
    ai_budget = 20 if use_ai else 0  # AI 逐行匹配较慢，限前 20 行，其余走规则
    imported, skipped, errors, ai_cnt, rule_cnt = 0, 0, [], 0, 0
    for row in rows:
        d = row["fields"]
        name = str(d.get("name") or "").strip()
        if not name:
            skipped += 1
            errors.append("缺少姓名的行已跳过")
            continue
        # V7.2：优先用 Excel 里的「岗位编号」精确归属招聘批次
        jn = str(d.pop("job_no", "") or "").strip()
        if jn and jn in job_no_map:
            d["job_id"] = job_no_map[jn]
        for k in ("years_exp", "match_score"):
            if k in d and d[k] not in (None, ""):
                d[k] = _to_int(d[k])
        if "headcount" in d and d["headcount"] not in (None, ""):
            d["headcount"] = _to_int(d["headcount"])
        d["status"] = _clean_status(d.get("status"))
        d["source"] = "Excel导入"
        # 结合岗位库确认意向岗位
        pick, _src = matcher.suggest_intended_job(cfg, row["text"], d, jobs)
        if pick:
            d["intended_job"] = pick
        # V7.2：未写编号时，按意向岗位（可含岗位编号）自动归到最早的匹配批次
        if not d.get("job_id"):
            ij = str(d.get("intended_job") or "")
            if ij:
                for jj in all_jobs:
                    jno = str(jj.get("job_no") or "").strip()
                    t = str(jj.get("title") or "")
                    if (jno and jno in ij) or (t and (t in ij or ij in t)):
                        d["job_id"] = jj["id"]
                        break
        # 匹配评分：优先意向岗位对应岗位，否则岗位池第一个
        job = None
        ij = d.get("intended_job") or ""
        for j in jobs:
            if j["title"] and (j["title"] in ij or ij in j["title"]):
                job = j
                break
        if not job and jobs:
            job = jobs[0]
        if job:
            want_ai = ai_budget > 0
            result = matcher.match(cfg, d, job, use_ai=want_ai)
            if want_ai:
                ai_budget -= 1
                ai_cnt += 1
            else:
                rule_cnt += 1
            d["match_score"] = result["score"]
            d["match_result"] = result["result"]
            d["match_analysis"] = json.dumps(result["analysis"], ensure_ascii=False)
        # 补默认经历空数组
        for k in ("work_experience", "project_experience"):
            if k not in d or d[k] in (None, ""):
                d[k] = "[]"
        try:
            db.add_candidate(d)
            imported += 1
        except Exception as e:
            skipped += 1
            errors.append(f"{name}: {e}")
    db.add_import_log("Excel导入在途候选人", f.filename, imported)
    return ok({"imported": imported, "skipped": skipped, "errors": errors[:20],
               "ai_matched": ai_cnt, "rule_matched": rule_cnt})


@app.route("/api/import/jobs", methods=["POST"])
def import_jobs():
    """V7.2 Excel 导入岗位批次。

    去重口径变化：不再按「岗位名称」去重（同一岗位不同批次必须允许共存），
    改为按「岗位编号」优先、无编号时按「岗位名称 + 招聘批次」组合去重。
    未填编号的行由数据库自动分配 JOB-YYYY-NNNN。
    """
    if "file" not in request.files:
        return fail("未收到文件")
    f = request.files["file"]
    if not f.filename:
        return fail("文件名为空")
    records, err = export_excel.read_excel_rows(f)
    if err:
        return fail(err)
    rows = export_excel.to_field(records, export_excel.JOB_HEADER_MAP)
    # 去重时把已归档岗位也算上，避免重复导入
    existing_rows = db.list_jobs(None, "all")
    existing_no = {
        str(j.get("job_no") or "").strip() for j in existing_rows
        if str(j.get("job_no") or "").strip()
    }
    existing_pair = {
        (str(j.get("title") or "").strip(), str(j.get("batch") or "").strip())
        for j in existing_rows
    }
    imported, dup, errors = 0, 0, []
    for row in rows:
        d = row["fields"]
        title = str(d.get("title") or "").strip()
        if not title:
            errors.append("缺少岗位名称的行已跳过")
            continue
        no = str(d.get("job_no") or "").strip()
        batch = str(d.get("batch") or "").strip()
        if no and no in existing_no:
            dup += 1
            continue
        if not no and (title, batch) in existing_pair:
            dup += 1
            continue
        if d.get("headcount") not in (None, ""):
            d["headcount"] = _to_int(d["headcount"])
        # 归档列容错：1/是/已归档 → 1，其余 → 0
        av = str(d.get("archived") or "").strip().lower()
        d["archived"] = 1 if av in ("1", "是", "已归档", "true", "yes") else 0
        d["status"] = d.get("status") or "招聘中"
        d["job_no"] = no or None
        d["batch"] = batch or "第1批"
        try:
            db.add_job(d)
            if no:
                existing_no.add(no)
            existing_pair.add((title, d["batch"]))
            imported += 1
        except Exception as e:
            errors.append(f"{title}: {e}")
    db.add_import_log("Excel导入岗位", f.filename, imported)
    return ok({"imported": imported, "duplicated": dup, "errors": errors[:20]})


# ================= V5.3 BOSS 招聘（只读筛选） =================
def _map_applied_job(title):
    """V7.3 FR-23：会话头部「沟通职位」→ 当前在招的最新批次 job_id。"""
    t = str(title or "").strip()
    if not t:
        return None
    for r in db.q("SELECT id,title FROM jobs WHERE archived=0 ORDER BY id DESC"):
        jt = str(r.get("title") or "").strip()
        if jt and (jt in t or t in jt):
            return r["id"]
    return None


def _boss_filters(task):
    try:
        return json.loads(task.get("filters_json") or "{}")
    except Exception:
        return {}


def _boss_process(task, job, cand_list, run_id, use_ai=False):
    """处理一批 BOSS 候选人：入库、黑名单、评分、话术草稿；不发送消息。"""
    cfg = get_cfg()
    filters = _boss_filters(task)
    ai_budget = 8 if use_ai else 0
    out = []
    for c in (cand_list or [])[:200]:
        if not isinstance(c, dict):
            continue
        cid = boss_repo.upsert_candidate(task["id"], task["job_id"], c)
        upd = {}
        for k in ("resume_text", "phone", "wechat", "email"):
            if c.get(k):
                upd[k] = c[k]
        if c.get("resume_pass") not in (None, ""):
            upd["resume_pass"] = 1 if c.get("resume_pass") else 0
        if upd:
            boss_repo.update_candidate(cid, upd)
        cand = boss_repo.get_candidate(cid)
        # ---- V7.3：按 source_channel 四路分流，取代 V7.2 的 chat 硬跳过（B1）----
        channel = (c.get("source_channel") or cand.get("source_channel") or
                   G.classify_channel({
                       "source_page": c.get("source_page") or cand.get("source_page"),
                       "tab": c.get("tab"),
                       "unread": c.get("unread") if c.get("unread") is not None
                       else cand.get("unread"),
                       "has_new_greeting_tag": c.get("has_new_greeting_tag"),
                       "has_resume_card": c.get("has_resume_card"),
                       "applied_job": c.get("applied_job"),
                       "delivered_at": c.get("delivered_at"),
                       "resume_text": c.get("resume_text") or cand.get("resume_text"),
                   }))
        ledger = {"source_channel": channel,
                  "first_seen_at": cand.get("first_seen_at") or database.now()}
        for k in ("delivered_at", "applied_job", "last_them_msg_at"):
            if c.get(k) is not None:
                ledger[k] = c[k]
        if c.get("unread") is not None:
            ledger["inbox_unread"] = c["unread"]
        boss_repo.update_candidate(cid, ledger)
        cand = boss_repo.get_candidate(cid)

        # FR-23：会话「沟通职位」自动映射到当前在招批次
        if channel == "delivered" and c.get("applied_job"):
            mapped_jid = _map_applied_job(c.get("applied_job"))
            if mapped_jid and mapped_jid != cand.get("job_id"):
                db.exe("UPDATE boss_candidates SET job_id=? WHERE id=?",
                       (mapped_jid, cid))
                cand = boss_repo.get_candidate(cid)

        if channel == "unknown":
            # D7：老会话 / 信号不足 → 只入库不处理，进前端「待确认来源」区，
            # 绝不误发「已收到您的投递」响应话术。
            sender = c.get("last_sender") or cand.get("last_sender") or "them"
            unread = c.get("unread") if c.get("unread") is not None else cand.get("unread")
            try:
                unread = int(unread or 0)
            except Exception:
                unread = 0
            st = "contacted" if (sender == "me" and unread <= 0) else "pending_reply"
            boss_repo.update_candidate(cid, {
                "status": st, "decision": "review", "match_score": None,
                "greeting": "", "score_stage": "unknown",
                "reason_json": {"source": "unknown",
                                "warnings": [G.channel_reason(c)]},
                "last_message": c.get("last_message") or cand.get("last_message"),
                "last_time": c.get("last_time") or cand.get("last_time"),
                "last_sender": sender, "unread": unread})
            out.append({"id": cid, "name": cand.get("name"), "score": None,
                        "decision": "review", "status": st, "channel": "unknown"})
            continue
        bid = cand.get("boss_id")
        if bid and boss_repo.is_blacklisted(bid):
            boss_repo.update_candidate(cid, {
                "decision": "skip", "status": "blocked", "match_score": 0,
                "reason_json": {"warnings": ["命中黑名单"]}})
            out.append({"id": cid, "name": cand.get("name"), "score": 0,
                        "decision": "skip", "status": "blocked"})
            continue
        # 已通过/已导入/已拒绝的推荐候选人，重扫时不要被打回 scored
        keep_status = cand.get("status") if cand.get("status") in (
            "approved", "rejected", "imported", "blocked") else None
        use = ai_budget > 0
        if use:
            ai_budget -= 1
        try:
            res = boss_screening.screen(
                cfg, job, cand, filters, use_ai=use,
                template=task.get("greeting_template") or "")
        except Exception as e:
            boss_repo.add_event(run_id, task["id"], "error", "screen",
                                "评分失败: %s" % e)
            res = {"score": 0, "decision": "review", "greeting": "",
                   "reasons": {"warnings": ["评分异常: %s" % e]}}
        st = keep_status or ("scored" if res["decision"] != "skip" else "skipped")
        stage = "resume" if (cand.get("resume_text") or "").strip() else "card"
        if channel == "delivered":
            stage = "resume"          # FR-22：简历随手可读，全量精筛
        # FR-24/26/27：按渠道生成差异化话术草稿（仅草稿，永不自动发送）
        greeting = res.get("greeting") or ""
        reasons = dict(res.get("reasons") or {})
        if channel == "delivered":
            score = res.get("score") or 0
            if score >= 80:
                kind, route = "delivered", "高匹配→推进草稿"
            elif score >= 60:
                kind, route = "delivered", "中匹配→人工复核"
            else:
                kind, route = "polite_reject", "低匹配→礼貌婉拒草稿（D8）"
            greeting = G.reply_template(kind, {"name": cand.get("name") or ""})
            reasons["channel_route"] = route
        elif channel == "revived":
            greeting = G.reply_template("revive", {
                "name": cand.get("name") or "",
                "history_summary": cand.get("last_message") or "",
                "new_opportunity": "新批次"})
            reasons["channel_route"] = "恢复→承认历史 + 退出选项"
        elif not greeting:
            greeting = G.reply_template("greet", {"name": cand.get("name") or ""})
            reasons["channel_route"] = "推荐→破冰打招呼草稿"
        boss_repo.update_candidate(cid, {
            "match_score": res.get("score"), "decision": res.get("decision"),
            "reason_json": reasons, "source_channel": channel,
            "greeting": greeting, "status": st,
            "source_page": c.get("source_page") or cand.get("source_page") or "recommend",
            "score_stage": stage})
        out.append({"id": cid, "name": cand.get("name"), "score": res.get("score"),
                    "decision": res.get("decision"), "status": st,
                    "channel": channel, "channel_route": reasons.get("channel_route")})
    boss_repo.add_event(run_id, task["id"], "info", "ingest",
                        "处理 %d 位候选人" % len(out))
    return out


@app.route("/api/boss/tasks", methods=["GET"])
def boss_tasks():
    tasks = boss_repo.list_tasks()
    for t in tasks:
        t["stats"] = boss_repo.stats(t["id"])
    return ok(tasks)


@app.route("/api/boss/tasks", methods=["POST"])
def boss_task_add():
    d = request.get_json(force=True) or {}
    if not d.get("job_id"):
        return fail("请选择岗位")
    if not db.get_job(_to_int(d.get("job_id"))):
        return fail("岗位不存在")
    d["job_id"] = _to_int(d.get("job_id"))
    tid = boss_repo.create_task(d)
    return ok(boss_repo.get_task(tid))


@app.route("/api/boss/tasks/<int:tid>", methods=["PUT"])
def boss_task_update(tid):
    d = request.get_json(force=True) or {}
    if not boss_repo.get_task(tid):
        return fail("任务不存在", 404)
    if d.get("job_id") is not None:
        d["job_id"] = _to_int(d.get("job_id"))
    boss_repo.update_task(tid, d)
    return ok(boss_repo.get_task(tid))


@app.route("/api/boss/tasks/<int:tid>", methods=["DELETE"])
def boss_task_del(tid):
    boss_repo.del_task(tid)
    return ok()


@app.route("/api/boss/tasks/<int:tid>/run", methods=["POST"])
def boss_run_start(tid):
    task = boss_repo.get_task(tid)
    if not task:
        return fail("任务不存在", 404)
    rid = boss_repo.create_run(tid)
    boss_repo.add_event(rid, tid, "info", "start", "只读筛选开始")
    return ok({"run_id": rid, "task": task})


@app.route("/api/boss/ingest", methods=["POST"])
def boss_ingest():
    d = request.get_json(force=True) or {}
    task = boss_repo.get_task(_to_int(d.get("task_id")))
    if not task:
        return fail("任务不存在")
    job = db.get_job(task["job_id"])
    if not job:
        return fail("岗位不存在或已删除")
    cands = d.get("candidates") or []
    if not isinstance(cands, list) or not cands:
        return fail("没有候选人数据")
    run_id = _to_int(d.get("run_id"))
    if not run_id:
        run_id = boss_repo.create_run(task["id"])
    items = _boss_process(task, job, cands, run_id, bool(d.get("use_ai")))
    return ok({"run_id": run_id, "count": len(items), "items": items})


@app.route("/api/boss/resume", methods=["POST"])
def boss_resume():
    d = request.get_json(force=True) or {}
    cand = None
    if d.get("candidate_id"):
        cand = boss_repo.get_candidate(_to_int(d.get("candidate_id")))
    if not cand and d.get("task_id") and d.get("boss_id"):
        cand = boss_repo.find_by_boss_id(_to_int(d.get("task_id")), str(d.get("boss_id")))
    if not cand and d.get("task_id") and d.get("name"):
        cand = boss_repo.find_by_name(_to_int(d.get("task_id")), str(d.get("name")))
    if not cand:
        return fail("候选人不存在（请先扫描聊天/推荐列表，或点选该候选人）", 404)
    task = boss_repo.get_task(cand["task_id"])
    job = db.get_job(cand["job_id"]) if cand.get("job_id") else None
    upd = {}
    for k in ("resume_text", "phone", "wechat", "email"):
        if d.get(k):
            upd[k] = d[k]
    if d.get("resume_pass") is not None:
        upd["resume_pass"] = 1 if d.get("resume_pass") else 0
    if not upd.get("phone") and upd.get("resume_text"):
        m = re.search(r"1[3-9]\d{9}", upd["resume_text"])
        if m:
            upd["phone"] = m.group(0)
    if not upd.get("email") and upd.get("resume_text"):
        m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", upd["resume_text"])
        if m:
            upd["email"] = m.group(0)
    if upd:
        upd["score_stage"] = "resume"
        upd["resume_opened_at"] = database.now()
        boss_repo.update_candidate(cand["id"], upd)
    if task and job:
        res = boss_screening.screen(
            get_cfg(), job, boss_repo.get_candidate(cand["id"]),
            _boss_filters(task), use_ai=False,
            template=task.get("greeting_template") or "")
        boss_repo.update_candidate(cand["id"], {
            "match_score": res.get("score"), "decision": res.get("decision"),
            "reason_json": res.get("reasons") or {},
            "greeting": res.get("greeting") or "",
            "score_stage": "resume" if (d.get("resume_text") or "").strip() else "card",
            "status": "scored" if res.get("decision") != "skip" else "skipped"})
    return ok(boss_repo.get_candidate(cand["id"]))


@app.route("/api/boss/candidates/<int:cid>/resume/start", methods=["POST"])
def boss_resume_start(cid):
    """Standard 模式：打开简历前占额度；真正点击由用户在 BOSS 前台触发。"""
    c = boss_repo.get_candidate(cid)
    if not c:
        return fail("候选人不存在", 404)
    if (c.get("resume_text") or "").strip():
        return fail("这份简历已经采集过了；如需更新，请手动打开后点插件「采集当前简历」")
    task = boss_repo.get_task(c["task_id"])
    allow, msg, meta = boss_flow.claim_resume(boss_repo, task, c)
    if not allow:
        return fail(msg)
    return ok({
        "allow": True,
        "candidate": {
            "id": c["id"], "boss_id": c.get("boss_id"), "name": c.get("name"),
            "source_page": c.get("source_page"), "job_id": c.get("job_id"),
            "frame_url": c.get("frame_url"), "page_url": c.get("page_url"),
        },
        "limits": meta,
    })


@app.route("/api/boss/actions", methods=["POST"])
def boss_action_add():
    d = request.get_json(force=True) or {}
    task = boss_repo.get_task(_to_int(d.get("task_id")))
    if not task:
        return fail("任务不存在", 404)
    cid = _to_int(d.get("candidate_id"))
    run_id = _to_int(d.get("run_id")) or boss_repo.latest_run_id(task["id"])
    action = re.sub(r"[^a-zA-Z0-9_-]", "", str(d.get("action") or ""))[:40]
    result = re.sub(r"[^a-zA-Z0-9_-]", "", str(d.get("result") or ""))[:40]
    if not action:
        return fail("action 不能为空")
    boss_flow.record(boss_repo, task["id"], cid, run_id, action, result or "ok",
                     str(d.get("detail") or "")[:500])
    return ok({"recorded": True})


@app.route("/api/boss/candidates/<int:cid>/locate", methods=["POST"])
def boss_candidate_locate(cid):
    c = boss_repo.get_candidate(cid)
    if not c:
        return fail("候选人不存在", 404)
    boss_repo.update_candidate(cid, {"locate_state": "requested",
                                     "last_action_at": database.now()})
    return ok({
        "id": c["id"], "boss_id": c.get("boss_id"), "name": c.get("name"),
        "source_page": c.get("source_page"), "page_url": c.get("page_url"),
        "frame_url": c.get("frame_url"),
    })


@app.route("/api/boss/candidates/<int:cid>/prefill", methods=["POST"])
def boss_candidate_prefill(cid):
    c = boss_repo.get_candidate(cid)
    if not c:
        return fail("候选人不存在", 404)
    boss_repo.update_candidate(cid, {"greet_state": "prepared",
                                     "last_action_at": database.now()})
    return ok({
        "id": c["id"], "boss_id": c.get("boss_id"), "name": c.get("name"),
        "greeting": c.get("greeting") or "", "source_page": c.get("source_page"),
    })


@app.route("/api/boss/queue", methods=["GET"])
def boss_queue():
    return ok(boss_repo.list_candidates(
        _to_int(request.args.get("task_id")),
        request.args.get("status") or None,
        request.args.get("decision") or None,
        _to_int(request.args.get("limit")) or 500))


@app.route("/api/boss/candidates/<int:cid>", methods=["GET"])
def boss_candidate_get(cid):
    c = boss_repo.get_candidate(cid)
    if not c:
        return fail("候选人不存在", 404)
    return ok(c)


@app.route("/api/boss/candidates/<int:cid>/rescreen", methods=["POST"])
def boss_candidate_rescreen(cid):
    c = boss_repo.get_candidate(cid)
    if not c:
        return fail("候选人不存在", 404)
    task = boss_repo.get_task(c["task_id"])
    job = db.get_job(c["job_id"]) if c.get("job_id") else None
    if not task or not job:
        return fail("任务或岗位不存在")
    res = boss_screening.screen(
        get_cfg(), job, c, _boss_filters(task), use_ai=True,
        template=task.get("greeting_template") or "")
    boss_repo.update_candidate(cid, {
        "match_score": res.get("score"), "decision": res.get("decision"),
        "reason_json": res.get("reasons") or {},
        "greeting": res.get("greeting") or "",
        "score_stage": "resume" if (c.get("resume_text") or "").strip() else "card",
        "status": "scored" if res.get("decision") != "skip" else "skipped"})
    return ok({"candidate": boss_repo.get_candidate(cid), "result": res})


@app.route("/api/boss/candidates/<int:cid>/decision", methods=["POST"])
def boss_candidate_decision(cid):
    c = boss_repo.get_candidate(cid)
    if not c:
        return fail("候选人不存在", 404)
    d = request.get_json(force=True) or {}
    action = str(d.get("action") or d.get("decision") or "").lower()
    upd = {}
    if action in ("approve", "approved", "pass", "通过"):
        upd = {"status": "approved", "greeting_status": "approved"}
    elif action in ("reject", "rejected", "拒绝"):
        upd = {"status": "rejected", "greeting_status": "rejected"}
    else:
        return fail("action 应为 approve / reject")
    if d.get("greeting"):
        upd["greeting"] = str(d.get("greeting"))[:500]
    boss_repo.update_candidate(cid, upd)
    return ok(boss_repo.get_candidate(cid))


@app.route("/api/boss/candidates/<int:cid>/import", methods=["POST"])
def boss_candidate_import(cid):
    new_id, msg = boss_repo.import_to_talent(cid)
    if new_id is None:
        return fail(msg)
    return ok({"candidate_id": new_id, "message": msg})


@app.route("/api/boss/runs", methods=["GET"])
def boss_runs():
    return ok(boss_repo.list_runs(_to_int(request.args.get("task_id"))))


@app.route("/api/boss/runs/<int:rid>", methods=["GET"])
def boss_run_get(rid):
    run = boss_repo.get_run(rid)
    if not run:
        return fail("运行记录不存在", 404)
    task = boss_repo.get_task(run["task_id"])
    cands = boss_repo.list_candidates(run["task_id"], limit=2000)
    events = boss_repo.list_events(rid, limit=500)
    report = run.get("report_md") or boss_report.build_report(run, task, cands, events)
    stats = boss_report.summary(run, task, cands, events)
    return ok({"run": run, "task": task, "candidates": cands,
               "events": events, "report": report, "stats": stats})


@app.route("/api/boss/runs/<int:rid>/finish", methods=["POST"])
def boss_run_finish(rid):
    run = boss_repo.get_run(rid)
    if not run:
        return fail("运行记录不存在", 404)
    task = boss_repo.get_task(run["task_id"])
    cands = boss_repo.list_candidates(run["task_id"], limit=2000)
    events = boss_repo.list_events(rid, limit=500)
    run["status"] = "done"
    report = boss_report.build_report(run, task, cands, events)
    stats = boss_report.summary(run, task, cands, events)
    boss_repo.finish_run(rid, "done", stats, {"events": len(events)}, report)
    return ok({"run": boss_repo.get_run(rid), "report": report, "stats": stats})


@app.route("/api/boss/stats", methods=["GET"])
def boss_stats():
    return ok(boss_repo.stats(_to_int(request.args.get("task_id"))))


@app.route("/api/boss/blacklist", methods=["GET", "POST"])
def boss_blacklist():
    if request.method == "GET":
        return ok(boss_repo.list_blacklist())
    d = request.get_json(force=True) or {}
    if not (d.get("boss_id") or "").strip():
        return fail("boss_id 不能为空")
    boss_repo.add_blacklist(d.get("boss_id"), d.get("name") or "", d.get("reason") or "")
    return ok(boss_repo.list_blacklist())


def _demo_candidates(job):
    import random
    skills = [s.strip() for s in (job.get("skills") or "").replace("，", ",").split(",") if s.strip()]
    s1 = skills[0] if skills else "相关经验"
    s2 = skills[1] if len(skills) > 1 else ""
    city = job.get("city") or "苏州"
    title = job.get("title") or "目标岗位"
    base = [
        ("demo_001", "张伟", 32, "男", "本科", "苏州大学", 8, "18-25K", "本周活跃", 1),
        ("demo_002", "李娜", 28, "女", "大专", "苏州职业大学", 5, "12-18K", "今日活跃", 0),
        ("demo_003", "王强", 45, "男", "中专", "苏州技师学院", 15, "10-15K", "本周活跃", 0),
        ("demo_004", "陈晨", 24, "女", "硕士", "东南大学", 1, "15-20K", "在线", 1),
        ("demo_005", "刘洋", 35, "男", "本科", "南京理工大学", 12, "20-30K", "3天前活跃", 1),
        ("demo_006", "赵敏", 30, "女", "本科", "苏州科技大学", 7, "15-22K", "本周活跃", 0),
        ("demo_007", "周杰", 52, "男", "大专", "江苏大学", 25, "8-12K", "本周活跃", 0),
        ("demo_008", "吴静", 26, "女", "高中", "苏州中学", 4, "8-10K", "今日活跃", 0),
        ("demo_009", "徐磊", 33, "男", "本科", "哈尔滨工业大学", 9, "22-28K", "在线", 1),
        ("demo_010", "孙悦", 29, "女", "硕士", "浙江大学", 6, "20-26K", "本周活跃", 1),
    ]
    out = []
    for bid, name, age, gender, edu, school, years, salary, active, rp in base:
        tags = s1 + (("," + s2) if s2 else "") + ",沟通能力"
        out.append({
            "boss_id": bid, "name": name, "age": age, "gender": gender,
            "education": edu, "school": school, "years_exp": years,
            "city": city, "salary": salary, "active_status": active,
            "tags": tags, "resume_pass": rp,
            "resume_text": "%s，%d岁，%s学历，%s。有%d年%s相关经验，熟悉%s。求职意向：%s。" % (
                name, age, edu, school, years, s1, tags.replace(",", "、"), title),
        })
    return out


@app.route("/api/boss/demo", methods=["POST"])
def boss_demo():
    d = request.get_json(force=True) or {}
    task = boss_repo.get_task(_to_int(d.get("task_id")))
    if not task:
        return fail("请先创建 BOSS 任务")
    job = db.get_job(task["job_id"])
    if not job:
        return fail("岗位不存在")
    run_id = boss_repo.create_run(task["id"])
    items = _boss_process(task, job, _demo_candidates(job), run_id, use_ai=False)
    boss_repo.add_event(run_id, task["id"], "info", "demo", "导入演示数据 %d 人" % len(items))
    return ok({"run_id": run_id, "count": len(items), "items": items})


@app.route("/api/boss/snapshot", methods=["POST"])
def boss_snapshot():
    """保存 BOSS 页面结构；支持顶层 + 同源 iframe（推荐牛人页必需）。"""
    d = request.get_json(force=True) or {}
    page_type = re.sub(r"[^a-zA-Z0-9_-]", "", str(d.get("page_type") or "page"))[:40] or "page"
    base = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + page_type
    frames = d.get("frames")
    saved = []

    def _save(name, html):
        if not html:
            return
        html = str(html)
        if len(html) > 2000000:
            html = html[:2000000]
        path = os.path.join(BOSS_SNAPSHOT_DIR, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        saved.append({"file": name, "size": len(html)})

    if isinstance(frames, list) and frames:
        if len(frames) > 8:
            frames = frames[:8]
        meta = []
        for i, fr in enumerate(frames):
            if not isinstance(fr, dict):
                continue
            url = str(fr.get("url") or "")[:1000]
            ptype = re.sub(r"[^a-zA-Z0-9_-]", "", str(fr.get("page_type") or "frame"))[:30] or "frame"
            name = "%s_f%02d_%s.html" % (base, i, ptype)
            _save(name, fr.get("html"))
            meta.append({"file": name, "url": url, "page_type": ptype})
        meta_name = base + "_meta.json"
        with open(os.path.join(BOSS_SNAPSHOT_DIR, meta_name), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        return ok({"file": meta_name, "frames": saved, "count": len(saved)})

    html = d.get("html") or ""
    if not html:
        return fail("页面内容为空")
    fname = base + ".html"
    _save(fname, html)
    return ok({"file": fname, "size": len(html)})


# ---------- 健康检查 ----------
@app.route("/api/health", methods=["GET"])
def health():
    return ok({"status": "running", "version": APP_VERSION,
               "port": request.host.split(":")[-1] if ":" in request.host else "80"})


def open_browser_later(url, delay=1.5):
    def _open():
        time.sleep(delay)
        try:
            webbrowser.open(url)
        except Exception:
            pass
    threading.Thread(target=_open, daemon=True).start()


def _pick_port():
    """V7.3：办公电脑 8000 端口常被占用，按顺序自动选第一个可用端口。

    顺序：环境变量 PORT → 8000 → 8080 → 8128 → 5000 → 8010。
    扩展按同一顺序探测 /api/health；也可在插件里手工指定服务地址。
    """
    import socket
    wanted = []
    env_port = os.environ.get("PORT", "").strip()
    if env_port.isdigit():
        wanted.append(int(env_port))
    wanted.extend([8000, 8080, 8128, 5000, 8010])
    for p in wanted:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", p))
            return p, (p != 8000)
        except OSError:
            continue
        finally:
            s.close()
    return 8000, False


if __name__ == "__main__":
    port, fallback = _pick_port()
    url = f"http://127.0.0.1:{port}"
    # 把本次实际端口写给扩展 / 运维排查（EXE 同目录）
    try:
        with open(os.path.join(BASE_DIR, "runtime_port.txt"), "w", encoding="utf-8") as f:
            f.write(str(port))
    except OSError:
        pass
    print("=" * 58)
    print("  AI 招聘平台 V7.4 - BOSS AI 招聘助手（简历归档 / 知识库 / 自动回复）")
    print("=" * 58)
    print(f"  服务地址: {url}")
    if fallback:
        print("  注意: 8000 端口已被占用，已自动切换到 %d 端口" % port)
        print("        Edge 插件会自动探测；如手工配置，请填上面的地址。")
    print(f"  数据文件: {DB_PATH}")
    print("  AI 招聘助手页面: 顶部导航「AI 助手」「BOSS 工作台」")
    print("  请勿关闭本窗口（关闭 = 停止服务）")
    print("=" * 58)
    # 无界面/服务器环境可设 NO_BROWSER=1，避免自动弹出浏览器
    if os.environ.get("NO_BROWSER") != "1":
        open_browser_later(url)
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
