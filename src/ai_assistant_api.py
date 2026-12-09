# -*- coding: utf-8 -*-
"""AI 招聘助手 V7.3 —— Flask API 蓝图。

以工厂函数 create_blueprint(db, get_cfg, base_dir, version) 注入依赖，
避免与 app.py 形成循环导入。app.py 只需两行接线：

    from ai_assistant_api import create_blueprint
    app.register_blueprint(create_blueprint(db, get_cfg, BASE_DIR, APP_VERSION))

数据库只新增 8 张表，不改动 V7.2 任何已有表或列，老 data.db 直接可用。
"""
import csv
import io
import json
import os
import threading
from datetime import datetime

from flask import Blueprint, Response, jsonify, request

import ai_assistant_core as core
import ai_client

_LOCK = threading.Lock()
MAX_KB_SIZE = 2 * 1024 * 1024          # 视频：单个知识库文件不超过 2MB
ALLOWED_EXT = (".txt", ".md", ".csv", ".log", ".pdf", ".docx", ".docm")

_TABLES = """
CREATE TABLE IF NOT EXISTS ai_config (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_key TEXT NOT NULL UNIQUE,
    config_json TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS ai_knowledge_docs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_key TEXT, filename TEXT, ext TEXT, size INTEGER,
    chunks INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS ai_knowledge_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id INTEGER, job_key TEXT, seq INTEGER, text TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_chunks_job ON ai_knowledge_chunks(job_key);
CREATE TABLE IF NOT EXISTS ai_contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, job_key TEXT, kind TEXT, value TEXT,
    source TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_contacts_job ON ai_contacts(job_key, created_at);
CREATE TABLE IF NOT EXISTS ai_run_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT, level TEXT, message TEXT, job_key TEXT, candidate TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_logs_id ON ai_run_logs(id);
CREATE TABLE IF NOT EXISTS ai_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, job_key TEXT, score INTEGER, decision TEXT,
    reason TEXT, greeting TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS ai_replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, job_key TEXT, incoming TEXT, reply TEXT,
    mode TEXT, hit INTEGER, violations TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_replies_name ON ai_replies(name, id);
CREATE TABLE IF NOT EXISTS ai_interviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, job_key TEXT, action TEXT, detail TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS ai_run_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    running INTEGER DEFAULT 0, started_at TEXT, today TEXT, today_count INTEGER DEFAULT 0
);
"""


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today():
    return datetime.now().strftime("%Y-%m-%d")


def _ok(data=None, **kw):
    body = {"success": True}
    if data is not None:
        body["data"] = data
    body.update(kw)
    return jsonify(body)


def _fail(msg, code=400):
    return jsonify({"success": False, "error": str(msg)}), code


def create_blueprint(db, get_cfg, base_dir, version="7.4.0"):
    """创建并注册 API 蓝图；同时幂等建表。"""
    with _LOCK:
        db.conn.executescript(_TABLES)
        db.conn.commit()
        db.exe("INSERT OR IGNORE INTO ai_run_state(id,running,today,today_count) VALUES(1,0,?,0)",
               (_today(),))

    bp = Blueprint("ai_assistant", __name__)

    # ------------------------------------------------------------------ 工具
    def log(level, message, job_key="", candidate=""):
        """写一条运行日志（视频里的实时日志控制台）。"""
        with _LOCK:
            db.exe("INSERT INTO ai_run_logs(ts,level,message,job_key,candidate) "
                   "VALUES(?,?,?,?,?)", (_now(), level, str(message)[:500],
                                          job_key or "", candidate or ""))
            # 只保留最近 2000 条，避免长期运行撑大 data.db
            row = db.one("SELECT COUNT(*) AS n FROM ai_run_logs")
            if row and row["n"] > 2000:
                db.exe("DELETE FROM ai_run_logs WHERE id IN "
                       "(SELECT id FROM ai_run_logs ORDER BY id ASC LIMIT 500)")

    def load_config(job_key):
        """读取岗位配置；不存在时返回默认配置（不落库）。"""
        row = db.one("SELECT config_json FROM ai_config WHERE job_key=?", (job_key or "通用",))
        if not row or not row.get("config_json"):
            return core.default_config(job_key or "通用")
        try:
            saved = json.loads(row["config_json"])
            base = core.default_config(job_key or "通用")
            for k, v in (saved or {}).items():
                if isinstance(v, dict) and isinstance(base.get(k), dict):
                    base[k].update(v)
                else:
                    base[k] = v
            base["job_key"] = job_key or "通用"
            return base
        except (ValueError, TypeError):
            return core.default_config(job_key or "通用")

    def get_chunks(job_key):
        """取该岗位 + 通用知识块（岗位隔离：不取其它岗位）。"""
        keys = [job_key or "通用"]
        if (job_key or "通用") != "通用":
            keys.append("通用")
        marks = ",".join("?" for _ in keys)
        return db.q("SELECT text FROM ai_knowledge_chunks WHERE job_key IN (%s) "
                    "ORDER BY id ASC" % marks, tuple(keys))

    def recent_replies(name, limit=3):
        rows = db.q("SELECT reply FROM ai_replies WHERE name=? ORDER BY id DESC LIMIT ?",
                    (name or "", limit))
        return [r["reply"] for r in reversed(rows)]

    def save_contact(name, job_key, kind, value, source):
        exists = db.one("SELECT id FROM ai_contacts WHERE name=? AND kind=? AND value=?",
                        (name, kind, value))
        if exists:
            return False
        with _LOCK:
            db.exe("INSERT INTO ai_contacts(name,job_key,kind,value,source,created_at) "
                   "VALUES(?,?,?,?,?,?)", (name, job_key, kind, value,
                                           str(source or "")[:300], _now()))
        return True

    def bump_today():
        with _LOCK:
            db.exe("UPDATE ai_run_state SET today=?, today_count=today_count+1 WHERE id=1 "
                   "AND today=?", (_today(), _today()))
            db.exe("UPDATE ai_run_state SET today=?, today_count=1 WHERE id=1 "
                   "AND today<>?", (_today(), _today()))

    def today_count():
        row = db.one("SELECT today,today_count FROM ai_run_state WHERE id=1")
        if not row or row.get("today") != _today():
            return 0
        return int(row.get("today_count") or 0)

    def running():
        row = db.one("SELECT running FROM ai_run_state WHERE id=1")
        return bool(row and row.get("running"))

    # ------------------------------------------------------------ 岗位 / 配置
    @bp.route("/api/ai/jobs", methods=["GET"])
    def api_jobs():
        names = ["通用"]
        for r in db.q("SELECT title FROM jobs WHERE title IS NOT NULL AND title<>'' "
                      "ORDER BY id ASC"):
            if r["title"] not in names:
                names.append(r["title"])
        return _ok({"jobs": names})

    @bp.route("/api/ai/config", methods=["GET"])
    def api_config_get():
        return _ok({"config": load_config(request.args.get("job_key") or "通用")})

    @bp.route("/api/ai/config", methods=["POST"])
    def api_config_save():
        d = request.get_json(silent=True) or {}
        job_key = (d.get("job_key") or "通用").strip()
        cfg = d.get("config")
        if not isinstance(cfg, dict):
            return _fail("配置内容为空")
        merged = core.default_config(job_key)
        for k, v in cfg.items():
            if isinstance(v, dict) and isinstance(merged.get(k), dict):
                merged[k].update(v)
            else:
                merged[k] = v
        merged["job_key"] = job_key
        with _LOCK:
            db.exe("INSERT OR REPLACE INTO ai_config(job_key,config_json,updated_at) "
                   "VALUES(?,?,?)", (job_key, json.dumps(merged, ensure_ascii=False), _now()))
        log("config", "保存岗位配置：%s" % job_key, job_key)
        return _ok({"config": merged})

    @bp.route("/api/ai/config/delete", methods=["POST"])
    def api_config_delete():
        d = request.get_json(silent=True) or {}
        job_key = (d.get("job_key") or "").strip()
        if not job_key or job_key == "通用":
            return _fail("通用配置不能删除")
        with _LOCK:
            db.exe("DELETE FROM ai_config WHERE job_key=?", (job_key,))
        log("config", "删除岗位配置：%s" % job_key, job_key)
        return _ok({"deleted": job_key})

    @bp.route("/api/ai/rules", methods=["GET"])
    def api_rules():
        return _ok({"rules": core.recommended_rules()})

    # ---------------------------------------------------------------- 知识库
    @bp.route("/api/ai/knowledge", methods=["GET"])
    def api_knowledge_list():
        job_key = request.args.get("job_key") or "通用"
        docs = db.q("SELECT id,filename,ext,size,chunks,created_at FROM ai_knowledge_docs "
                    "WHERE job_key=? ORDER BY id DESC", (job_key,))
        return _ok({"docs": docs, "job_key": job_key,
                    "max_size": MAX_KB_SIZE, "allowed": list(ALLOWED_EXT)})

    @bp.route("/api/ai/knowledge/upload", methods=["POST"])
    def api_knowledge_upload():
        f = request.files.get("file")
        job_key = (request.form.get("job_key") or "通用").strip()
        if not f or not f.filename:
            return _fail("请选择文件")
        ext = os.path.splitext(f.filename)[1].lower()
        if ext not in ALLOWED_EXT:
            return _fail("仅支持 txt / md / csv / pdf / docx 格式")
        data = f.read(MAX_KB_SIZE + 1)
        if len(data) > MAX_KB_SIZE:
            return _fail("文件超过 2MB 上限")
        text = core.extract_text(f.filename, data)
        if not text.strip():
            return _fail("未能从文件中提取到文本（可能是扫描版 PDF 或加密文档）")
        chunks = core.split_chunks(text)
        if not chunks:
            return _fail("文档切分结果为空")
        with _LOCK:
            doc_id = db.exe(
                "INSERT INTO ai_knowledge_docs(job_key,filename,ext,size,chunks,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (job_key, f.filename, ext, len(data), len(chunks), _now()))
            for i, c in enumerate(chunks):
                db.exe("INSERT INTO ai_knowledge_chunks(doc_id,job_key,seq,text) "
                       "VALUES(?,?,?,?)", (doc_id, job_key, i, c))
        log("knowledge", "上传知识库 %s，切分 %d 块" % (f.filename, len(chunks)), job_key)
        return _ok({"id": doc_id, "filename": f.filename,
                    "chunks": len(chunks), "job_key": job_key})

    @bp.route("/api/ai/knowledge/delete", methods=["POST"])
    def api_knowledge_delete():
        d = request.get_json(silent=True) or {}
        doc_id = core.to_int(d.get("id"))
        if not doc_id:
            return _fail("缺少文档 id")
        with _LOCK:
            db.exe("DELETE FROM ai_knowledge_chunks WHERE doc_id=?", (doc_id,))
            db.exe("DELETE FROM ai_knowledge_docs WHERE id=?", (doc_id,))
        log("knowledge", "删除知识库文档 #%s" % doc_id)
        return _ok({"deleted": doc_id})

    @bp.route("/api/ai/knowledge/preview", methods=["POST"])
    def api_knowledge_preview():
        d = request.get_json(silent=True) or {}
        job_key = d.get("job_key") or "通用"
        query = d.get("query") or ""
        hits = core.retrieve(query, get_chunks(job_key), top_k=3)
        return _ok({"hits": hits, "total_chunks": len(get_chunks(job_key))})

    # ------------------------------------------------------------ 评分 / 招呼
    @bp.route("/api/ai/score", methods=["POST"])
    def api_score():
        d = request.get_json(silent=True) or {}
        job_key = d.get("job_key") or "通用"
        name = d.get("name") or "候选人"
        profile = d.get("profile") or {}
        cfg = load_config(job_key)
        req = cfg.get("requirements") or {}
        scoring = cfg.get("scoring") or {}
        result = core.score_candidate(profile, req)
        greeting = ""
        if core.should_greet(result["score"], scoring.get("threshold", 60),
                             scoring.get("enabled", True)):
            greeting = _make_greeting(cfg, profile, result, job_key, name)
        with _LOCK:
            db.exe("INSERT INTO ai_scores(name,job_key,score,decision,reason,greeting,created_at) "
                   "VALUES(?,?,?,?,?,?,?)",
                   (name, job_key, result["score"], result["decision"],
                    result["reason"], greeting, _now()))
        log("score", "%d分 [%s] %s · %s" % (
            result["score"], result["decision"], name, result["reason"][:80]), job_key, name)
        if greeting:
            log("greet", "自动打招呼：%s" % name, job_key, name)
            bump_today()
        return _ok(dict(result, greeting=greeting, should_greet=bool(greeting),
                        job_key=job_key, name=name))

    def _make_greeting(cfg, profile, result, job_key, name):
        scoring = cfg.get("scoring") or {}
        custom = (scoring.get("greeting_custom") or "").strip()
        if scoring.get("greeting_mode") == "custom" and custom:
            base = custom.replace("{姓名}", name).replace("{岗位}", job_key)
        else:
            point = ""
            for m in result.get("matched") or []:
                if "技能" in m or "学历" in m or "年限" in m:
                    point = m
                    break
            base = "你好，看过了你的简历，%s希望和你交流一下，方便聊聊吗？" % (
                (point + "，" if point else ""))
        extra = (scoring.get("append_text") or "").strip()
        if extra:
            base += extra
        return base

    @bp.route("/api/ai/greeting", methods=["POST"])
    def api_greeting():
        """仅生成打招呼话术（不落评分记录），供扩展预填使用。"""
        d = request.get_json(silent=True) or {}
        job_key = d.get("job_key") or "通用"
        name = d.get("name") or "候选人"
        cfg = load_config(job_key)
        result = core.score_candidate(d.get("profile") or {}, cfg.get("requirements") or {})
        return _ok({"greeting": _make_greeting(cfg, d.get("profile") or {}, result,
                                               job_key, name),
                    "score": result["score"], "decision": result["decision"]})

    # ---------------------------------------------------------------- 自动回复
    @bp.route("/api/ai/reply", methods=["POST"])
    def api_reply():
        d = request.get_json(silent=True) or {}
        job_key = d.get("job_key") or "通用"
        name = d.get("name") or "候选人"
        incoming = str(d.get("incoming") or "").strip()
        history = d.get("history") or []
        if not incoming:
            return _fail("候选人消息为空")
        cfg = load_config(job_key)
        req = cfg.get("requirements") or {}
        exchange = cfg.get("exchange") or {}

        # 1) 联系方式提取 + 收到即停回复
        contacts = core.extract_contacts(incoming)
        for c in contacts:
            save_contact(name, job_key, c["kind"], c["value"], incoming)
        stopped = False
        if exchange.get("stop_on_receive") and contacts:
            want = set(exchange.get("stop_kinds") or [])
            if any(c["kind"] in want for c in contacts):
                stopped = True
                log("contact", "收到%s，停止自动回复" % (
                    "、".join(core.CONTACT_KIND_CN.get(c["kind"], c["kind"]) for c in contacts)),
                    job_key, name)
        if stopped:
            return _ok({"reply": "", "stop": True, "mode": "stop",
                        "contacts": contacts, "hit": 0, "violations": []})

        # 2) 知识库检索
        hits = core.retrieve(incoming, get_chunks(job_key), top_k=3)
        instructions = cfg.get("instructions") or {}
        mode, note = "local", ""
        if not hits:
            reply = instructions.get("miss") or core.local_reply(
                incoming, cfg, [], req, history)
            mode = "miss"
        else:
            knowledge_text = "\n".join(h["text"] for h in hits)
            prompt = core.build_system_prompt(cfg, knowledge_text, req, job_key)
            user_content = _reply_user_content(name, incoming, history)
            settings = get_cfg() or {}
            if (settings.get("deepseek_api_key") or "").strip():
                try:
                    reply = ai_client.chat(settings, prompt, user_content, json_mode=False)
                    reply = (reply or "").strip().strip('"').strip()
                    mode = "ai"
                except ai_client.AIError as exc:
                    note = str(exc)
                    reply = core.local_reply(incoming, cfg, hits, req, history)
            else:
                reply = core.local_reply(incoming, cfg, hits, req, history)
                note = "未配置 DeepSeek Key，使用本地话术"

        # 3) 确定性护栏兜底
        guard = core.guardrails(reply, cfg, recent_replies(name), incoming)
        if not guard["ok"]:
            log("guard", "回复被护栏拦截：%s" % "；".join(guard["violations"]),
                job_key, name)
            reply = guard["cleaned"] or core.local_reply(incoming, cfg, hits, req, history)

        with _LOCK:
            db.exe("INSERT INTO ai_replies(name,job_key,incoming,reply,mode,hit,"
                   "violations,created_at) VALUES(?,?,?,?,?,?,?,?)",
                   (name, job_key, incoming[:1000], reply[:1000], mode, len(hits),
                    json.dumps(guard["violations"], ensure_ascii=False), _now()))
        log("reply", "生成%s回复（命中%d块）" % (
            {"ai": "AI", "local": "本地", "miss": "未命中"}.get(mode, ""), len(hits)),
            job_key, name)
        if not stopped:
            bump_today()
        return _ok({"reply": reply, "mode": mode, "hit": len(hits),
                    "hits": hits, "note": note, "contacts": contacts,
                    "violations": guard["violations"], "stop": False,
                    "auto_send": bool((cfg.get("auto_reply") or {}).get("auto_send"))})

    def _reply_user_content(name, incoming, history):
        lines = ["候选人：%s" % name, "候选人最新消息：%s" % incoming]
        if history:
            lines.append("最近对话（供避免重复句式参考）：")
            for h in history[-6:]:
                lines.append("- %s" % str(h)[:200])
        return "\n".join(lines)

    @bp.route("/api/ai/followup", methods=["POST"])
    def api_followup():
        d = request.get_json(silent=True) or {}
        cfg = load_config(d.get("job_key") or "通用")
        ar = cfg.get("auto_reply") or {}
        hours = core.to_int(ar.get("followup_hours"), 2) or 2
        need = core.should_followup(d.get("last_ts"), hours)
        text = (ar.get("followup_text") or "").strip() or \
            "您好，之前聊过咱们的岗位，您考虑得怎么样了？"
        return _ok({"should_followup": need, "hours": hours,
                    "text": text if need else "",
                    "enabled": bool(ar.get("followup_enabled"))})

    # ------------------------------------------------------------ 联系方式
    @bp.route("/api/ai/contact", methods=["POST"])
    def api_contact_add():
        d = request.get_json(silent=True) or {}
        value = (d.get("value") or "").strip()
        kind = (d.get("kind") or "").strip()
        if not value or kind not in ("phone", "wechat", "email", "resume"):
            return _fail("联系方式内容或类型不合法")
        added = save_contact(d.get("name") or "候选人", d.get("job_key") or "通用",
                             kind, value, d.get("source") or "")
        return _ok({"added": added})

    @bp.route("/api/ai/contacts", methods=["GET"])
    def api_contacts():
        job_key = request.args.get("job_key") or ""
        kind = request.args.get("kind") or ""
        sql = "SELECT * FROM ai_contacts WHERE 1=1"
        args = []
        if job_key:
            sql += " AND job_key=?"
            args.append(job_key)
        if kind and kind != "全部":
            sql += " AND kind=?"
            args.append(kind)
        sql += " ORDER BY id DESC LIMIT 500"
        rows = db.q(sql, tuple(args))
        for r in rows:
            r["kind_cn"] = core.CONTACT_KIND_CN.get(r["kind"], r["kind"])
        return _ok({"contacts": rows, "count": len(rows)})

    @bp.route("/api/ai/contacts/export", methods=["GET"])
    def api_contacts_export():
        rows = db.q("SELECT name,job_key,kind,value,source,created_at "
                    "FROM ai_contacts ORDER BY id DESC")
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["姓名", "岗位", "类型", "内容", "来源消息", "采集时间"])
        for r in rows:
            w.writerow([r["name"], r["job_key"],
                        core.CONTACT_KIND_CN.get(r["kind"], r["kind"]),
                        r["value"], r["source"], r["created_at"]])
        data = "\ufeff" + buf.getvalue()
        return Response(data.encode("utf-8"), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition":
                                 'attachment; filename="ai_contacts_%s.csv"' % _today()})

    # ------------------------------------------------------------ 面试邀约
    @bp.route("/api/ai/interview", methods=["POST"])
    def api_interview_add():
        d = request.get_json(silent=True) or {}
        name = d.get("name") or "候选人"
        job_key = d.get("job_key") or "通用"
        with _LOCK:
            db.exe("INSERT INTO ai_interviews(name,job_key,action,detail,created_at) "
                   "VALUES(?,?,?,?,?)", (name, job_key, d.get("action") or "invite",
                                         d.get("detail") or "", _now()))
        log("interview", "面试邀约：%s" % name, job_key, name)
        return _ok({"saved": True})

    @bp.route("/api/ai/interviews", methods=["GET"])
    def api_interviews():
        return _ok({"rows": db.q("SELECT * FROM ai_interviews ORDER BY id DESC LIMIT 200")})

    # ------------------------------------------------------------ 运行 / 日志
    @bp.route("/api/ai/run", methods=["POST"])
    def api_run():
        d = request.get_json(silent=True) or {}
        action = d.get("action") or "start"
        if action not in ("start", "stop"):
            return _fail("action 只能是 start / stop")
        value = 1 if action == "start" else 0
        with _LOCK:
            db.exe("UPDATE ai_run_state SET running=?, started_at=? WHERE id=1",
                   (value, _now() if value else None))
        log("run", "开始运行" if value else "已停止",
            d.get("job_key") or "")
        return _ok({"running": bool(value), "today_count": today_count()})

    @bp.route("/api/ai/log", methods=["POST"])
    def api_log_add():
        d = request.get_json(silent=True) or {}
        log(d.get("level") or "info", d.get("message") or "",
            d.get("job_key") or "", d.get("candidate") or "")
        return _ok({"logged": True})

    @bp.route("/api/ai/logs", methods=["GET"])
    def api_logs():
        since = core.to_int(request.args.get("since_id"), 0) or 0
        limit = min(500, core.to_int(request.args.get("limit"), 120) or 120)
        rows = db.q("SELECT id,ts,level,message,job_key,candidate FROM ai_run_logs "
                    "WHERE id>? ORDER BY id ASC LIMIT ?", (since, limit))
        last = rows[-1]["id"] if rows else since
        return _ok({"logs": rows, "last_id": last, "running": running()})

    @bp.route("/api/ai/status", methods=["GET"])
    def api_status():
        settings = get_cfg() or {}
        key = (settings.get("deepseek_api_key") or "").strip()
        docs = db.one("SELECT COUNT(*) AS n FROM ai_knowledge_docs")
        contacts = db.one("SELECT COUNT(*) AS n FROM ai_contacts")
        scores = db.one("SELECT COUNT(*) AS n FROM ai_scores")
        replies = db.one("SELECT COUNT(*) AS n FROM ai_replies")
        port = request.host.split(":")[-1] if ":" in request.host else "80"
        return _ok({
            "version": version, "port": port, "running": running(),
            "today_count": today_count(),
            "model_connected": bool(key),
            "model_name": settings.get("deepseek_model") or "deepseek-chat",
            "model_base": settings.get("deepseek_base_url") or "https://api.deepseek.com",
            "max_tokens": 2000,
            "knowledge_docs": docs["n"] if docs else 0,
            "contacts": contacts["n"] if contacts else 0,
            "scores": scores["n"] if scores else 0,
            "replies": replies["n"] if replies else 0,
            "data_dir": base_dir,
        })

    return bp
