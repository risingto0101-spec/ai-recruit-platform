# -*- coding: utf-8 -*-
"""V6 BOSS 受控动作：模式、简历额度、动作台账。"""
import database

RESUME_RUN_CAP_MAX = 5
RESUME_DAY_CAP = 10


def norm_mode(task):
    mode = str((task or {}).get("mode") or "lite").lower()
    return "standard" if mode == "standard" else "lite"


def is_standard(task):
    return norm_mode(task) == "standard"


def resume_limits(task):
    try:
        per_run = int((task or {}).get("resume_cap") or 3)
    except Exception:
        per_run = 3
    per_run = max(1, min(RESUME_RUN_CAP_MAX, per_run))
    return per_run, RESUME_DAY_CAP


def claim_resume(repo, task, candidate):
    """在打开简历前占一个额度；返回 (ok, message, meta)。

    这是“软闸门”：真正的点击仍由用户在前台触发，插件只执行一次。
    """
    if not task:
        return False, "任务不存在", {}
    if not candidate:
        return False, "候选人不存在", {}

    # ---- V7.3 B2 解锁：按业务渠道分流，不再一律拒绝聊天会话 ----
    channel = str(candidate.get("source_channel") or "")
    if channel == "delivered":
        # FR-22：已投递的在线简历随会话直接可读，只读卡片、不点开、不占 resume_cap
        rid = repo.latest_run_id(task["id"])
        repo.add_action(task["id"], candidate["id"], rid, "read_online_resume", "ok",
                        "已投递：只读会话内在线简历卡片，不占 resume_cap")
        repo.update_candidate(candidate["id"], {
            "resume_opened_at": database.now(),
            "last_action_at": database.now(),
            "score_stage": "resume"})
        return True, "ok", {"channel": "delivered", "quota_consumed": False,
                            "run_id": rid}
    if channel == "unknown" or (not channel and
                                (candidate.get("source_page") or "") == "chat"):
        return False, "来源待确认：请先在「已投递」Tab 确认业务渠道", {}

    # L6：全局急停 + 单日总动作上限
    try:
        from boss_v732_repo import V732Repo
        v732 = V732Repo(repo.db)
        stopped, why = v732.is_stopped()
        if stopped:
            return False, "全局急停中：%s" % why, {}
        cap = int(v732.get_guard()["guard_config"].get("daily_action_cap") or 60)
        used = repo.count_actions(task_id=task["id"], day=database.now()[:10])
        if used >= cap:
            return False, "今日总动作上限已达（daily_action_cap=%d）" % cap, {}
    except Exception:
        pass

    if not is_standard(task):
        return False, "当前是 Lite 模式：不自动打开简历，请手动打开后点插件「采集当前简历」", {}

    run_id = repo.latest_run_id(task["id"])
    if not run_id:
        run_id = repo.create_run(task["id"])

    per_run, day_cap = resume_limits(task)
    used_run = repo.count_actions(
        task_id=task["id"], run_id=run_id, action="open_resume",
        results=("ok",))
    if used_run >= per_run:
        return False, "本次运行最多打开 %d 份简历，已用完" % per_run, {"run_id": run_id}

    today = database.now()[:10]
    used_day = repo.count_actions(
        task_id=task["id"], action="open_resume", day=today,
        results=("ok",))
    if used_day >= day_cap:
        return False, "今天最多打开 %d 份简历，已用完" % day_cap, {"run_id": run_id}

    repo.add_action(task["id"], candidate["id"], run_id, "open_resume", "claimed",
                    "candidate=%s" % (candidate.get("name") or ""))
    repo.update_candidate(candidate["id"], {
        "resume_opened_at": database.now(),
        "last_action_at": database.now(),
    })
    return True, "ok", {
        "run_id": run_id,
        "used_run": used_run + 1,
        "per_run": per_run,
        "used_day": used_day + 1,
        "day_cap": day_cap,
    }


def record(repo, task_id, candidate_id, run_id, action, result, detail=""):
    repo.add_action(task_id, candidate_id, run_id, action, result, detail)
    if candidate_id:
        repo.update_candidate(candidate_id, {"last_action_at": database.now()})
