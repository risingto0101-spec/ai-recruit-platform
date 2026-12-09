# -*- coding: utf-8 -*-
"""V7.3.2 核心纯函数测试（unittest，零依赖，Python 3.8 / Win7 可跑）。

运行：
    D:/Python38/python.exe -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import boss_guard_core as G  # noqa: E402


NOW = datetime(2026, 11, 8, 10, 30, 0)


def iso(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


class FixedRng(object):
    """可复现的随机源，用于 human_delay 测试。"""

    def __init__(self, gauss_value=0.0):
        self.gauss_value = gauss_value

    def gauss(self, mu, sigma):
        return mu + self.gauss_value


class TestGuardDefaults(unittest.TestCase):
    def test_defaults_test_mode_on_and_resume_read_off(self):
        d = G.guard_defaults()
        self.assertEqual(d["test_mode"], 1)
        self.assertEqual(d["allow_resume_read"], 0)
        self.assertEqual(d["revive_enabled"], 0)

    def test_defaults_anti_ban_params(self):
        d = G.guard_defaults()
        self.assertEqual(d["min_interval_sec"], 45)
        self.assertEqual(d["max_interval_sec"], 180)
        self.assertEqual(d["resume_cap"], 3)
        self.assertEqual(d["resume_day_cap"], 10)
        self.assertEqual(d["daily_cap"], 20)
        self.assertEqual(d["per_run_cap"], 3)
        self.assertEqual(d["session_min_gap_sec"], 120)
        self.assertEqual(d["daily_action_cap"], 60)
        self.assertEqual(d["risk_cooldown_min"], 60)
        self.assertEqual(d["work_start"], "09:00")
        self.assertEqual(d["work_end"], "18:00")

    def test_defaults_gray_ratio_ladder(self):
        self.assertEqual(G.guard_defaults()["gray_ratio"], [0.1, 0.3, 1.0])


class TestClassifyChannel(unittest.TestCase):
    def test_recommend_page_is_recommend(self):
        self.assertEqual(G.classify_channel({"source_page": "recommend"}), "recommend")

    def test_new_greeting_with_unread_and_resume_is_delivered(self):
        p = {"source_page": "inbox", "tab": "新招呼", "unread": 1,
             "has_resume_card": True, "applied_job": "Java 工程师"}
        self.assertEqual(G.classify_channel(p), "delivered")

    def test_new_greeting_boolean_flag_also_works(self):
        p = {"source_page": "chat", "has_new_greeting_tag": True,
             "unread": 2, "has_resume_card": True}
        self.assertEqual(G.classify_channel(p), "delivered")

    def test_old_chat_without_unread_is_unknown(self):
        # 需求文档测试用例 4：老会话无红点，绝不误判为 delivered
        p = {"source_page": "chat", "last_sender": "me", "unread": 0}
        self.assertEqual(G.classify_channel(p), "unknown")

    def test_new_greeting_without_unread_is_unknown(self):
        p = {"source_page": "inbox", "tab": "新招呼", "unread": 0,
             "has_resume_card": True}
        self.assertEqual(G.classify_channel(p), "unknown")

    def test_new_greeting_without_resume_card_is_unknown(self):
        p = {"source_page": "inbox", "tab": "新招呼", "unread": 1}
        self.assertEqual(G.classify_channel(p), "unknown")

    def test_explicit_channel_wins(self):
        self.assertEqual(
            G.classify_channel({"source_page": "chat", "explicit_channel": "delivered"}),
            "delivered")

    def test_explicit_search_not_implemented_is_unknown(self):
        self.assertEqual(
            G.classify_channel({"explicit_channel": "search"}), "unknown")

    def test_revive_origin_is_revived(self):
        self.assertEqual(
            G.classify_channel({"source_page": "chat", "revive_of": 12}), "revived")

    def test_unknown_page_is_unknown(self):
        self.assertEqual(G.classify_channel({"source_page": "other"}), "unknown")
        self.assertEqual(G.classify_channel({}), "unknown")

    def test_channel_reason_mentions_missing_signals(self):
        r = G.channel_reason({"source_page": "chat", "unread": 0})
        self.assertTrue(r)
        self.assertIn("unknown", r.lower() + "待确认")


class TestWriteGuard(unittest.TestCase):
    def test_scroll_and_tab_switch_are_readonly(self):
        self.assertFalse(G.is_write_action({"type": "scroll"}))
        self.assertFalse(G.is_write_action({"type": "tab_switch"}))
        self.assertFalse(G.is_write_action({"type": "expand"}))

    def test_plain_readonly_click_is_allowed(self):
        self.assertFalse(G.is_write_action({"type": "click", "text": "查看详情"}))

    def test_send_button_is_blocked(self):
        for word in ("发送", "打招呼", "继续沟通", "立即沟通", "交换微信", "邀约面试"):
            self.assertTrue(
                G.is_write_action({"type": "click", "text": word}), word)

    def test_input_typing_is_blocked(self):
        self.assertTrue(G.is_write_action({"type": "input", "tag": "textarea"}))
        self.assertTrue(G.is_write_action({"type": "keydown", "tag": "input",
                                           "key": "a"}))
        self.assertTrue(G.is_write_action({"type": "value_set"}))

    def test_navigation_key_on_body_is_allowed(self):
        self.assertFalse(G.is_write_action({"type": "keydown", "tag": "body",
                                            "key": "PageDown"}))

    def test_submit_is_blocked(self):
        self.assertTrue(G.is_write_action({"type": "submit"}))
        self.assertTrue(G.is_write_action({"type": "paste", "tag": "input"}))


class TestNetworkGuard(unittest.TestCase):
    def test_zhipin_post_is_blocked(self):
        self.assertTrue(G.is_network_write("POST", "https://www.zhipin.com/web/chat/send"))
        self.assertTrue(G.is_network_write("DELETE", "https://api.zhipin.com/x"))

    def test_zhipin_get_is_allowed(self):
        self.assertFalse(G.is_network_write("GET", "https://www.zhipin.com/web/chat/index"))

    def test_local_platform_post_is_allowed_for_guard_log(self):
        self.assertFalse(G.is_network_write("POST", "http://127.0.0.1:8000/api/boss/guard/event"))
        self.assertFalse(G.is_network_write("POST", "http://localhost:8080/api/boss/ingest"))

    def test_third_party_write_is_blocked(self):
        self.assertTrue(G.is_network_write("POST", "https://evil.example.com/collect"))


class TestRiskDetection(unittest.TestCase):
    def test_risk_keywords(self):
        for t in ("请完成安全验证", "请输入验证码", "账号异常", "操作过于频繁",
                  "访问受限", "今日查看已达上限"):
            self.assertTrue(G.detect_risk(t), t)

    def test_normal_text_is_safe(self):
        self.assertIsNone(G.detect_risk("您好，方便聊聊吗？"))

    def test_risk_signal_carries_reason(self):
        r = G.detect_risk("操作过于频繁，请稍后再试")
        self.assertIn("频繁", r)


class TestHumanPace(unittest.TestCase):
    def test_delay_within_bounds(self):
        cfg = G.guard_defaults()
        for g in (-3.0, -1.0, 0.0, 1.0, 3.0):
            d = G.human_delay(cfg, FixedRng(g))
            self.assertGreaterEqual(d, cfg["min_interval_sec"])
            self.assertLessEqual(d, cfg["max_interval_sec"])

    def test_delay_is_not_uniform(self):
        cfg = G.guard_defaults()
        a = G.human_delay(cfg, FixedRng(-1.5))
        b = G.human_delay(cfg, FixedRng(1.5))
        self.assertNotEqual(a, b)

    def test_work_window(self):
        cfg = G.guard_defaults()
        self.assertTrue(G.within_work_window(cfg, datetime(2026, 11, 8, 10, 0)))
        self.assertFalse(G.within_work_window(cfg, datetime(2026, 11, 8, 7, 0)))
        self.assertFalse(G.within_work_window(cfg, datetime(2026, 11, 8, 20, 0)))

    def test_cross_midnight_window(self):
        cfg = dict(G.guard_defaults(), work_start="22:00", work_end="06:00")
        self.assertTrue(G.within_work_window(cfg, datetime(2026, 11, 8, 23, 0)))
        self.assertTrue(G.within_work_window(cfg, datetime(2026, 11, 8, 3, 0)))
        self.assertFalse(G.within_work_window(cfg, datetime(2026, 11, 8, 12, 0)))


class TestQuota(unittest.TestCase):
    def setUp(self):
        self.cfg = G.guard_defaults()

    def test_normal_action_allowed(self):
        allowed, reason = G.quota_check(self.cfg, {})
        self.assertTrue(allowed)
        self.assertEqual(reason, "")

    def test_resume_run_cap(self):
        allowed, reason = G.quota_check(self.cfg, {"used_run_resume": 3})
        self.assertFalse(allowed)
        self.assertIn("简历", reason)

    def test_resume_day_cap(self):
        allowed, reason = G.quota_check(self.cfg, {"used_day_resume": 10})
        self.assertFalse(allowed)

    def test_daily_action_cap(self):
        allowed, reason = G.quota_check(self.cfg, {"used_day_actions": 60})
        self.assertFalse(allowed)

    def test_daily_greet_cap(self):
        allowed, reason = G.quota_check(self.cfg, {"greeted_today": 20})
        self.assertFalse(allowed)

    def test_session_gap(self):
        allowed, reason = G.quota_check(self.cfg, {"seconds_since_last": 10})
        self.assertFalse(allowed)
        self.assertIn("间隔", reason)

    def test_burst_rest(self):
        allowed, reason = G.quota_check(self.cfg, {"burst_count": 10})
        self.assertFalse(allowed)

    def test_delivered_reply_does_not_consume_greet_quota(self):
        # 文档 5.3：回复不占招呼额度
        self.assertFalse(G.consumes_greet_quota("delivered"))
        self.assertTrue(G.consumes_greet_quota("recommend"))


class TestNormalizeJd(unittest.TestCase):
    def test_merge_structured_and_raw(self):
        raw = "岗位名称：Java 工程师\n薪资：15-25K\n工作城市：深圳\n任职要求：本科以上，3年经验"
        st = {"title": "Java 工程师", "salary_budget": "15-25K"}
        r = G.normalize_jd(raw, st)
        self.assertEqual(r["title"], "Java 工程师")
        self.assertEqual(r["salary_budget"], "15-25K")
        self.assertTrue(r["city"])
        self.assertTrue(r["requirement"])

    def test_field_completeness_range(self):
        r = G.normalize_jd("岗位名称：测试", {})
        self.assertGreaterEqual(r["field_completeness"], 0)
        self.assertLessEqual(r["field_completeness"], 100)
        full = G.normalize_jd("", {
            "title": "a", "department": "b", "salary_budget": "c",
            "responsibility": "d", "requirement": "e", "education": "f",
            "experience": "g", "skills": "h", "city": "i",
            "headcount": 1, "notes": "j"})
        self.assertEqual(full["field_completeness"], 100)

    def test_raw_does_not_overwrite_structured(self):
        r = G.normalize_jd("岗位名称：错误的名字", {"title": "正确的名字"})
        self.assertEqual(r["title"], "正确的名字")

    def test_must_have_from_structured(self):
        r = G.normalize_jd("", {"must_have": ["本科", "3年经验"]})
        self.assertIn("本科", r["must_have"])

    def test_empty_raw_is_safe(self):
        r = G.normalize_jd("", None)
        self.assertEqual(r["field_completeness"], 0)

    def test_salary_min_max_extracted(self):
        r = G.normalize_jd("薪资：15-25K·13薪", {})
        self.assertTrue(r["salary_min"] or r["salary_max"])


class TestMapJob(unittest.TestCase):
    def setUp(self):
        self.posting = {"boss_job_id": "B1001", "title": "Java 工程师",
                        "salary_text": "15-25K", "city": "深圳"}
        self.existing = [
            {"id": 7, "boss_job_id": "B1001", "title": "Java 工程师",
             "salary_budget": "15-25K", "city": "深圳", "job_no": "JOB-2026-0007",
             "batch": "第3批", "status": "招聘中"}]

    def test_same_boss_id_is_update_not_insert(self):
        r = G.map_job(self.posting, self.existing)
        self.assertEqual(r["action"], "update")
        self.assertEqual(r["job_id"], 7)

    def test_unique_title_salary_city_match_is_link(self):
        r = G.map_job(self.posting, [dict(self.existing[0], boss_job_id=None)])
        self.assertEqual(r["action"], "link")
        self.assertEqual(r["job_id"], 7)

    def test_multiple_candidates_are_conflict(self):
        rows = [dict(self.existing[0], boss_job_id=None, id=7),
                dict(self.existing[0], boss_job_id=None, id=8)]
        r = G.map_job(self.posting, rows)
        self.assertEqual(r["action"], "conflict")
        self.assertEqual(len(r["candidates"]), 2)

    def test_no_match_is_create(self):
        r = G.map_job(self.posting, [])
        self.assertEqual(r["action"], "create")

    def test_update_never_overwrites_manual_fields(self):
        # 幂等更新字段集合里绝不包含 job_no / batch / status
        self.assertNotIn("job_no", G.JD_UPDATE_FIELDS)
        self.assertNotIn("batch", G.JD_UPDATE_FIELDS)
        self.assertNotIn("status", G.JD_UPDATE_FIELDS)

    def test_blank_boss_job_id_is_skipped(self):
        r = G.map_job(dict(self.posting, boss_job_id=""), [])
        self.assertEqual(r["action"], "skip")


class TestReplyTemplates(unittest.TestCase):
    def test_all_kinds_return_text(self):
        for k in G.REPLY_KINDS:
            t = G.reply_template(k, {"name": "张先生", "job_title": "Java 工程师"})
            self.assertTrue(t.strip(), k)

    def test_greet_is_icebreaker_and_delivered_is_response(self):
        greet = G.reply_template("greet", {"name": "张先生"})
        delivered = G.reply_template("delivered", {"name": "张先生"})
        self.assertNotEqual(greet, delivered)
        self.assertIn("收到", delivered)

    def test_revive_admits_history_and_offers_optout(self):
        t = G.reply_template("revive", {"name": "李先生", "history_summary": "上次沟通过",
                                        "new_opportunity": "新批次"})
        self.assertIn("之前", t + "此前")  # 首句须承认历史
        self.assertTrue("忽略" in t or "不需要" in t)

    def test_polite_reject_is_polite_and_not_cold(self):
        t = G.reply_template("polite_reject", {"name": "王女士"})
        self.assertTrue(t.strip())
        self.assertNotIn("不合适", t)

    def test_reply_redlines_no_promises_no_contacts(self):
        for k in G.REPLY_KINDS:
            t = G.reply_template(k, {"name": "某人"})
            self.assertEqual(G.validate_reply(t, k), [], k)

    def test_validate_reply_catches_violations(self):
        bad = "保证入职，薪资可谈，加我微信 13800138000，明天来面试"
        v = G.validate_reply(bad, "delivered")
        self.assertTrue(v)

    def test_followup_varies_with_round(self):
        a = G.reply_template("followup", {"name": "某人", "round": 1})
        b = G.reply_template("followup", {"name": "某人", "round": 2})
        self.assertNotEqual(a, b)

    def test_redlines_constant_has_12_sop_rules(self):
        self.assertIn("不承诺", G.REDLINES)
        self.assertIn("岗位隔离", G.REDLINES)
        self.assertIn("恢复会话", G.REDLINES)


class TestReviveLayers(unittest.TestCase):
    def test_permanent_exclusion_is_r5(self):
        for c in ({"status": "blocked"}, {"status": "hired"},
                  {"last_message": "别再联系我了"}, {"blacklisted": True}):
            self.assertEqual(G.revive_layer(c, NOW), "R5", c)

    def test_contacted_silent_2h_is_r1(self):
        c = {"status": "contacted", "last_them_msg_at": iso(NOW - timedelta(hours=3))}
        self.assertEqual(G.revive_layer(c, NOW), "R1")

    def test_contacted_recent_is_not_r1(self):
        c = {"status": "contacted", "last_them_msg_at": iso(NOW - timedelta(minutes=30))}
        self.assertIsNone(G.revive_layer(c, NOW))

    def test_interrupted_7d_is_r2(self):
        c = {"status": "scored", "last_message": "你好",
             "last_them_msg_at": iso(NOW - timedelta(days=10))}
        self.assertEqual(G.revive_layer(c, NOW), "R2")

    def test_rejected_high_score_is_r3(self):
        c = {"status": "rejected", "match_score": 88}
        self.assertEqual(G.revive_layer(c, NOW), "R3")

    def test_rejected_low_score_not_r3(self):
        c = {"status": "rejected", "match_score": 40}
        self.assertIsNone(G.revive_layer(c, NOW))

    def test_archived_talent_is_r4(self):
        c = {"status": "imported", "archived": 1,
             "created_at": iso(NOW - timedelta(days=120))}
        self.assertEqual(G.revive_layer(c, NOW), "R4")

    def test_terminal_status_not_revived(self):
        self.assertIsNone(G.revive_layer({"status": "approved"}, NOW))


class TestReviveAllowed(unittest.TestCase):
    def setUp(self):
        # 附录 C 默认 revive_enabled=0（恢复默认关）；本组测的是「已显式开启后」的规则
        self.cfg = dict(G.guard_defaults(), revive_enabled=1)

    def test_normal_allowed(self):
        ok, why = G.revive_allowed({}, "R1", self.cfg, {})
        self.assertTrue(ok)
        self.assertEqual(why, "")

    def test_cooldown_blocks(self):
        c = {"cooldown_until": iso(NOW + timedelta(days=1))}
        ok, why = G.revive_allowed(c, "R1", self.cfg, {}, NOW)
        self.assertFalse(ok)
        self.assertIn("冷却", why)

    def test_per_person_cap(self):
        c = {"revive_count": 3}
        ok, why = G.revive_allowed(c, "R1", self.cfg, {}, NOW)
        self.assertFalse(ok)

    def test_daily_cap(self):
        ok, why = G.revive_allowed({}, "R3", self.cfg, {"revive_today": 10}, NOW)
        self.assertFalse(ok)

    def test_stopped_blocks(self):
        ok, why = G.revive_allowed({}, "R1", self.cfg, {}, NOW, stopped=True)
        self.assertFalse(ok)

    def test_r5_never_allowed(self):
        ok, why = G.revive_allowed({}, "R5", self.cfg, {}, NOW)
        self.assertFalse(ok)

    def test_disabled_blocks(self):
        ok, why = G.revive_allowed({}, "R1", dict(self.cfg, revive_enabled=0), {}, NOW)
        self.assertFalse(ok)


class TestScoreBandAndDryRun(unittest.TestCase):
    def test_score_band(self):
        self.assertEqual(G.score_band(90), "5★")
        self.assertEqual(G.score_band(75), "4★")
        self.assertEqual(G.score_band(62), "3★")
        self.assertEqual(G.score_band(40), "不合格")
        self.assertEqual(G.score_band(None), "未评分")

    def test_test_mode_short_circuits_write(self):
        d = G.apply_guard({"test_mode": 1}, "send_greeting")
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["intended_action"], "send_greeting")
        self.assertEqual(d["blocked_by"], "test_mode")
        self.assertTrue(d["log"])

    def test_normal_mode_does_not_short_circuit(self):
        self.assertIsNone(G.apply_guard({"test_mode": 0}, "send_greeting"))

    def test_stopped_mode_short_circuits_even_when_test_mode_off(self):
        d = G.apply_guard({"test_mode": 0}, "scan", stopped=True)
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["blocked_by"], "kill_switch")

    def test_risk_signal_blocks_even_when_test_mode_off(self):
        d = G.apply_guard({"test_mode": 0}, "scan", risk="操作过于频繁")
        self.assertTrue(d["dry_run"])
        self.assertEqual(d["blocked_by"], "risk_signal")


class TestBossFlowResumeUnlock(unittest.TestCase):
    """文档测试用例 5：delivered 不占 resume_cap，允许读在线简历（B2 解锁）。"""

    def setUp(self):
        import tempfile
        import database
        import boss_repository
        import boss_flow
        self.mods = (database, boss_repository, boss_flow)
        fd, self.path = tempfile.mkstemp(suffix=".db", prefix="v732_flow_")
        os.close(fd)
        os.remove(self.path)
        self.db = database.DB(self.path)
        self.repo = boss_repository.BossRepo(self.db)
        jid = self.db.add_job({"title": "测试岗位", "status": "招聘中"})
        self.tid = self.repo.create_task({"name": "测试任务", "job_id": jid,
                                          "mode": "lite"})
        self.task = self.repo.get_task(self.tid)

    def tearDown(self):
        try:
            self.db.conn.close()
        except Exception:
            pass
        try:
            os.remove(self.path)
        except OSError:
            pass

    def _cand(self, channel, boss_id):
        cid = self.repo.upsert_candidate(
            self.tid, self.task["job_id"],
            {"boss_id": boss_id, "name": "候选人", "source_page": "inbox"})
        self.repo.update_candidate(cid, {"source_channel": channel})
        return self.repo.get_candidate(cid)

    def test_delivered_reads_resume_without_consuming_quota(self):
        database, boss_repository, boss_flow = self.mods
        c = self._cand("delivered", "B-DEL")
        ok, msg, meta = boss_flow.claim_resume(self.repo, self.task, c)
        self.assertTrue(ok, msg)
        self.assertFalse(meta.get("quota_consumed"))
        self.assertEqual(
            self.repo.count_actions(task_id=self.tid, action="open_resume"), 0)
        self.assertEqual(self.repo.get_candidate(c["id"])["score_stage"], "resume")

    def test_unknown_channel_still_blocked(self):
        database, boss_repository, boss_flow = self.mods
        c = self._cand("unknown", "B-UNK")
        ok, msg, meta = boss_flow.claim_resume(self.repo, self.task, c)
        self.assertFalse(ok)
        self.assertIn("来源待确认", msg)

    def test_recommend_lite_mode_unchanged(self):
        database, boss_repository, boss_flow = self.mods
        c = self._cand("recommend", "B-REC")
        ok, msg, meta = boss_flow.claim_resume(self.repo, self.task, c)
        self.assertFalse(ok)
        self.assertIn("Lite", msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
