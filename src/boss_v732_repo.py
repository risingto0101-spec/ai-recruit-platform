# -*- coding: utf-8 -*-
"""V7.3 新增表的数据访问层。

不改动 V7.3 的 boss_repository.py，避免回归。安全开关为全局配置，
存 settings 表（键前缀 v732_），这样没有 BOSS 任务时也能读守守卫。
"""
import json
from datetime import datetime, timedelta

import database
import boss_guard_core as G

_GUARD_KEY = "v732_guard"
_CHANNEL_KEY = "v732_channel_config"
_POSTINGS_CACHE_KEY = "v732_last_postings"


def _json_load(v, default=None):
    if v in (None, ""):
        return {} if default is None else default
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except (ValueError, TypeError):
        return {} if default is None else default


def _json_dump(v):
    return json.dumps(v, ensure_ascii=False)


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _dt(v):
    if isinstance(v, datetime):
        return v
    return G._parse_dt(v)


class V732Repo(object):
    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------ 安全底座
    def get_guard(self):
        raw = _json_load(self.db.get_settings().get(_GUARD_KEY), {})
        cfg = G.guard_defaults()
        cfg.update(_json_load(raw.get("guard_config"), {}))
        return {
            "test_mode": _int(raw.get("test_mode"), 1),
            "allow_resume_read": _int(raw.get("allow_resume_read"), 0),
            "guard_config": cfg,
            "stopped": bool(raw.get("stopped")),
            "reason": raw.get("reason") or "",
            "cooldown_until": raw.get("cooldown_until") or "",
            "stop_at": raw.get("stop_at") or "",
        }

    def set_guard(self, patch):
        cur = self.get_guard()
        p = patch or {}
        state = {
            "test_mode": _int(p.get("test_mode"), cur["test_mode"]),
            "allow_resume_read": _int(p.get("allow_resume_read"), cur["allow_resume_read"]),
            "stopped": cur["stopped"],
            "reason": cur["reason"],
            "cooldown_until": cur["cooldown_until"],
            "stop_at": cur["stop_at"],
            "guard_config": cur["guard_config"],
        }
        if p.get("guard_config") is not None:
            merged = G.guard_defaults()
            merged.update(state["guard_config"])
            merged.update(_json_load(p.get("guard_config"), {}))
            state["guard_config"] = merged
        # 独立字段也允许直接平铺传（前端表单兼容）
        for k in G.guard_defaults():
            if k in p:
                state["guard_config"][k] = p[k]
        # test_mode=1 时强制关闭 D12 二级开关，避免误开在线简历读取
        if state["test_mode"]:
            state["allow_resume_read"] = 0
        self.db.set_setting(_GUARD_KEY, _json_dump(state))
        return self.get_guard()

    def stop(self, reason="用户手动停止", cooldown_min=60):
        cur = self.get_guard()
        cd = (datetime.now() + timedelta(minutes=_int(cooldown_min, 60))).strftime(
            "%Y-%m-%d %H:%M:%S")
        cur.update({"stopped": True, "reason": str(reason or "用户手动停止"),
                    "cooldown_until": cd, "stop_at": database.now()})
        self.db.set_setting(_GUARD_KEY, _json_dump(cur))
        return self.get_guard()

    def resume(self):
        cur = self.get_guard()
        cur.update({"stopped": False, "reason": "", "cooldown_until": "", "stop_at": ""})
        self.db.set_setting(_GUARD_KEY, _json_dump(cur))
        return self.get_guard()

    def is_stopped(self):
        g = self.get_guard()
        if not g["stopped"]:
            return False, ""
        cd = _dt(g.get("cooldown_until"))
        # 冷却到期后不自动恢复（FR-54/L6：绝不自动恢复，需人工解除）
        if cd and cd < datetime.now():
            return True, g["reason"] + "（冷却已过，仍需人工解除急停）"
        return True, g["reason"] or "全局急停中"

    def log_guard(self, d):
        return self.db.exe(
            "INSERT INTO boss_guard_log "
            "(task_id,candidate_id,intended_action,blocked_by,detail,url,created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (d.get("task_id"), d.get("candidate_id"),
             str(d.get("intended_action") or "")[:200],
             str(d.get("blocked_by") or "")[:60],
             str(d.get("detail") or "")[:1000],
             str(d.get("url") or "")[:500],
             d.get("created_at") or database.now()))

    def guard_report(self, limit=100):
        rows = self.db.q("SELECT * FROM boss_guard_log ORDER BY id DESC LIMIT ?",
                         (min(500, max(1, _int(limit, 100))),))
        total = self.db.one("SELECT COUNT(*) AS n FROM boss_guard_log")
        by = {}
        for r in self.db.q("SELECT blocked_by, COUNT(*) AS n FROM boss_guard_log "
                           "GROUP BY blocked_by"):
            by[r.get("blocked_by") or "unknown"] = r["n"]
        # 只有「未被任何守卫拦下」的记录才代表实际发送；所有被拦的动作
        # 都是「本该执行但没执行」，属于干跑报告内容，不能算作发送。
        sends = self.db.one(
            "SELECT COUNT(*) AS n FROM boss_guard_log "
            "WHERE blocked_by IS NULL OR blocked_by='' OR blocked_by='sent'")
        blocked_sends = self.db.one(
            "SELECT COUNT(*) AS n FROM boss_guard_log "
            "WHERE intended_action LIKE '%send%' OR intended_action LIKE '%greet%' "
            "OR intended_action LIKE '%发送%' OR intended_action LIKE '%打招呼%'")
        return {
            "total": total["n"] if total else 0,
            "by_blocked_by": by,
            "send_intents": blocked_sends["n"] if blocked_sends else 0,
            "blocked_send_intents": blocked_sends["n"] if blocked_sends else 0,
            "actual_sends": sends["n"] if sends else 0,
            "zero_send_assert": (sends["n"] if sends else 0) == 0,
            "logs": rows,
        }

    # ------------------------------------------------------------ 岗位同步
    def cache_postings(self, postings):
        self.db.set_setting(_POSTINGS_CACHE_KEY, _json_dump(postings or []))

    def cached_postings(self):
        return _json_load(self.db.get_settings().get(_POSTINGS_CACHE_KEY), [])

    def list_jobs_for_map(self):
        return self.db.q(
            "SELECT id,title,salary_budget,city,boss_job_id,job_no,batch,status "
            "FROM jobs ORDER BY id")

    def update_job_jd(self, job_id, fields):
        """只更新 JD 字段；job_no / batch / status / owner 永不覆盖。"""
        sets, vals = [], []
        for k in G.JD_UPDATE_FIELDS:
            if k not in fields:
                continue
            v = fields[k]
            if isinstance(v, (dict, list)):
                v = _json_dump(v)
            sets.append(k + "=?")
            vals.append(v)
        sets.append("updated_at=?")
        vals.append(database.now())
        vals.append(job_id)
        self.db.exe("UPDATE jobs SET " + ",".join(sets) + " WHERE id=?", tuple(vals))

    def link_job(self, job_id, boss_job_id):
        # idx_jobs_boss_id 是唯一索引：一个 BOSS 职位只能对应一个本地招聘批次。
        # 先解绑其它持有该 ID 的岗位，再绑定目标，保证重映射是幂等且不会违反约束。
        self.db.exe("UPDATE jobs SET boss_job_id=NULL, updated_at=? "
                    "WHERE boss_job_id=? AND id<>?",
                    (database.now(), boss_job_id, job_id))
        self.db.exe("UPDATE jobs SET boss_job_id=?, sync_source='boss_sync', "
                    "synced_at=?, updated_at=? WHERE id=?",
                    (boss_job_id, database.now(), database.now(), job_id))

    def upsert_posting(self, posting, mapped, fields):
        bid = str(posting.get("boss_job_id") or "").strip()
        if not bid:
            return None
        row = self.db.one("SELECT id,first_synced_at FROM boss_job_postings "
                          "WHERE boss_job_id=?", (bid,))
        state = mapped.get("action")
        mapped_state = {"conflict": "conflict", "link": "confirmed",
                        "update": "confirmed", "create": "auto"}.get(state, "auto")
        data = (
            mapped.get("job_id"), bid, posting.get("title"),
            posting.get("salary_text"), posting.get("city"),
            posting.get("exp_text"), posting.get("edu_text"),
            posting.get("status"), posting.get("jd_raw") or "",
            _json_dump(fields), _int(fields.get("field_completeness")),
            posting.get("account_tag") or "", database.now(),
        )
        if row:
            self.db.exe(
                "UPDATE boss_job_postings SET job_id=?, title=?, salary_text=?, city=?, "
                "exp_text=?, edu_text=?, status=?, jd_raw=?, jd_json=?, "
                "field_completeness=?, account_tag=?, mapped_state=?, last_synced_at=? "
                "WHERE boss_job_id=?",
                (data[0], data[2], data[3], data[4], data[5], data[6], data[7],
                 data[8], data[9], data[10], data[11], mapped_state, data[12], bid))
            return row["id"]
        return self.db.exe(
            "INSERT INTO boss_job_postings "
            "(job_id,boss_job_id,title,salary_text,city,exp_text,edu_text,status,"
            " jd_raw,jd_json,field_completeness,mapped_state,account_tag,"
            " first_synced_at,last_synced_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (data[0], bid, data[2], data[3], data[4], data[5], data[6], data[7],
             data[8], data[9], data[10], mapped_state, data[11], data[12], data[12]))

    def list_postings(self):
        return self.db.q(
            "SELECT p.*, j.job_no, j.batch, j.title AS local_title "
            "FROM boss_job_postings p LEFT JOIN jobs j ON j.id=p.job_id "
            "ORDER BY p.id DESC")

    def confirm_posting(self, pid, job_id=None, create_new=False, add_job=None):
        row = self.db.one("SELECT * FROM boss_job_postings WHERE id=?", (pid,))
        if not row:
            return None, "映射记录不存在"
        if create_new:
            fields = _json_load(row.get("jd_json"), {})
            d = {k: fields.get(k) for k in G.JD_FIELDS}
            d["title"] = d.get("title") or row.get("title")
            d["salary_budget"] = d.get("salary_budget") or row.get("salary_text")
            d["city"] = d.get("city") or row.get("city")
            d["status"] = "招聘中"
            new_id = add_job(d) if add_job else None
            if not new_id:
                return None, "新建岗位失败"
            self.link_job(new_id, row["boss_job_id"])
            self.db.exe("UPDATE boss_job_postings SET job_id=?, mapped_state='confirmed' "
                        "WHERE id=?", (new_id, pid))
            return new_id, ""
        if not job_id:
            return None, "请指定要关联的岗位 ID"
        target = self.db.one("SELECT id,boss_job_id,job_no FROM jobs WHERE id=?", (job_id,))
        if not target:
            return None, "岗位不存在"
        bound = str(target.get("boss_job_id") or "").strip()
        if bound and bound != str(row["boss_job_id"] or "").strip():
            # 一个本地招聘批次只能对应一个 BOSS 职位；idx_jobs_boss_id 是唯一索引。
            return None, ("岗位 %s 已关联 BOSS 职位 %s，无法再关联 %s；"
                          "请选择「新建岗位」为该职位单独建档" %
                          (target.get("job_no") or target["id"], bound,
                           row["boss_job_id"]))
        self.link_job(job_id, row["boss_job_id"])
        self.db.exe("UPDATE boss_job_postings SET job_id=?, mapped_state='confirmed' "
                    "WHERE id=?", (job_id, pid))
        return job_id, ""

    # ------------------------------------------------------------ 渠道策略
    def channel_config(self):
        cfg = _json_load(self.db.get_settings().get(_CHANNEL_KEY), {})
        base = {
            "recommend": {
                "label": "推荐牛人", "score_threshold": 70, "per_run_cap": 3,
                "daily_cap": 20, "resume_cap": 3, "greeting_mode": "greet",
                "priority": "score_desc", "reply_sla_minutes": 0,
                "auto_send": False,
            },
            "delivered": {
                "label": "已投递", "score_threshold": 60, "per_run_cap": 0,
                "daily_cap": 0, "resume_cap": 0, "greeting_mode": "delivered",
                "priority": "delivered_at_asc", "reply_sla_minutes": 30,
                "auto_send": False,
            },
        }
        for k, v in base.items():
            v.update(_json_load(cfg.get(k), {}))
            v["auto_send"] = False  # R-1：任何渠道都不允许自动发送
            base[k] = v
        return base

    def set_channel_config(self, d):
        cur = self.channel_config()
        p = d or {}
        for k in ("recommend", "delivered"):
            if isinstance(p.get(k), dict):
                merged = dict(cur[k])
                merged.update(p[k])
                merged["auto_send"] = False
                cur[k] = merged
        # 也接受平铺 {recommend:..., delivered:...} 之外的整体覆盖
        if p.get("config") and isinstance(p["config"], dict):
            return self.set_channel_config(p["config"])
        self.db.set_setting(_CHANNEL_KEY, _json_dump(cur))
        return cur

    # ------------------------------------------------------------ 已投递收件箱
    def _channel_expr(self):
        return "COALESCE(NULLIF(source_channel,''), 'unknown')"

    def inbox_pending(self, limit=500):
        return self.db.q(
            "SELECT c.*, j.title AS job_title, j.job_no, j.batch "
            "FROM boss_candidates c LEFT JOIN jobs j ON j.id=c.job_id "
            "WHERE " + self._channel_expr() + "='delivered' "
            "AND (c.processed_at IS NULL OR c.processed_at='') "
            "ORDER BY COALESCE(c.delivered_at, c.first_seen_at, c.created_at) ASC "
            "LIMIT ?", (limit,))

    def unknown_candidates(self, limit=200):
        return self.db.q(
            "SELECT c.*, j.title AS job_title FROM boss_candidates c "
            "LEFT JOIN jobs j ON j.id=c.job_id "
            "WHERE " + self._channel_expr() + "='unknown' ORDER BY c.id DESC LIMIT ?",
            (limit,))

    def mark_inbox(self, ids):
        ids = [_int(i) for i in (ids or []) if _int(i)]
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        self.db.exe("UPDATE boss_candidates SET processed_at=?, updated_at=? "
                    "WHERE id IN (" + marks + ")",
                    tuple([database.now(), database.now()] + ids))
        return len(ids)

    def confirm_channel(self, cid, channel):
        ch = str(channel or "").lower()
        if ch == "ignored":
            ch = "unknown"
        if ch not in G.CHANNELS:
            return False, "渠道必须是 recommend/delivered/revived/unknown"
        row = self.db.one("SELECT id FROM boss_candidates WHERE id=?", (cid,))
        if not row:
            return False, "候选人不存在"
        self.db.exe("UPDATE boss_candidates SET source_channel=?, updated_at=? WHERE id=?",
                    (ch, database.now(), cid))
        return True, ""

    def candidates_by_channel(self, channel=None, limit=500):
        if channel:
            return self.db.q(
                "SELECT * FROM boss_candidates WHERE " + self._channel_expr() +
                "=? ORDER BY id DESC LIMIT ?", (channel, limit))
        return self.db.q("SELECT * FROM boss_candidates ORDER BY id DESC LIMIT ?", (limit,))

    # ------------------------------------------------------------ 恢复引擎
    def all_candidates(self, limit=2000):
        return self.db.q(
            "SELECT c.*, j.job_no, j.batch, j.title AS job_title "
            "FROM boss_candidates c LEFT JOIN jobs j ON j.id=c.job_id "
            "ORDER BY c.id LIMIT ?", (limit,))

    def revive_scan(self, cfg=None, now=None):
        groups = {"R1": [], "R2": [], "R3": [], "R4": [], "R5": []}
        for c in self.all_candidates():
            layer = G.revive_layer(c, now, cfg)
            if layer in groups:
                groups[layer].append({
                    "id": c.get("id"), "name": c.get("name"),
                    "status": c.get("status"), "match_score": c.get("match_score"),
                    "revive_count": _int(c.get("revive_count")),
                    "cooldown_until": c.get("cooldown_until"),
                    "job_no": c.get("job_no"), "batch": c.get("batch"),
                    "last_them_msg_at": c.get("last_them_msg_at"),
                })
        return {
            "layers": groups,
            "counts": dict((k, len(v)) for k, v in groups.items()),
            "note": "R5 为永久排除人群，任何情况下都不恢复",
        }

    def log_revive(self, d):
        return self.db.exe(
            "INSERT INTO boss_revive_log "
            "(candidate_id,task_id,layer,from_status,to_status,job_no,batch,reason,"
            " score_before,score_after,dry_run,result,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (d.get("candidate_id"), d.get("task_id"), d.get("layer"),
             d.get("from_status"), d.get("to_status"), d.get("job_no"),
             d.get("batch"), d.get("reason"), d.get("score_before"),
             d.get("score_after"), 1 if d.get("dry_run") else 0,
             d.get("result"), database.now()))

    def exclude(self, cid, reason=""):
        row = self.db.one("SELECT * FROM boss_candidates WHERE id=?", (cid,))
        if not row:
            return False, "候选人不存在"
        self.db.exe("UPDATE boss_candidates SET status='blocked', cooldown_until=?, "
                    "revive_reason=?, updated_at=? WHERE id=?",
                    ("2099-12-31 23:59:59", str(reason or "用户加入不恢复名单"),
                     database.now(), cid))
        if row.get("boss_id"):
            self.db.exe("INSERT OR IGNORE INTO boss_blacklist (boss_id,name,reason,created_at) "
                        "VALUES (?,?,?,?)",
                        (row["boss_id"], row.get("name") or "",
                         str(reason or "不恢复名单"), database.now()))
        return True, ""
