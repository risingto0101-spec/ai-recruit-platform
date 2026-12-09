# -*- coding: utf-8 -*-
"""V5.3 BOSS 招聘数据访问层（任务 / 候选人 / 运行 / 事件 / 台账）"""
import hashlib
import json

import database


def _json(v, default="{}"):
    if v is None or v == "":
        return default
    if isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False)


class BossRepo(object):
    def __init__(self, db):
        self.db = db

    # ---------------- 任务 ----------------
    def list_tasks(self):
        return self.db.q(
            "SELECT t.*, j.title AS job_title, j.status AS job_status "
            "FROM boss_tasks t LEFT JOIN jobs j ON j.id=t.job_id "
            "ORDER BY t.id DESC"
        )

    def get_task(self, tid):
        return self.db.one(
            "SELECT t.*, j.title AS job_title, j.status AS job_status "
            "FROM boss_tasks t LEFT JOIN jobs j ON j.id=t.job_id WHERE t.id=?",
            (tid,),
        )

    def create_task(self, d):
        t = database.now()
        return self.db.exe(
            """INSERT INTO boss_tasks
               (name,job_id,mode,filters_json,greeting_template,per_run_cap,daily_cap,
                resume_cap,auto_open_resume,send_mode,scan_pages,
                min_interval_sec,max_interval_sec,work_start,work_end,enabled,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                d.get("name") or "BOSS 招聘任务",
                d.get("job_id"),
                d.get("mode") or "lite",
                _json(d.get("filters_json"), "{}"),
                d.get("greeting_template") or "",
                int(d.get("per_run_cap") or 3),
                int(d.get("daily_cap") or 20),
                int(d.get("resume_cap") or 3),
                1 if str(d.get("auto_open_resume", 0)) in ("1", "True", "true") else 0,
                d.get("send_mode") or "copy",
                int(d.get("scan_pages") or 1),
                int(d.get("min_interval_sec") or 45),
                int(d.get("max_interval_sec") or 180),
                d.get("work_start") or "09:00",
                d.get("work_end") or "18:00",
                1 if str(d.get("enabled", 1)) not in ("0", "False", "false") else 0,
                t,
                t,
            ),
        )

    def update_task(self, tid, d):
        fields = ["name", "job_id", "mode", "filters_json", "greeting_template",
                  "per_run_cap", "daily_cap", "resume_cap", "auto_open_resume",
                  "send_mode", "scan_pages", "min_interval_sec", "max_interval_sec",
                  "work_start", "work_end", "enabled"]
        sets, vals = [], []
        for f in fields:
            if f in d:
                v = d[f]
                if f == "filters_json":
                    v = _json(v, "{}")
                if f in ("per_run_cap", "daily_cap", "resume_cap", "scan_pages",
                         "min_interval_sec", "max_interval_sec"):
                    v = int(v or 0)
                if f == "auto_open_resume":
                    v = 1 if str(v) in ("1", "True", "true") else 0
                if f == "enabled":
                    v = 1 if str(v) not in ("0", "False", "false") else 0
                sets.append(f + "=?")
                vals.append(v)
        if not sets:
            return
        sets.append("updated_at=?")
        vals.append(database.now())
        vals.append(tid)
        self.db.exe("UPDATE boss_tasks SET " + ",".join(sets) + " WHERE id=?", vals)

    def del_task(self, tid):
        self.db.exe("DELETE FROM boss_tasks WHERE id=?", (tid,))
        self.db.exe("DELETE FROM boss_candidates WHERE task_id=?", (tid,))
        self.db.exe("DELETE FROM boss_runs WHERE task_id=?", (tid,))
        self.db.exe("DELETE FROM boss_events WHERE task_id=?", (tid,))

    # ---------------- 候选人 ----------------
    def get_candidate(self, cid):
        return self.db.one(
            "SELECT c.*, j.title AS job_title FROM boss_candidates c "
            "LEFT JOIN jobs j ON j.id=c.job_id WHERE c.id=?", (cid,))

    def find_by_boss_id(self, task_id, boss_id):
        return self.db.one(
            "SELECT * FROM boss_candidates WHERE task_id=? AND boss_id=?",
            (task_id, boss_id))

    def find_by_name(self, task_id, name):
        name = str(name or "").strip()
        if not name:
            return None
        row = self.db.one(
            "SELECT * FROM boss_candidates WHERE task_id=? AND name=? ORDER BY id DESC LIMIT 1",
            (task_id, name))
        if row:
            return row
        return self.db.one(
            "SELECT * FROM boss_candidates WHERE task_id=? AND name LIKE ? ORDER BY id DESC LIMIT 1",
            (task_id, "%" + name + "%"))

    def upsert_candidate(self, task_id, job_id, c):
        boss_id = str(c.get("boss_id") or "").strip()
        if not boss_id:
            raw = "%s|%s|%s" % (task_id, c.get("name") or "", c.get("school") or "")
            boss_id = "auto_" + hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]
        old = self.find_by_boss_id(task_id, boss_id)
        t = database.now()
        card = _json(c, "{}")
        if old:
            self.db.exe(
                """UPDATE boss_candidates SET name=?,age=?,gender=?,education=?,school=?,
                   years_exp=?,city=?,salary=?,phone=?,wechat=?,email=?,active_status=?,tags=?,card_json=?,
                   source_page=?,frame_url=?,page_url=?,list_index=?,
                   last_message=?,last_time=?,last_sender=?,unread=?,last_seen_at=?,updated_at=?
                   WHERE id=?""",
                (c.get("name") or old.get("name"), c.get("age"), c.get("gender"),
                 c.get("education"), c.get("school"), c.get("years_exp"),
                 c.get("city"), c.get("salary"), c.get("phone") or old.get("phone"),
                 c.get("wechat") or old.get("wechat"), c.get("email") or old.get("email"),
                 c.get("active_status"),
                 _json(c.get("tags"), "[]"), card,
                 c.get("source_page") or old.get("source_page") or "recommend",
                 c.get("frame_url") or old.get("frame_url"),
                 c.get("page_url") or old.get("page_url"),
                 c.get("list_index") if c.get("list_index") is not None else old.get("list_index"),
                 c.get("last_message") or old.get("last_message"),
                 c.get("last_time") or old.get("last_time"),
                 c.get("last_sender") or old.get("last_sender"),
                 c.get("unread") if c.get("unread") is not None else old.get("unread"),
                 t, t, old["id"]))
            return old["id"]
        return self.db.exe(
            """INSERT INTO boss_candidates
               (task_id,job_id,boss_id,name,age,gender,education,school,years_exp,city,salary,
                phone,wechat,email,active_status,tags,card_json,source_page,frame_url,page_url,list_index,
                last_message,last_time,last_sender,unread,
                status,last_seen_at,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (task_id, job_id, boss_id, c.get("name"), c.get("age"), c.get("gender"),
             c.get("education"), c.get("school"), c.get("years_exp"), c.get("city"),
             c.get("salary"), c.get("phone"), c.get("wechat"), c.get("email"),
             c.get("active_status"), _json(c.get("tags"), "[]"),
             card, c.get("source_page") or "recommend", c.get("frame_url"),
             c.get("page_url"), c.get("list_index"),
             c.get("last_message"), c.get("last_time"), c.get("last_sender"), c.get("unread") or 0,
             "new", t, t, t))

    def update_candidate(self, cid, d):
        fields = ["name", "age", "gender", "education", "school", "years_exp", "city",
                  "salary", "phone", "wechat", "email", "active_status", "tags",
                  "source_page", "frame_url", "page_url", "list_index",
                  "score_stage", "resume_opened_at", "locate_state", "greet_state",
                  "greet_text", "greet_sent_at", "last_action_at",
                  "last_message", "last_time", "last_sender", "unread",
                  "resume_text", "resume_pass", "match_score", "decision", "reason_json",
                  "greeting", "greeting_status", "status", "greeted_at", "replied_at",
                  # V7.3：渠道 / 已投递 / 恢复台账
                  "source_channel", "delivered_at", "applied_job", "inbox_unread",
                  "processed_at", "revive_count", "last_revive_at", "revive_reason",
                  "cooldown_until", "last_them_msg_at", "first_seen_at"]
        sets, vals = [], []
        for f in fields:
            if f in d:
                v = d[f]
                if f in ("tags", "reason_json"):
                    v = _json(v, "[]" if f == "tags" else "{}")
                sets.append(f + "=?")
                vals.append(v)
        if not sets:
            return
        sets.append("updated_at=?")
        vals.append(database.now())
        vals.append(cid)
        self.db.exe("UPDATE boss_candidates SET " + ",".join(sets) + " WHERE id=?", vals)

    def list_candidates(self, task_id=None, status=None, decision=None, limit=500):
        sql = ("SELECT c.*, j.title AS job_title FROM boss_candidates c "
               "LEFT JOIN jobs j ON j.id=c.job_id WHERE 1=1")
        args = []
        if task_id:
            sql += " AND c.task_id=?"
            args.append(task_id)
        if status:
            sql += " AND c.status=?"
            args.append(status)
        if decision:
            sql += " AND c.decision=?"
            args.append(decision)
        sql += " ORDER BY c.match_score DESC, c.id DESC LIMIT ?"
        args.append(int(limit))
        return self.db.q(sql, args)

    def stats(self, task_id=None):
        where, args = "", []
        if task_id:
            where = " WHERE task_id=?"
            args.append(task_id)
        rows = self.db.q(
            "SELECT status, COUNT(*) AS n FROM boss_candidates" + where + " GROUP BY status",
            args)
        out = {"total": 0, "by_status": {}}
        for r in rows:
            out["by_status"][r["status"]] = r["n"]
            out["total"] += r["n"]
        dec = self.db.q(
            "SELECT decision, COUNT(*) AS n FROM boss_candidates" + where + " GROUP BY decision",
            args)
        out["by_decision"] = {r["decision"] or "none": r["n"] for r in dec}
        return out

    # ---------------- 运行 / 事件 ----------------
    def create_run(self, task_id):
        return self.db.exe(
            "INSERT INTO boss_runs (task_id,started_at,status) VALUES (?,?,?)",
            (task_id, database.now(), "running"))

    def finish_run(self, run_id, status, stats=None, risk=None, report_md=None):
        self.db.exe(
            "UPDATE boss_runs SET finished_at=?,status=?,stats_json=?,risk_json=?,report_md=? WHERE id=?",
            (database.now(), status, _json(stats), _json(risk), report_md or "", run_id))

    def get_run(self, run_id):
        return self.db.one("SELECT * FROM boss_runs WHERE id=?", (run_id,))

    def list_runs(self, task_id=None, limit=20):
        if task_id:
            return self.db.q(
                "SELECT * FROM boss_runs WHERE task_id=? ORDER BY id DESC LIMIT ?",
                (task_id, int(limit)))
        return self.db.q("SELECT * FROM boss_runs ORDER BY id DESC LIMIT ?", (int(limit),))

    def add_event(self, run_id, task_id, level, event_type, message, screenshot=None):
        return self.db.exe(
            "INSERT INTO boss_events (run_id,task_id,level,event_type,message,screenshot_path,created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (run_id, task_id, level or "info", event_type or "", message or "",
             screenshot or "", database.now()))

    def list_events(self, run_id=None, task_id=None, limit=200):
        sql = "SELECT * FROM boss_events WHERE 1=1"
        args = []
        if run_id:
            sql += " AND run_id=?"
            args.append(run_id)
        if task_id:
            sql += " AND task_id=?"
            args.append(task_id)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(int(limit))
        return self.db.q(sql, args)

    # ---------------- 动作台账（V6） ----------------
    def latest_run_id(self, task_id):
        row = self.db.one(
            "SELECT id FROM boss_runs WHERE task_id=? ORDER BY id DESC LIMIT 1",
            (task_id,))
        return row["id"] if row else None

    def add_action(self, task_id, candidate_id, run_id, action, result, detail=""):
        return self.db.exe(
            "INSERT INTO boss_actions (task_id,candidate_id,run_id,action,result,detail,created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (task_id, candidate_id, run_id, action, result or "", detail or "", database.now()))

    def count_actions(self, task_id=None, run_id=None, action=None, day=None, results=None):
        sql = "SELECT COUNT(*) AS n FROM boss_actions WHERE 1=1"
        args = []
        if task_id:
            sql += " AND task_id=?"
            args.append(task_id)
        if run_id:
            sql += " AND run_id=?"
            args.append(run_id)
        if action:
            sql += " AND action=?"
            args.append(action)
        if day:
            sql += " AND substr(created_at,1,10)=?"
            args.append(day)
        if results:
            sql += " AND result IN (" + ",".join(["?"] * len(results)) + ")"
            args.extend(results)
        row = self.db.one(sql, args)
        return int(row["n"]) if row else 0

    def list_actions(self, task_id, limit=100):
        return self.db.q(
            "SELECT * FROM boss_actions WHERE task_id=? ORDER BY id DESC LIMIT ?",
            (task_id, int(limit)))

    # ---------------- 打招呼台账（后续阶段用） ----------------
    def add_greeting(self, candidate, greeting, result="sent", error=""):
        h = hashlib.md5((greeting or "").encode("utf-8")).hexdigest()
        return self.db.exe(
            """INSERT INTO boss_greetings
               (candidate_id,task_id,job_id,boss_id,greeting,greeting_hash,sent_at,result,error)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (candidate.get("id"), candidate.get("task_id"), candidate.get("job_id"),
             candidate.get("boss_id"), greeting, h, database.now(), result, error))

    def count_greeted_today(self, task_id):
        row = self.db.one(
            "SELECT COUNT(*) AS n FROM boss_greetings WHERE task_id=? AND substr(sent_at,1,10)=?",
            (task_id, database.now()[:10]))
        return int(row["n"]) if row else 0

    # ---------------- 黑名单 ----------------
    def add_blacklist(self, boss_id, name="", reason=""):
        self.db.exe(
            "INSERT OR REPLACE INTO boss_blacklist (boss_id,name,reason,created_at) VALUES (?,?,?,?)",
            (boss_id, name, reason, database.now()))

    def is_blacklisted(self, boss_id):
        return bool(self.db.one("SELECT id FROM boss_blacklist WHERE boss_id=?", (boss_id,)))

    def list_blacklist(self):
        return self.db.q("SELECT * FROM boss_blacklist ORDER BY id DESC")

    # ---------------- 导入人才库 ----------------
    def import_to_talent(self, cid, operator="BOSS只读"):
        c = self.get_candidate(cid)
        if not c:
            return None, "候选人不存在"
        # 简单去重：同手机号或同姓名+意向岗位
        dup = None
        if c.get("phone"):
            dup = self.db.one("SELECT id FROM candidates WHERE phone=? AND archived=0", (c["phone"],))
        if not dup and c.get("name"):
            dup = self.db.one(
                "SELECT id FROM candidates WHERE name=? AND intended_job=? AND archived=0",
                (c["name"], c.get("job_title") or ""))
        if dup:
            self.update_candidate(cid, {"status": "imported"})
            return dup["id"], "已存在，已标记为已导入"
        fields = {
            "name": c.get("name") or "未命名",
            "gender": c.get("gender") or "未知",
            "location": c.get("city") or "",
            "school": c.get("school") or "",
            "education": c.get("education") or "未知",
            "years_exp": c.get("years_exp"),
            "intended_job": c.get("job_title") or "",
            "skills": c.get("tags") or "",
            "salary_expect": c.get("salary") or "",
            "status": "待联系",
            "source": "BOSS只读导入",
            "raw_text": (c.get("resume_text") or "")[:20000],
            "notes": "BOSS 候选人：" + (c.get("boss_id") or ""),
            "match_score": c.get("match_score"),
            "match_result": "强烈推荐" if c.get("decision") == "greet" else ("建议沟通" if c.get("decision") == "review" else "暂不推荐"),
            "match_analysis": c.get("reason_json") or "{}",
            "work_experience": "[]",
            "project_experience": "[]",
        }
        new_id = self.db.add_candidate(fields)
        self.db.log(new_id, "导入", "来自 BOSS 只读筛选")
        self.update_candidate(cid, {"status": "imported"})
        return new_id, "导入成功"
