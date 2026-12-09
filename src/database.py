# -*- coding: utf-8 -*-
"""SQLite 数据库初始化与 CRUD"""
import os
import sqlite3
import json
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT,
    department TEXT,
    salary_budget TEXT,
    responsibility TEXT,
    requirement TEXT,
    education TEXT,
    experience TEXT,
    skills TEXT,
    city TEXT,
    headcount INTEGER,
    owner TEXT,
    deadline TEXT,
    status TEXT DEFAULT '招聘中',
    notes TEXT,
    talent_profile TEXT,
    archived INTEGER DEFAULT 0,
    -- V7.2：每一次招聘的岗位都是独立批次，各有唯一编号
    job_no TEXT,
    batch TEXT DEFAULT '第1批',
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT,
    gender TEXT,
    location TEXT,
    school TEXT,
    education TEXT,
    english_level TEXT,
    years_exp INTEGER,
    intended_job TEXT,
    skills TEXT,
    salary_expect TEXT,
    status TEXT DEFAULT '待联系',
    match_score INTEGER,
    match_result TEXT,
    match_analysis TEXT,
    source TEXT,
    phone TEXT,
    wechat TEXT,
    email TEXT,
    raw_text TEXT,
    notes TEXT,
    work_experience TEXT,
    project_experience TEXT,
    interview_time TEXT,
    archived INTEGER DEFAULT 0,
    -- V7.2：候选人归属的招聘批次（jobs.id），用于按批次精确统计
    job_id INTEGER,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS candidate_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER,
    job_id INTEGER,
    match_score INTEGER,
    match_result TEXT,
    match_analysis TEXT
);
CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER,
    action TEXT,
    detail TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS import_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT,
    filename TEXT,
    count INTEGER,
    created_at TEXT
);
-- ============ V5.3：BOSS 只读筛选 / 后续自动打招呼 ============
CREATE TABLE IF NOT EXISTS boss_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT,
    job_id INTEGER,
    mode TEXT DEFAULT 'lite',            -- lite / standard
    filters_json TEXT,
    greeting_template TEXT,
    per_run_cap INTEGER DEFAULT 3,
    daily_cap INTEGER DEFAULT 20,
    resume_cap INTEGER DEFAULT 3,        -- 每次运行最多打开简历数（硬上限 5）
    auto_open_resume INTEGER DEFAULT 0,  -- 0=手动点“看简历” 1=允许自动打开 Top N
    send_mode TEXT DEFAULT 'copy',       -- copy=复制话术 / prefill=预填不发送
    scan_pages INTEGER DEFAULT 1,
    min_interval_sec INTEGER DEFAULT 45,
    max_interval_sec INTEGER DEFAULT 180,
    work_start TEXT DEFAULT '09:00',
    work_end TEXT DEFAULT '18:00',
    enabled INTEGER DEFAULT 1,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS boss_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER,
    job_id INTEGER,
    boss_id TEXT,
    name TEXT,
    age INTEGER,
    gender TEXT,
    education TEXT,
    school TEXT,
    years_exp INTEGER,
    city TEXT,
    salary TEXT,
    phone TEXT,
    wechat TEXT,
    email TEXT,
    active_status TEXT,
    tags TEXT,
    card_json TEXT,
    source_page TEXT DEFAULT 'recommend',
    frame_url TEXT,
    page_url TEXT,
    list_index INTEGER,
    score_stage TEXT DEFAULT 'card',      -- card / resume / chat
    resume_opened_at TEXT,
    locate_state TEXT,
    greet_state TEXT,
    greet_text TEXT,
    greet_sent_at TEXT,
    last_action_at TEXT,
    last_message TEXT,
    last_time TEXT,
    last_sender TEXT,
    unread INTEGER DEFAULT 0,
    resume_text TEXT,
    resume_pass INTEGER DEFAULT 0,
    match_score INTEGER,
    decision TEXT,                        -- greet / review / skip
    reason_json TEXT,
    greeting TEXT,
    greeting_status TEXT DEFAULT 'draft', -- draft / approved / sent / rejected
    status TEXT DEFAULT 'new',            -- new/scored/approved/rejected/imported/skipped/blocked
    greeted_at TEXT,
    replied_at TEXT,
    last_seen_at TEXT,
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(task_id, boss_id)
);
CREATE TABLE IF NOT EXISTS boss_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER,
    started_at TEXT,
    finished_at TEXT,
    status TEXT DEFAULT 'running',
    stats_json TEXT,
    risk_json TEXT,
    report_md TEXT
);
CREATE TABLE IF NOT EXISTS boss_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER,
    task_id INTEGER,
    level TEXT,
    event_type TEXT,
    message TEXT,
    screenshot_path TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS boss_greetings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER,
    task_id INTEGER,
    job_id INTEGER,
    boss_id TEXT,
    greeting TEXT,
    greeting_hash TEXT,
    sent_at TEXT,
    result TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS boss_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT,
    status TEXT DEFAULT 'unknown',
    last_check_at TEXT,
    daily_count INTEGER DEFAULT 0,
    daily_reset_at TEXT,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS boss_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER,
    candidate_id INTEGER,
    run_id INTEGER,
    action TEXT,                          -- scan / locate / open_resume / prefill / risk
    result TEXT,                          -- claimed / ok / fail / skipped
    detail TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS boss_blacklist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    boss_id TEXT,
    name TEXT,
    reason TEXT,
    created_at TEXT,
    UNIQUE(boss_id)
);
CREATE INDEX IF NOT EXISTS idx_boss_cand_task ON boss_candidates(task_id, status);
CREATE INDEX IF NOT EXISTS idx_boss_cand_boss ON boss_candidates(boss_id);
CREATE INDEX IF NOT EXISTS idx_boss_events_run ON boss_events(run_id);
CREATE INDEX IF NOT EXISTS idx_boss_actions_task ON boss_actions(task_id, created_at);
-- ============ V7：录用流程 / Offer 文件办理记录 ============
CREATE TABLE IF NOT EXISTS offer_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER,
    candidate_name TEXT,
    action TEXT DEFAULT 'launch',        -- launch / open_folder
    status TEXT DEFAULT 'success',       -- success / failed
    message TEXT,
    output_dir TEXT,
    exe_path TEXT,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_offer_candidate ON offer_records(candidate_id, created_at);
-- ============ V7.4：简历下载归档 / 文件夹命名规则 ============
CREATE TABLE IF NOT EXISTS resume_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    folder TEXT NOT NULL,
    subfolder_pattern TEXT DEFAULT '',
    pattern TEXT DEFAULT '{姓名}_{应聘岗位}_{日期}',
    match_sites TEXT DEFAULT '',
    match_keywords TEXT DEFAULT '',
    default_job_id INTEGER,
    source_label TEXT DEFAULT '',
    auto_import INTEGER DEFAULT 1,
    auto_archive INTEGER DEFAULT 0,
    enabled INTEGER DEFAULT 1,
    is_default INTEGER DEFAULT 0,
    sort_order INTEGER DEFAULT 0,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS resume_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    download_id TEXT,
    source TEXT,
    source_url TEXT,
    page_title TEXT,
    original_path TEXT,
    original_name TEXT,
    stored_path TEXT,
    stored_name TEXT,
    rule_id INTEGER,
    candidate_id INTEGER,
    size INTEGER DEFAULT 0,
    sha256 TEXT,
    ext TEXT,
    status TEXT DEFAULT 'pending',
    parse_mode TEXT,
    parsed_json TEXT,
    error TEXT,
    created_at TEXT,
    archived_at TEXT,
    imported_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_resume_status ON resume_files(status);
CREATE INDEX IF NOT EXISTS idx_resume_sha ON resume_files(sha256);
CREATE INDEX IF NOT EXISTS idx_resume_candidate ON resume_files(candidate_id);
CREATE INDEX IF NOT EXISTS idx_resume_rule ON resume_files(rule_id);
-- 说明：V7.2 的岗位编号唯一索引在 _migrate() 补列之后创建，
-- 因为老库的 jobs 表还没有 job_no 列，不能放在这里直接建索引。
"""


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class DB:
    def __init__(self, path):
        self.path = path
        first = not os.path.exists(path)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        self._migrate()

    # ---------- 迁移：老库补充新列 ----------
    def _migrate(self):
        def has_col(table, col):
            rows = self.q(f"PRAGMA table_info({table})")
            return any(r["name"] == col for r in rows)
        if not has_col("jobs", "notes"):
            self.exe("ALTER TABLE jobs ADD COLUMN notes TEXT")
        # V5.2：岗位归档 / AI 人才画像
        if not has_col("jobs", "archived"):
            self.exe("ALTER TABLE jobs ADD COLUMN archived INTEGER DEFAULT 0")
        if not has_col("jobs", "talent_profile"):
            self.exe("ALTER TABLE jobs ADD COLUMN talent_profile TEXT")
        if not has_col("candidates", "work_experience"):
            self.exe("ALTER TABLE candidates ADD COLUMN work_experience TEXT")
        if not has_col("candidates", "project_experience"):
            self.exe("ALTER TABLE candidates ADD COLUMN project_experience TEXT")
        if not has_col("candidates", "interview_time"):
            self.exe("ALTER TABLE candidates ADD COLUMN interview_time TEXT")
        if not has_col("candidates", "archived"):
            self.exe("ALTER TABLE candidates ADD COLUMN archived INTEGER DEFAULT 0")
        # V5.3：BOSS 候选人补充联系方式列
        for col in ("phone", "wechat", "email"):
            if not has_col("boss_candidates", col):
                self.exe("ALTER TABLE boss_candidates ADD COLUMN " + col + " TEXT")
        if not has_col("boss_candidates", "source_page"):
            self.exe("ALTER TABLE boss_candidates ADD COLUMN source_page TEXT DEFAULT 'recommend'")
        for col in ("last_message", "last_time", "last_sender"):
            if not has_col("boss_candidates", col):
                self.exe("ALTER TABLE boss_candidates ADD COLUMN " + col + " TEXT")
        if not has_col("boss_candidates", "unread"):
            self.exe("ALTER TABLE boss_candidates ADD COLUMN unread INTEGER DEFAULT 0")
        # V6：推荐牛人工作台 / 受控简历 / 定位
        for col, ddl in (
            ("frame_url", "TEXT"),
            ("page_url", "TEXT"),
            ("list_index", "INTEGER"),
            ("score_stage", "TEXT DEFAULT 'card'"),
            ("resume_opened_at", "TEXT"),
            ("locate_state", "TEXT"),
            ("greet_state", "TEXT"),
            ("greet_text", "TEXT"),
            ("greet_sent_at", "TEXT"),
            ("last_action_at", "TEXT"),
        ):
            if not has_col("boss_candidates", col):
                self.exe("ALTER TABLE boss_candidates ADD COLUMN " + col + " " + ddl)
        for col, ddl in (
            ("resume_cap", "INTEGER DEFAULT 3"),
            ("auto_open_resume", "INTEGER DEFAULT 0"),
            ("send_mode", "TEXT DEFAULT 'copy'"),
            ("scan_pages", "INTEGER DEFAULT 1"),
        ):
            if not has_col("boss_tasks", col):
                self.exe("ALTER TABLE boss_tasks ADD COLUMN " + col + " " + ddl)
        # 旧模式统一归为 Lite：不会自动打开简历，用户可手动切到 Standard
        self.exe("UPDATE boss_tasks SET mode='lite' WHERE mode IN ('readonly','review') OR mode IS NULL OR mode=''")
        # 老状态值映射到 V5 新状态
        self.exe("UPDATE candidates SET status='待联系' WHERE status='沟通中'")
        self.exe("UPDATE candidates SET status='已拒绝' WHERE status='不合适'")

        # ---------- V7.2：岗位批次编号 / 候选人批次归属 ----------
        for col, ddl in (("job_no", "TEXT"), ("batch", "TEXT DEFAULT '第1批'")):
            if not has_col("jobs", col):
                self.exe("ALTER TABLE jobs ADD COLUMN " + col + " " + ddl)
        if not has_col("candidates", "job_id"):
            self.exe("ALTER TABLE candidates ADD COLUMN job_id INTEGER")
        # 索引必须在补列之后创建（老库直接建会因缺列报错）
        try:
            self.exe("CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_job_no ON jobs(job_no) "
                     "WHERE job_no IS NOT NULL AND job_no != ''")
            self.exe("CREATE INDEX IF NOT EXISTS idx_candidates_job_id ON candidates(job_id)")
        except Exception:
            pass
        # 历史岗位补编号：同一岗位名称的不同批次也各自分配唯一编号
        for r in self.q("SELECT id,created_at FROM jobs "
                        "WHERE job_no IS NULL OR job_no='' ORDER BY id"):
            no = self._alloc_job_no(self._year_of(r.get("created_at")))
            self.exe("UPDATE jobs SET job_no=?, "
                     "batch=CASE WHEN batch IS NULL OR batch='' THEN '第1批' ELSE batch END "
                     "WHERE id=?", (no, r["id"]))
        # 历史候选人按「意向岗位」文本回填到最早的匹配批次；
        # 只归入一个批次，避免同一人跨批次重复计数。
        jobs = self.q("SELECT id,title FROM jobs WHERE title IS NOT NULL AND title!='' ORDER BY id")
        for c in self.q("SELECT id,intended_job FROM candidates WHERE job_id IS NULL "
                        "AND intended_job IS NOT NULL AND intended_job!=''"):
            ij = str(c.get("intended_job") or "")
            for j in jobs:
                t = str(j.get("title") or "")
                if t and (t in ij or ij in t):
                    self.exe("UPDATE candidates SET job_id=? WHERE id=?",
                             (j["id"], c["id"]))
                    break

        # ---------- V7.3：岗位同步 / 双来源渠道 / 恢复 / 只读守卫 ----------
        # 注意：source_channel 故意不加 DEFAULT，这样存量行是 NULL，可用
        # 「IS NULL」做一次性迁移，且重启不会覆盖用户人工确认过的渠道。
        v732_cols = {
            "boss_candidates": (
                ("source_channel", "TEXT"),
                ("delivered_at", "TEXT"),
                ("applied_job", "TEXT"),
                ("inbox_unread", "INTEGER DEFAULT 0"),
                ("processed_at", "TEXT"),
                ("revive_count", "INTEGER DEFAULT 0"),
                ("last_revive_at", "TEXT"),
                ("revive_reason", "TEXT"),
                ("cooldown_until", "TEXT"),
                ("last_them_msg_at", "TEXT"),
                ("first_seen_at", "TEXT"),
            ),
            "jobs": (
                ("boss_job_id", "TEXT"),
                ("boss_job_status", "TEXT"),
                ("jd_raw", "TEXT"),
                ("jd_json", "TEXT"),
                ("salary_min", "TEXT"),
                ("salary_max", "TEXT"),
                ("must_have", "TEXT"),
                ("sync_source", "TEXT"),
                ("synced_at", "TEXT"),
            ),
            "boss_tasks": (
                ("channel_config", "TEXT"),
                ("reply_sla_minutes", "INTEGER DEFAULT 30"),
                ("revive_enabled", "INTEGER DEFAULT 0"),
                ("revive_daily_cap", "INTEGER DEFAULT 10"),
                ("test_mode", "INTEGER DEFAULT 1"),
                ("guard_config", "TEXT"),
            ),
        }
        for table, cols in v732_cols.items():
            for col, ddl in cols:
                if not has_col(table, col):
                    self.exe("ALTER TABLE %s ADD COLUMN %s %s" % (table, col, ddl))

        self.exe("""CREATE TABLE IF NOT EXISTS boss_job_postings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id INTEGER,
            boss_job_id TEXT,
            title TEXT, salary_text TEXT, city TEXT, exp_text TEXT, edu_text TEXT,
            status TEXT, jd_raw TEXT, jd_json TEXT,
            field_completeness INTEGER DEFAULT 0,
            mapped_state TEXT DEFAULT 'auto',
            account_tag TEXT,
            first_synced_at TEXT, last_synced_at TEXT,
            UNIQUE(boss_job_id)
        )""")
        self.exe("""CREATE TABLE IF NOT EXISTS boss_revive_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id INTEGER, task_id INTEGER,
            layer TEXT, from_status TEXT, to_status TEXT,
            job_no TEXT, batch TEXT, reason TEXT,
            score_before INTEGER, score_after INTEGER,
            dry_run INTEGER DEFAULT 0, result TEXT, created_at TEXT
        )""")
        self.exe("""CREATE TABLE IF NOT EXISTS boss_guard_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER, candidate_id INTEGER,
            intended_action TEXT, blocked_by TEXT, detail TEXT,
            url TEXT, created_at TEXT
        )""")

        # 存量迁移：推荐页 → recommend；聊天页 → unknown（D7 严禁自动判 delivered）
        self.exe("UPDATE boss_candidates SET source_channel='recommend' "
                 "WHERE source_channel IS NULL AND source_page='recommend'")
        self.exe("UPDATE boss_candidates SET source_channel='unknown' "
                 "WHERE source_channel IS NULL AND (source_page='chat' "
                 "OR source_page IS NULL OR source_page='')")
        self.exe("UPDATE boss_candidates SET source_channel='unknown' "
                 "WHERE source_channel IS NULL")

        # 索引必须在补列 / 建表之后创建（老库直接建会因缺列报错）
        try:
            self.exe("CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_boss_id ON jobs(boss_job_id) "
                     "WHERE boss_job_id IS NOT NULL AND boss_job_id != ''")
            self.exe("CREATE INDEX IF NOT EXISTS idx_boss_cand_channel "
                     "ON boss_candidates(source_channel)")
            self.exe("CREATE INDEX IF NOT EXISTS idx_boss_cand_processed "
                     "ON boss_candidates(processed_at)")
            self.exe("CREATE INDEX IF NOT EXISTS idx_guard_log_created "
                     "ON boss_guard_log(created_at)")
            self.exe("CREATE INDEX IF NOT EXISTS idx_revive_log_cand "
                     "ON boss_revive_log(candidate_id)")
        except Exception:
            pass

    # ---------- V7.2 岗位编号 ----------
    @staticmethod
    def _year_of(text):
        s = str(text or "")
        return int(s[:4]) if len(s) >= 4 and s[:4].isdigit() else datetime.now().year

    def _alloc_job_no(self, year):
        """生成 JOB-YYYY-NNNN，避开已有编号（含用户自定义编号）。"""
        prefix = "JOB-%s-" % year
        n = 1
        row = self.one("SELECT job_no FROM jobs WHERE job_no LIKE ? "
                       "ORDER BY job_no DESC LIMIT 1", (prefix + "%",))
        if row and row.get("job_no"):
            try:
                n = int(str(row["job_no"]).rsplit("-", 1)[-1]) + 1
            except (ValueError, IndexError):
                n = 1
        while True:
            no = "%s%04d" % (prefix, n)
            if not self.one("SELECT id FROM jobs WHERE job_no=?", (no,)):
                return no
            n += 1

    def next_job_no(self):
        """新岗位批次的建议编号（前端点「新增岗位」时预填）。"""
        return self._alloc_job_no(datetime.now().year)

    # ---------- 通用 ----------
    def q(self, sql, args=()):
        cur = self.conn.execute(sql, args)
        return [dict(r) for r in cur.fetchall()]

    def one(self, sql, args=()):
        cur = self.conn.execute(sql, args)
        r = cur.fetchone()
        return dict(r) if r else None

    def exe(self, sql, args=()):
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur.lastrowid

    # ---------- 岗位 ----------
    def list_jobs(self, status=None, archived=None):
        """archived: None/0=未归档（默认）；1=已归档；all=全部"""
        sql = "SELECT * FROM jobs WHERE 1=1"
        args = []
        if archived == "all":
            pass
        elif archived == "1":
            sql += " AND COALESCE(archived,0)=1"
        else:
            sql += " AND COALESCE(archived,0)=0"
        if status:
            sql += " AND status=?"
            args.append(status)
        sql += " ORDER BY id DESC"
        return self.q(sql, args)

    def get_job(self, jid):
        return self.one("SELECT * FROM jobs WHERE id=?", (jid,))

    def add_job(self, d):
        t = now()
        # V7.2：每次招聘（批次）都有唯一岗位编号；留空则按创建年份自动分配
        job_no = str(d.get("job_no") or "").strip()
        if not job_no:
            job_no = self._alloc_job_no(self._year_of(t))
        if self.one("SELECT id FROM jobs WHERE job_no=?", (job_no,)):
            raise ValueError("岗位编号「%s」已存在，请换一个编号" % job_no)
        batch = str(d.get("batch") or "").strip() or "第1批"
        return self.exe(
            """INSERT INTO jobs (title,department,salary_budget,responsibility,requirement,
               education,experience,skills,city,headcount,owner,deadline,status,notes,
               talent_profile,archived,job_no,batch,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (d.get("title"), d.get("department"), d.get("salary_budget"),
             d.get("responsibility"), d.get("requirement"), d.get("education"),
             d.get("experience"), d.get("skills"), d.get("city"),
             d.get("headcount"), d.get("owner"), d.get("deadline"),
             d.get("status", "招聘中"), d.get("notes"), d.get("talent_profile"),
             1 if str(d.get("archived") or 0) not in ("0", "", "None", "False") else 0,
             job_no, batch, t, t))

    def update_job(self, jid, d):
        d = dict(d)
        # 编号唯一性校验；空值视为不修改编号
        if "job_no" in d:
            no = str(d.get("job_no") or "").strip()
            if no:
                dup = self.one("SELECT id FROM jobs WHERE job_no=? AND id!=?", (no, jid))
                if dup:
                    raise ValueError("岗位编号「%s」已被其他批次使用" % no)
                d["job_no"] = no
            else:
                d.pop("job_no")
        fields = ["title","department","salary_budget","responsibility","requirement",
                  "education","experience","skills","city","headcount","owner","deadline",
                  "status","notes","talent_profile","archived","job_no","batch"]
        sets, vals = [], []
        for f in fields:
            if f in d:
                sets.append(f"{f}=?")
                vals.append(d[f])
        if not sets:
            return
        sets.append("updated_at=?")
        vals.append(now())
        vals.append(jid)
        self.exe(f"UPDATE jobs SET {','.join(sets)} WHERE id=?", vals)

    def archive_job(self, jid, flag=True):
        self.exe("UPDATE jobs SET archived=?, updated_at=? WHERE id=?",
                 (1 if flag else 0, now(), jid))

    def del_job(self, jid):
        self.exe("DELETE FROM jobs WHERE id=?", (jid,))
        self.exe("DELETE FROM candidate_jobs WHERE job_id=?", (jid,))

    # ---------- 候选人 ----------
    def list_candidates(self, filters=None):
        sql = "SELECT * FROM candidates WHERE 1=1"
        args = []
        f = filters or {}
        # 归档过滤：archived=1 只看已归档；archived=0 只看未归档（默认）；all 全部
        arch = f.get("archived")
        if arch == "all":
            pass
        elif arch == "1":
            sql += " AND archived=1"
        else:
            sql += " AND archived=0"
        if f.get("status"):
            sql += " AND status=?"
            args.append(f["status"])
        if f.get("match_result"):
            sql += " AND match_result=?"
            args.append(f["match_result"])
        if f.get("intended_job"):
            sql += " AND intended_job LIKE ?"
            args.append(f"%{f['intended_job']}%")
        if f.get("education"):
            sql += " AND education=?"
            args.append(f["education"])
        if f.get("english_level"):
            sql += " AND english_level LIKE ?"
            args.append(f"%{f['english_level']}%")
        if f.get("location"):
            sql += " AND location LIKE ?"
            args.append(f"%{f['location']}%")
        if f.get("gender"):
            sql += " AND gender=?"
            args.append(f["gender"])
        # 逐列模糊筛选（Excel 表头筛选用）
        for _c in ("name", "school", "skills", "phone", "wechat", "email", "notes", "source", "interview_time"):
            if f.get(_c):
                sql += f" AND {_c} LIKE ?"
                args.append(f"%{f[_c]}%")
        if f.get("score_min") is not None and f.get("score_min") != "":
            sql += " AND match_score>=?"
            args.append(int(f["score_min"]))
        if f.get("score_max") is not None and f.get("score_max") != "":
            sql += " AND match_score<=?"
            args.append(int(f["score_max"]))
        if f.get("years_min") is not None and f.get("years_min") != "":
            sql += " AND years_exp>=?"
            args.append(int(f["years_min"]))
        if f.get("years_max") is not None and f.get("years_max") != "":
            sql += " AND years_exp<=?"
            args.append(int(f["years_max"]))
        if f.get("date_from"):
            sql += " AND created_at>=?"
            args.append(str(f["date_from"]) + " 00:00:00")
        if f.get("date_to"):
            sql += " AND created_at<=?"
            args.append(str(f["date_to"]) + " 23:59:59")
        if f.get("keyword"):
            kw = f"%{f['keyword']}%"
            sql += " AND (name LIKE ? OR skills LIKE ? OR school LIKE ? OR notes LIKE ?)"
            args += [kw, kw, kw, kw]
        order = f.get("order", "match_score DESC")
        _cols = ["name","gender","location","school","education","english_level",
                 "years_exp","intended_job","skills","salary_expect","status",
                 "match_score","match_result","source","phone","wechat","email",
                 "notes","interview_time","created_at","updated_at"]
        allowed = set(_c + " " + _d for _c in _cols for _d in ("ASC", "DESC"))
        if order not in allowed:
            order = "match_score DESC"
        sql += f" ORDER BY {order}"
        return self.q(sql, args)

    def get_candidate(self, cid):
        return self.one("SELECT * FROM candidates WHERE id=?", (cid,))

    def add_candidate(self, d):
        t = now()
        cid = self.exe(
            """INSERT INTO candidates (name,gender,location,school,education,english_level,
               years_exp,intended_job,skills,salary_expect,status,match_score,match_result,
               match_analysis,source,phone,wechat,email,raw_text,notes,work_experience,
               project_experience,interview_time,job_id,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (d.get("name"), d.get("gender"), d.get("location"), d.get("school"),
             d.get("education"), d.get("english_level"), d.get("years_exp"),
             d.get("intended_job"), d.get("skills"), d.get("salary_expect"),
             d.get("status", "待联系"), d.get("match_score"), d.get("match_result"),
             d.get("match_analysis"), d.get("source", "手动录入"), d.get("phone"),
             d.get("wechat"), d.get("email"), d.get("raw_text"), d.get("notes"),
             d.get("work_experience"), d.get("project_experience"),
             d.get("interview_time"), d.get("job_id") or None, t, t))
        self.log(cid, "录入", f"来源: {d.get('source', '手动录入')}")
        return cid

    def update_candidate(self, cid, d, operator="手动"):
        old = self.get_candidate(cid)
        fields = ["name","gender","location","school","education","english_level",
                  "years_exp","intended_job","skills","salary_expect","status",
                  "match_score","match_result","match_analysis","phone","wechat",
                  "email","notes","work_experience","project_experience",
                  "interview_time","job_id","source"]
        sets, vals = [], []
        for f in fields:
            if f in d:
                sets.append(f"{f}=?")
                vals.append(d[f])
        if not sets:
            return
        sets.append("updated_at=?")
        vals.append(now())
        vals.append(cid)
        self.exe(f"UPDATE candidates SET {','.join(sets)} WHERE id=?", vals)
        # 状态变更记录
        if "status" in d and old and old.get("status") != d["status"]:
            self.log(cid, "状态变更", f"{old.get('status')} → {d['status']}")
        elif sets and operator == "手动":
            self.log(cid, "编辑", "更新候选人信息")

    def del_candidate(self, cid):
        self.exe("DELETE FROM candidates WHERE id=?", (cid,))
        self.exe("DELETE FROM candidate_jobs WHERE candidate_id=?", (cid,))
        self.exe("DELETE FROM activity_logs WHERE candidate_id=?", (cid,))
        try:
            # V7.4：删除候选人时解除简历关联，文件本身保留，便于追溯
            self.exe("UPDATE resume_files SET candidate_id=NULL WHERE candidate_id=?", (cid,))
        except Exception:
            pass

    # ---------- 归档 ----------
    def archive_candidate(self, cid, flag=True):
        self.exe("UPDATE candidates SET archived=?, updated_at=? WHERE id=?",
                 (1 if flag else 0, now(), cid))
        self.log(cid, "归档" if flag else "取消归档", "")

    # ---------- 面试日程 ----------
    def list_interviews(self, month):
        """按月份查面试安排（YYYY-MM），按时间升序，返回姓名/岗位/状态/时间"""
        return self.q(
            "SELECT id,name,intended_job,status,interview_time FROM candidates "
            "WHERE archived=0 AND interview_time IS NOT NULL AND interview_time != '' "
            "AND interview_time LIKE ? ORDER BY interview_time",
            (month + "%",))

    # ---------- 时间线 ----------
    def log(self, cid, action, detail=""):
        self.exe("INSERT INTO activity_logs (candidate_id,action,detail,created_at) VALUES (?,?,?,?)",
                 (cid, action, detail, now()))

    def get_logs(self, cid):
        return self.q("SELECT * FROM activity_logs WHERE candidate_id=? ORDER BY id DESC", (cid,))

    # ---------- 关联 ----------
    def set_candidate_job_match(self, cid, jid, score, result, analysis):
        self.exe("DELETE FROM candidate_jobs WHERE candidate_id=? AND job_id=?", (cid, jid))
        self.exe("INSERT INTO candidate_jobs (candidate_id,job_id,match_score,match_result,match_analysis) VALUES (?,?,?,?,?)",
                 (cid, jid, score, result, analysis))

    # ---------- 设置 ----------
    def get_settings(self):
        return {r["key"]: r["value"] for r in self.q("SELECT key,value FROM settings")}

    def set_setting(self, k, v):
        self.exe("INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)", (k, str(v)))

    # ---------- 导入记录 ----------
    def add_import_log(self, source, filename, count):
        self.exe("INSERT INTO import_logs (source,filename,count,created_at) VALUES (?,?,?,?)",
                 (source, filename, count, now()))

    # ---------- 统计（V7.2 口径） ----------
    def overview(self, filters=None):
        """岗位漏斗 / 总览统计。

        V7.2 三处口径变化：
        1. **包含已归档人员**：候选人取全量（archived=all），不再只统计「在处理中」的人；
           已录用后归档的人也必须计入漏斗末端的「录用 / 已录用」。
        2. **按招聘批次统计**：jobs 表一行 = 一次招聘 = 一个岗位编号，逐行输出，
           同一岗位名称的不同批次各自独立，互不混算。
        3. **精确归属**：候选人优先按 job_id 归入所属批次；历史未关联 job_id 的数据
           回退按「意向岗位」文本匹配，且只归入最早的一个批次，避免重复计数。
        """
        f = dict(filters or {})
        f["archived"] = "all"                      # 关键：把已归档人员算进来
        cands = self.list_candidates(f)
        jobs = self.list_jobs(None, "all")        # 历史（已归档）批次也要能统计

        status_count = {}
        archived_people = 0
        for c in cands:
            s = c.get("status") or "未知"
            status_count[s] = status_count.get(s, 0) + 1
            if c.get("archived"):
                archived_people += 1

        # 先按 job_id 精确分组（一个候选人只属于一个批次）
        by_id = {}
        unassigned = []
        for c in cands:
            jid = c.get("job_id")
            if jid:
                by_id.setdefault(int(jid), []).append(c)
            else:
                unassigned.append(c)
        # 历史数据兜底：按意向岗位文本归入匹配到的第一个批次
        for c in unassigned:
            ij = str(c.get("intended_job") or "")
            if not ij:
                continue
            for j in jobs:
                t = str(j.get("title") or "")
                if t and (t in ij or ij in t):
                    by_id.setdefault(j["id"], []).append(c)
                    break

        job_stat = []
        for j in jobs:
            matched = by_id.get(j["id"], [])
            funnel = {"total": len(matched), "contact": 0, "interview": 0,
                      "offer": 0, "hired": 0}
            for c in matched:
                st = c.get("status", "")
                if st in ("待联系", "待推荐", "待部门反馈"):
                    funnel["contact"] += 1
                if st in ("待面试", "面试中"):
                    funnel["interview"] += 1
                if st in ("待录用", "已录用"):
                    funnel["offer"] += 1
                if st == "已录用":
                    funnel["hired"] += 1
            job_stat.append({
                "id": j["id"],
                "job_no": j.get("job_no") or "",
                "batch": j.get("batch") or "",
                "title": j["title"],
                "department": j.get("department") or "",
                "status": j.get("status"),
                "archived": j.get("archived") or 0,
                "deadline": j.get("deadline"),
                "headcount": j.get("headcount"),
                "funnel": funnel,
            })
        return {
            "total_candidates": len(cands),
            "status_count": status_count,
            "job_stat": job_stat,
            "total_jobs": len(jobs),
            "include_archived_people": True,
            "include_archived_jobs": True,
            "archived_people_count": archived_people,
            "archived_job_count": sum(1 for j in jobs if j.get("archived")),
        }

    # ---------- V7：录用流程 / Offer 办理记录 ----------
    def add_offer_record(self, candidate_id, candidate_name, action="launch",
                         status="success", message="", output_dir="", exe_path=""):
        return self.exe(
            "INSERT INTO offer_records (candidate_id,candidate_name,action,status,"
            "message,output_dir,exe_path,created_at) VALUES (?,?,?,?,?,?,?,?)",
            (candidate_id, candidate_name, action, status, message,
             output_dir, exe_path, now()),
        )

    def list_offer_records(self, candidate_id=None, limit=50):
        sql = "SELECT * FROM offer_records WHERE 1=1"
        args = []
        if candidate_id is not None:
            sql += " AND candidate_id=?"
            args.append(candidate_id)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(max(1, min(500, int(limit))))
        return self.q(sql, args)

    def count_offer_records(self):
        row = self.one("SELECT COUNT(*) AS n FROM offer_records")
        return int(row["n"]) if row else 0

