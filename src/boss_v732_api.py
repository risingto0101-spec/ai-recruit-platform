# -*- coding: utf-8 -*-
"""V7.3 BOSS 只读工作台 API 蓝图（P0 安全底座 / P1 岗位同步 / P2 已投递 /
P3 双路径策略 / P4 恢复候选人）。

以工厂函数注入依赖，app.py 只需两行接线。所有表由 database.DB._migrate()
幂等创建，老 data.db 直接可用。

安全边界（重要）：
- R-1 架构级只读：任何「对 BOSS 发送/打招呼/预填」动作，无论 test_mode
  为何值，一律无条件短路，blocked_by='readonly_guard'。
- test_mode=1：其余写动作（审批状态变更、恢复执行）短路为 dry_run，
  只写 boss_guard_log。
- 本地台账 / 岗位库 / 安全配置属于「平台本地写」：允许落库，但会记
  boss_guard_log 标记 local_only，便于干跑报告审计「零 POST 到 zhipin.com」。
"""
import json
import time
from datetime import datetime, timedelta

from flask import Blueprint, Response, jsonify, request, stream_with_context

import ai_client
import boss_guard_core as G
import boss_screening
import database
import local_parser
from boss_v732_repo import V732Repo, _int, _json_dump, _json_load

#: 任何情况下都不允许执行的动作（R-1，架构级红线，不依赖配置项）
HARD_BLOCK_ACTIONS = (
    "send_message", "send_greeting", "send_reply", "send", "greet",
    "prefill", "auto_send", "exchange_contact", "click_send", "打招呼", "发送",
)


def _ok(data=None, **kw):
    r = {"success": True}
    if data is not None:
        r["data"] = data
    r.update(kw)
    return jsonify(r)


def _fail(msg, code=400):
    return jsonify({"success": False, "error": str(msg)}), code


def create_blueprint(db, get_cfg, boss_repo, version="7.4.0"):
    bp = Blueprint("boss_v732", __name__)
    repo = V732Repo(db)

    # ------------------------------------------------------------ 内部工具
    def _body():
        return request.get_json(force=True, silent=True) or {}

    def _is_hard_blocked(action):
        a = str(action or "").lower()
        return any(w in a for w in HARD_BLOCK_ACTIONS)

    def _short_circuit(action, detail=""):
        """返回 dry_run 响应；不短路则 None。总线：硬只读 > 急停 > test_mode。"""
        g = repo.get_guard()
        stopped, reason = repo.is_stopped()
        if _is_hard_blocked(action):
            blocked_by = "readonly_guard"
            why = "R-1 架构级只读红线：平台永不发送任何信息，与配置无关"
        else:
            d = G.apply_guard({"test_mode": g["test_mode"]}, action, stopped=stopped)
            if not d:
                return None
            blocked_by, why = d["blocked_by"], d["detail"]
        repo.log_guard({"intended_action": action, "blocked_by": blocked_by,
                        "detail": (why + ("；" + detail if detail else ""))[:1000],
                        "url": ""})
        return _ok({"dry_run": True, "intended_action": action,
                    "blocked_by": blocked_by, "detail": why,
                    "test_mode": g["test_mode"]})

    def _local_log(action, detail=""):
        """本地台账写入的审计标记（不算对 BOSS 的动作）。"""
        repo.log_guard({"intended_action": action,
                        "blocked_by": "local_only",
                        "detail": detail or "仅写本地 SQLite，未触碰 BOSS"})

    def _guard_cfg():
        return repo.get_guard()["guard_config"]

    def _rescore(c, cfg):
        """FR-31：每次恢复必须重新评分，禁止沿用旧 match_score。"""
        job = None
        if c.get("job_id"):
            try:
                job = db.get_job(c["job_id"])
            except Exception:
                job = None
        if not job:
            job = {"title": c.get("job_title") or "", "requirement": "",
                   "education": "", "experience": "", "skills": "",
                   "city": "", "salary_budget": ""}
        try:
            r = boss_screening.screen(cfg or {}, job, c, {}, use_ai=False, template="")
            return _int(r.get("score"))
        except Exception:
            return _int(c.get("match_score"))

    # ============================================================ P0 安全底座
    @bp.route("/api/boss/guard/state", methods=["GET"])
    def guard_state():
        g = repo.get_guard()
        return _ok({
            "test_mode": g["test_mode"],
            "allow_resume_read": g["allow_resume_read"],
            "guard_config": g["guard_config"],
            "config": g["guard_config"],
            "stopped": g["stopped"],
            "reason": g["reason"],
            "cooldown_until": g["cooldown_until"],
            "version": version,
            "readonly_hard_guarantee": True,
        })

    @bp.route("/api/boss/guard/config", methods=["GET"])
    def guard_config_get():
        return _ok(repo.get_guard())

    @bp.route("/api/boss/guard/config", methods=["POST"])
    def guard_config_set():
        d = _body()
        state = repo.set_guard(d)
        _local_log("guard_config_update", "更新只读/反封号配置（test_mode=%s）" %
                   state["test_mode"])
        return _ok(state)

    @bp.route("/api/boss/guard/report", methods=["GET"])
    def guard_report():
        try:
            limit = _int(request.args.get("limit"), 100)
        except (TypeError, ValueError):
            limit = 100
        r = repo.guard_report(limit)
        r["assert_text"] = ("真实账号验收：连跑 30 分钟，零发送 / 零写入 / "
                            "零 POST 到 zhipin.com")
        return _ok(r)

    @bp.route("/api/boss/guard/stop", methods=["POST"])
    def guard_stop():
        d = _body()
        state = repo.stop(d.get("reason") or "用户手动停止",
                          d.get("cooldown_min") or 60)
        _local_log("kill_switch", "一键急停：%s" % state["reason"])
        return _ok(state)

    @bp.route("/api/boss/guard/resume", methods=["POST"])
    def guard_resume():
        d = _body()
        if str(d.get("confirm", "1")) in ("0", "false", "False"):
            return _fail("解除急停需要显式确认")
        state = repo.resume()
        _local_log("kill_switch_resume", "人工解除全局急停")
        return _ok(state)

    @bp.route("/api/boss/guard/event", methods=["POST"])
    def guard_event():
        """插件上报拦截/风险事件：test_mode 下唯一允许写入的表。"""
        d = _body()
        detail = str(d.get("detail") or "")
        risk = G.detect_risk(detail) or G.detect_risk(str(d.get("intended_action") or ""))
        if str(d.get("blocked_by") or "") == "risk_signal" and not risk:
            risk = "插件上报风险信号"
        repo.log_guard({
            "task_id": d.get("task_id"), "candidate_id": d.get("candidate_id"),
            "intended_action": d.get("intended_action") or "unknown",
            "blocked_by": d.get("blocked_by") or "readonly_guard",
            "detail": detail[:1000], "url": d.get("url") or "",
            "created_at": d.get("created_at") or database.now(),
        })
        state = repo.get_guard()
        if risk:
            state = repo.stop("风险信号：%s" % risk,
                              _int(_guard_cfg().get("risk_cooldown_min"), 60))
            return _ok({"logged": True, "stopped": True, "risk": risk,
                        "state": state})
        return _ok({"logged": True, "stopped": state["stopped"], "state": state})

    @bp.route("/api/boss/actions/dispatch", methods=["POST"])
    def actions_dispatch():
        """统一的「对 BOSS 动作」入口：验证 test_mode / 硬只读短路。"""
        d = _body()
        action = str(d.get("action") or "send_message")
        sc = _short_circuit(action, str(d.get("detail") or ""))
        if sc is not None:
            return sc
        # 理论上 R-1 下不会走到这里；保留显式拒绝，避免将来误开
        return _fail("R-1：平台不代理任何 BOSS 写入动作")

    # ============================================================ P1 岗位同步
    @bp.route("/api/boss/jobs/cache", methods=["POST"])
    def jobs_cache():
        d = _body()
        postings = d.get("postings") or []
        if not isinstance(postings, list):
            return _fail("postings 必须是数组")
        repo.cache_postings(postings[:200])
        _local_log("jobs_cache", "缓存 %d 条插件只读采集的职位" % len(postings[:200]))
        return _ok({"cached": len(postings[:200])})

    @bp.route("/api/boss/jobs/sync", methods=["POST"])
    def jobs_sync():
        stopped, reason = repo.is_stopped()
        if stopped:
            return _fail("全局急停中：%s" % reason, 423)
        d = _body()
        postings = d.get("postings")
        if not isinstance(postings, list) or not postings:
            postings = repo.cached_postings()
        if not isinstance(postings, list):
            postings = []
        account_tag = str(d.get("account_tag") or "default")
        cfg = get_cfg() or {}
        use_ai = bool(d.get("use_ai")) and bool(cfg.get("deepseek_api_key"))
        report = {"created": 0, "updated": 0, "skipped": 0, "conflict": 0,
                  "failed": 0, "details": [], "account_tag": account_tag,
                  "test_mode": repo.get_guard()["test_mode"],
                  "synced_at": database.now(), "total": len(postings)}
        if not postings:
            report["details"].append({"boss_job_id": "", "action": "skipped",
                                      "reason": "没有待同步职位：请先在插件里扫描已发布岗位"})
            return _ok(dict(report, report=report))

        for p in postings[:200]:
            if not isinstance(p, dict):
                report["failed"] += 1
                continue
            bid = str(p.get("boss_job_id") or "").strip()
            raw = str(p.get("jd_raw") or "")
            try:
                # ① 复用既有解析链：AI（可选） → local_parser 兜底 → normalize_jd 合并
                structured = {}
                if use_ai and raw.strip():
                    try:
                        prompt = ai_client.JD_SYNC_PROMPT.replace(
                            "{jd}", raw[:12000])
                        structured = ai_client.chat_json(
                            cfg, prompt, raw[:12000]) or {}
                    except Exception:
                        structured = {}
                if not structured:
                    try:
                        structured = local_parser.parse_job_text(raw) or {}
                    except Exception:
                        structured = {}
                fields = G.normalize_jd(raw, structured)
                fields["boss_job_status"] = p.get("status") or ""
                fields["sync_source"] = "boss_sync"
                fields["synced_at"] = database.now()

                # ② 幂等映射
                mapped = G.map_job(p, repo.list_jobs_for_map())
                action = mapped["action"]
                job_id = mapped.get("job_id")
                if action == "update":
                    repo.update_job_jd(job_id, fields)   # 绝不覆盖 job_no/batch/status
                    report["updated"] += 1
                elif action == "link":
                    repo.link_job(job_id, bid)
                    repo.update_job_jd(job_id, fields)
                    report["updated"] += 1
                elif action == "create":
                    jd = {k: fields.get(k) for k in G.JD_FIELDS}
                    jd["title"] = jd.get("title") or p.get("title") or "未命名岗位"
                    jd["salary_budget"] = jd.get("salary_budget") or p.get("salary_text")
                    jd["city"] = jd.get("city") or p.get("city")
                    jd["status"] = "招聘中"
                    new_id = db.add_job(jd)               # 自动 JOB-YYYY-NNNN + 第1批
                    repo.link_job(new_id, bid)
                    repo.update_job_jd(new_id, fields)
                    job_id = new_id
                    report["created"] += 1
                elif action == "conflict":
                    report["conflict"] += 1
                else:
                    report["skipped"] += 1

                posting = dict(p, account_tag=account_tag)
                repo.upsert_posting(posting, dict(mapped, job_id=job_id), fields)
                report["details"].append({
                    "boss_job_id": bid, "title": p.get("title"),
                    "action": action, "job_id": job_id,
                    "reason": mapped.get("reason"),
                    "field_completeness": fields["field_completeness"],
                })
            except Exception as e:
                report["failed"] += 1
                report["details"].append({"boss_job_id": bid, "action": "failed",
                                          "reason": str(e)[:300]})
        repo.cache_postings(postings[:200])
        _local_log("jobs_sync", "本地岗位库同步：新增%d/更新%d/冲突%d/失败%d" %
                   (report["created"], report["updated"], report["conflict"],
                    report["failed"]))
        return _ok(dict(report, report=report))

    @bp.route("/api/boss/jobs/postings", methods=["GET"])
    def jobs_postings():
        rows = repo.list_postings()
        return _ok({"postings": rows, "items": rows, "list": rows,
                    "count": len(rows)})

    @bp.route("/api/boss/jobs/postings/<int:pid>/confirm", methods=["POST"])
    def jobs_posting_confirm(pid):
        d = _body()
        jid, err = repo.confirm_posting(
            pid, job_id=d.get("job_id"), create_new=bool(d.get("create_new")),
            add_job=db.add_job)
        if err:
            return _fail(err)
        _local_log("posting_confirm", "人工确认映射 postings#%s → jobs#%s" % (pid, jid))
        return _ok({"job_id": jid, "posting_id": pid, "mapped_state": "confirmed"})

    # ============================================================ P2 / P3
    @bp.route("/api/boss/channels/config", methods=["GET"])
    def channels_config_get():
        cfg = repo.channel_config()
        return _ok({"config": cfg, "recommend": cfg["recommend"],
                    "delivered": cfg["delivered"]})

    @bp.route("/api/boss/channels/config", methods=["POST"])
    def channels_config_set():
        cfg = repo.set_channel_config(_body())
        _local_log("channel_config_update", "更新 recommend/delivered 双路径策略档")
        return _ok({"config": cfg, "recommend": cfg["recommend"],
                    "delivered": cfg["delivered"]})

    @bp.route("/api/boss/channels/priority", methods=["GET"])
    def channels_priority():
        """FR-11 / FR-25：推荐按分降序可挑 TopN；已投递按投递时间升序全量。"""
        ch = str(request.args.get("channel") or "recommend")
        limit = _int(request.args.get("limit"), 50)
        rows = repo.candidates_by_channel(ch, 500)
        if ch == "recommend":
            rows = sorted(rows, key=lambda r: _int(r.get("match_score")), reverse=True)
        else:
            rows = sorted(rows, key=lambda r: (r.get("delivered_at") or
                                               r.get("first_seen_at") or
                                               r.get("created_at") or ""))
        out = []
        for r in rows[:limit]:
            out.append({"id": r.get("id"), "name": r.get("name"),
                        "match_score": r.get("match_score"),
                        "band": G.score_band(r.get("match_score")),
                        "delivered_at": r.get("delivered_at"),
                        "channel": r.get("source_channel") or ch})
        return _ok({"items": out, "channel": ch, "count": len(out)})

    @bp.route("/api/boss/inbox/pending", methods=["GET"])
    def inbox_pending():
        rows = repo.inbox_pending()
        unknown = repo.unknown_candidates()
        return _ok({"items": rows, "pending": rows, "unknown": unknown,
                    "count": len(rows), "unknown_count": len(unknown),
                    "note": "标记已处理只写本地台账，不代替用户点击 BOSS 按钮"})

    @bp.route("/api/boss/inbox/mark", methods=["POST"])
    def inbox_mark():
        d = _body()
        ids = d.get("ids") or []
        n = repo.mark_inbox(ids)
        _local_log("inbox_mark", "红点清零台账：%d 人（未点击 BOSS）" % n)
        return _ok({"marked": n, "ids": ids,
                    "note": "仅写本地 processed_at，红点由 BOSS 因已读自然消失"})

    @bp.route("/api/boss/inbox/confirm-channel", methods=["POST"])
    def inbox_confirm_channel():
        d = _body()
        ok_, err = repo.confirm_channel(d.get("id"), d.get("channel"))
        if not ok_:
            return _fail(err)
        _local_log("channel_confirm", "人工确认候选人#%s 渠道=%s" %
                   (d.get("id"), d.get("channel")))
        return _ok({"id": d.get("id"), "channel": d.get("channel")})

    @bp.route("/api/boss/candidates/by-channel", methods=["GET"])
    def candidates_by_channel():
        ch = request.args.get("channel")
        rows = repo.candidates_by_channel(ch)
        return _ok({"items": rows, "list": rows, "count": len(rows)})

    # ============================================================ P4 恢复
    @bp.route("/api/boss/revive/scan", methods=["GET"])
    def revive_scan():
        stopped, reason = repo.is_stopped()
        if stopped:
            return _fail("全局急停中：%s" % reason, 423)
        cfg = _guard_cfg()
        r = repo.revive_scan(cfg, datetime.now())
        r["test_mode"] = repo.get_guard()["test_mode"]
        r["revive_enabled"] = _int(cfg.get("revive_enabled"))
        return _ok(r)

    @bp.route("/api/boss/revive/preview", methods=["GET"])
    def revive_preview():
        """只读预览：强制重新评分 + 话术草稿，绝不落任何状态变更。"""
        layer = str(request.args.get("layer") or "R3").upper()
        scan = repo.revive_scan(_guard_cfg(), datetime.now())
        ids = [x["id"] for x in scan["layers"].get(layer, [])]
        cfg = get_cfg() or {}
        gcfg = _guard_cfg()
        counters = {"revive_today": _revive_today_count()}
        out = []
        for cid in ids[:100]:
            row = db.one("SELECT * FROM boss_candidates WHERE id=?", (cid,))
            if not row:
                continue
            after = _rescore(row, cfg)
            allowed, why = G.revive_allowed(row, layer, gcfg, counters,
                                            datetime.now(),
                                            repo.is_stopped()[0])
            out.append({
                "id": cid, "name": row.get("name"), "layer": layer,
                "score_before": row.get("match_score"), "score_after": after,
                # 兼容前端表格的字段别名
                "old_score": row.get("match_score"), "new_score": after,
                "guard_check": ("允许：" if allowed else "拦截：") +
                               (why or "冷却/上限校验通过"),
                "check_result": "allowed" if allowed else "blocked",
                "band": G.score_band(after),
                "draft": G.reply_template("revive", {
                    "name": row.get("name") or "",
                    "history_summary": row.get("last_message") or "",
                    "new_opportunity": row.get("job_title") or "新批次"}),
                "allowed": allowed, "reason": why,
                "job_no": row.get("job_no"), "batch": row.get("batch"),
            })
        _local_log("revive_preview", "只读预览 %s 层 %d 人（未落状态）" % (layer, len(out)))
        return _ok({"items": out, "layer": layer, "count": len(out),
                    "dry_run": True,
                    "test_mode": repo.get_guard()["test_mode"],
                    "note": "预览不落任何状态变更；每次恢复都重新评分"})

    @bp.route("/api/boss/revive/execute", methods=["POST"])
    def revive_execute():
        d = _body()
        layer = str(d.get("layer") or "R3").upper()
        sc = _short_circuit("revive_execute", "layer=%s ids=%s" %
                            (layer, d.get("ids")))
        if sc is not None:
            return sc
        stopped, reason = repo.is_stopped()
        if stopped:
            return _fail("全局急停中：%s" % reason, 423)
        cfg = get_cfg() or {}
        gcfg = _guard_cfg()
        ids = [_int(i) for i in (d.get("ids") or []) if _int(i)]
        if not ids:
            return _fail("请选择要恢复的候选人")
        counters = {"revive_today": _revive_today_count()}
        done, blocked = [], []
        for cid in ids[:100]:
            row = db.one("SELECT * FROM boss_candidates WHERE id=?", (cid,))
            if not row:
                continue
            allowed, why = G.revive_allowed(row, layer, gcfg, counters,
                                            datetime.now(), False)
            if not allowed:
                blocked.append({"id": cid, "reason": why})
                continue
            after = _rescore(row, cfg)
            band = G.score_band(after)
            if band == "不合格":
                blocked.append({"id": cid, "reason": "重新评分未达标，不捞回"})
                continue
            cooldown_days = _int(gcfg.get("r3_cooldown_days"), 30)
            if layer == "R4":
                cooldown_days = _int(gcfg.get("r4_cooldown_days"), 90)
            cd = (datetime.now() + timedelta(days=cooldown_days)).strftime(
                "%Y-%m-%d %H:%M:%S")
            db.exe("UPDATE boss_candidates SET match_score=?, decision='review', "
                   "status='scored', source_channel='revived', revive_count=?, "
                   "last_revive_at=?, revive_reason=?, cooldown_until=?, "
                   "updated_at=? WHERE id=?",
                   (after, _int(row.get("revive_count")) + 1, database.now(),
                    layer, cd, database.now(), cid))
            repo.log_revive({
                "candidate_id": cid, "task_id": row.get("task_id"),
                "layer": layer, "from_status": row.get("status"),
                "to_status": "scored", "job_no": row.get("job_no"),
                "batch": row.get("batch"), "reason": "重新评分 %s→%s" %
                (row.get("match_score"), after),
                "score_before": row.get("match_score"), "score_after": after,
                "dry_run": False, "result": "revived"})
            done.append({"id": cid, "score_after": after, "band": band})
            counters["revive_today"] += 1
        _local_log("revive_execute", "恢复 %s：成功%d / 拦截%d" %
                   (layer, len(done), len(blocked)))
        return _ok({"executed": done, "blocked": blocked, "layer": layer,
                    "count": len(done), "dry_run": False})

    @bp.route("/api/boss/revive/exclude", methods=["POST"])
    def revive_exclude():
        d = _body()
        ok_, err = repo.exclude(d.get("id"), d.get("reason"))
        if not ok_:
            return _fail(err)
        _local_log("revive_exclude", "候选人#%s 加入不恢复名单" % d.get("id"))
        return _ok({"id": d.get("id"), "excluded": True})

    def _revive_today_count():
        today = database.now()[:10]
        row = db.one("SELECT COUNT(*) AS n FROM boss_revive_log "
                     "WHERE dry_run=0 AND created_at LIKE ?", (today + "%",))
        return _int(row["n"]) if row else 0

    # ============================================================ SSE 日志
    @bp.route("/api/boss/events/stream", methods=["GET"])
    def events_stream():
        """FR-44 简化版 SSE：推送 boss_guard_log 新增记录，最长 60 秒。"""
        def gen():
            last = 0
            row = db.one("SELECT COALESCE(MAX(id),0) AS m FROM boss_guard_log")
            if row:
                last = _int(row["m"])
            deadline = time.time() + 60
            while time.time() < deadline:
                rows = db.q("SELECT * FROM boss_guard_log WHERE id>? "
                            "ORDER BY id ASC LIMIT 50", (last,))
                for r in rows:
                    last = r["id"]
                    yield "data: " + _json_dump({
                        "id": r["id"], "action": r.get("intended_action"),
                        "blocked_by": r.get("blocked_by"),
                        "detail": r.get("detail"), "at": r.get("created_at")}) + "\n\n"
                yield ": keepalive\n\n"
                time.sleep(2)
        return Response(stream_with_context(gen()),
                        mimetype="text/event-stream",
                        headers={"Cache-Control": "no-cache",
                                 "X-Accel-Buffering": "no"})

    return bp
