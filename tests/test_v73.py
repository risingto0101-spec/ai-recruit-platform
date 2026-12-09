# -*- coding: utf-8 -*-
"""V7.3「AI 招聘助手」核心纯函数测试。

用标准库 unittest，零第三方依赖，Windows 7 / Python 3.8 亦可运行：
    python -m unittest discover -s tests -v

本文件只测确定性纯函数：无文件 IO、无网络、无数据库、无全局状态。
"""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import ai_assistant_core as core  # noqa: E402


class TestContacts(unittest.TestCase):
    def test_phone_detected(self):
        got = core.extract_contacts("我电话13812345678，方便联系")
        self.assertIn({"kind": "phone", "value": "13812345678"}, got)

    def test_phone_not_in_long_id(self):
        # 12 位以上数字串不能误判为手机号
        self.assertEqual(core.extract_contacts("订单号 1381234567890 请勿打扰"), [])

    def test_wechat_detected(self):
        got = core.extract_contacts("加我微信：hr_zhang_2026 聊")
        self.assertIn({"kind": "wechat", "value": "hr_zhang_2026"}, got)

    def test_email_detected(self):
        got = core.extract_contacts("简历发 hr@company.com 即可")
        self.assertIn({"kind": "email", "value": "hr@company.com"}, got)

    def test_empty_text(self):
        self.assertEqual(core.extract_contacts(""), [])
        self.assertEqual(core.extract_contacts(None), [])

    def test_no_duplicate(self):
        got = core.extract_contacts("13812345678 和 13812345678")
        self.assertEqual(got, [{"kind": "phone", "value": "13812345678"}])

    def test_redact(self):
        out = core.redact_contacts("打我电话13812345678，微信 hr_zhang_2026")
        self.assertNotIn("13812345678", out)
        self.assertNotIn("hr_zhang_2026", out)


class TestChunks(unittest.TestCase):
    def test_deterministic(self):
        text = "薪资：3000-5000 元/月。" * 60
        self.assertEqual(core.split_chunks(text), core.split_chunks(text))

    def test_chunk_size_bounded(self):
        text = "项目社工岗位要求与薪资说明。" * 200
        chunks = core.split_chunks(text, max_chars=120, overlap=20)
        self.assertTrue(chunks)
        for c in chunks:
            self.assertLessEqual(len(c), 130)  # 允许按句边界略微超出

    def test_empty_text(self):
        self.assertEqual(core.split_chunks(""), [])
        self.assertEqual(core.split_chunks("   \n "), [])

    def test_chunk_count_reported(self):
        # 视频示例：一份知识库 txt 切分 4 块
        text = ("第一条：岗位薪资 3000 至 5000 元。\n" * 12 +
                "第二条：月休四天，缴纳五险。\n" * 12 +
                "第三条：上班时间 9:00-18:00。\n" * 12 +
                "第四条：工作地点贵阳市南明区。\n" * 12)
        chunks = core.split_chunks(text, max_chars=180, overlap=20)
        self.assertGreaterEqual(len(chunks), 2)


class TestRetrieval(unittest.TestCase):
    def test_relevant_chunk_ranks_first(self):
        chunks = [
            "本岗位月休四天，缴纳五险，上班时间 9:00-18:00。",
            "薪资范围 3000-5000 元，试用期三个月。",
            "工作地点位于贵阳市南明区，交通便利。",
        ]
        hits = core.retrieve("你们薪资多少？", chunks, top_k=2)
        self.assertTrue(hits)
        self.assertIn("薪资", hits[0]["text"])

    def test_no_match_returns_empty(self):
        chunks = ["薪资 3000-5000 元。"]
        self.assertEqual(core.retrieve("今天天气怎么样", chunks, min_score=2), [])

    def test_top_k_respected(self):
        chunks = ["薪资 3000 元，薪资 4000 元，薪资 5000 元。"] * 8
        self.assertLessEqual(len(core.retrieve("薪资", chunks, top_k=3)), 3)


class TestScoring(unittest.TestCase):
    def setUp(self):
        self.req = {
            "education": "本科及以上", "exp_min": "1", "exp_max": "5",
            "age_min": "20", "age_max": "35", "salary_min": "3", "salary_max": "10",
            "skills": "档案管理,公文写作,数据录入", "activity": "不限",
            "gender": "男", "notes": "",
        }
        self.good = {
            "name": "张三", "education": "本科", "years_exp": 3, "age": 28,
            "salary_expect": "5K", "skills": "档案管理,公文写作,数据录入",
            "activity": "刚刚活跃", "raw_text": "本科 3年 档案管理 公文写作",
        }

    def test_good_candidate_high_score(self):
        r = core.score_candidate(self.good, self.req)
        self.assertGreaterEqual(r["score"], 60)
        self.assertEqual(r["decision"], "greet")
        self.assertTrue(r["matched"])

    def test_low_education_lower_score(self):
        bad = dict(self.good, education="初中", skills="", raw_text="初中")
        r = core.score_candidate(bad, self.req)
        self.assertLess(r["score"], core.score_candidate(self.good, self.req)["score"])
        self.assertTrue(any("学历" in x for x in r["risks"]))

    def test_gender_never_affects_score(self):
        a = core.score_candidate(dict(self.good, gender="男"), self.req)
        b = core.score_candidate(dict(self.good, gender="女"), self.req)
        self.assertEqual(a["score"], b["score"])

    def test_threshold_decision(self):
        r = core.score_candidate(self.good, dict(self.req, education="博士", exp_min="10"))
        self.assertIn(r["decision"], ("review", "skip"))

    def test_score_bounded(self):
        for edu in ["初中", "大专", "本科", "硕士", "博士", "未知"]:
            r = core.score_candidate(dict(self.good, education=edu), self.req)
            self.assertGreaterEqual(r["score"], 0)
            self.assertLessEqual(r["score"], 100)

    def test_education_rank_monotonic(self):
        self.assertLess(core.education_rank("大专"), core.education_rank("本科"))
        self.assertLess(core.education_rank("本科"), core.education_rank("硕士"))
        self.assertEqual(core.education_rank("未知"), 0)

    def test_should_greet(self):
        self.assertTrue(core.should_greet(78, 60, True))
        self.assertFalse(core.should_greet(59, 60, True))
        self.assertFalse(core.should_greet(90, 60, False))


class TestFollowup(unittest.TestCase):
    def test_no_last_message_no_followup(self):
        self.assertFalse(core.should_followup(None, 2))

    def test_recent_message_no_followup(self):
        now = datetime(2026, 11, 7, 19, 30, 0)
        last = (now - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
        self.assertFalse(core.should_followup(last, 2, now=now))

    def test_old_message_needs_followup(self):
        now = datetime(2026, 11, 7, 19, 30, 0)
        last = (now - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
        self.assertTrue(core.should_followup(last, 2, now=now))

    def test_invalid_timestamp_safe(self):
        self.assertFalse(core.should_followup("不是时间", 2))


class TestGuardrails(unittest.TestCase):
    def test_blocks_promise(self):
        r = core.guardrails("我们保证入职，包过，薪资可谈", incoming="这个岗位怎么样")
        self.assertFalse(r["ok"])
        self.assertTrue(any("承诺" in v for v in r["violations"]))

    def test_blocks_phone_in_reply(self):
        r = core.guardrails("您打我电话13812345678吧", incoming="怎么联系")
        self.assertFalse(r["ok"])
        self.assertNotIn("13812345678", r["cleaned"])

    def test_blocks_process_when_not_asked(self):
        r = core.guardrails("明天来面试，之后体检、办理入职", incoming="你好")
        self.assertFalse(r["ok"])

    def test_allows_process_when_asked(self):
        r = core.guardrails("面试安排在下周二上午，HR 会跟您确认", incoming="面试怎么安排？")
        self.assertTrue(r["ok"])

    def test_repeated_opening_detected(self):
        r = core.guardrails("您好，感谢关注，我们岗位还在招",
                            recent_replies=["您好，感谢关注，请问方便聊聊吗",
                                            "您好，感谢关注，可以发份简历吗"])
        self.assertFalse(r["ok"])
        self.assertTrue(any("开场" in v for v in r["violations"]))

    def test_clean_reply_passes(self):
        r = core.guardrails("这块我帮您确认一下，稍后回复您。", incoming="薪资多少")
        self.assertTrue(r["ok"])
        self.assertEqual(r["violations"], [])

    def test_overlong_flagged(self):
        r = core.guardrails("好的" * 200, incoming="你好")
        self.assertFalse(r["ok"])


class TestLocalReply(unittest.TestCase):
    def test_short_question_short_answer(self):
        for q in ["好的", "谢谢", "收到", "嗯嗯"]:
            out = core.local_reply(q, {}, [], {})
            self.assertLessEqual(len(out), 30, q)

    def test_short_answer_varies(self):
        outs = set()
        for i in range(6):
            outs.add(core.local_reply("好的", {}, [], {}, history=["第%d条" % i]))
        self.assertGreater(len(outs), 1)

    def test_salary_question_without_knowledge(self):
        out = core.local_reply("薪资多少？", {}, [], {})
        self.assertIn("确认", out)

    def test_salary_question_with_knowledge(self):
        kb = [{"text": "薪资范围 3000-5000 元，试用期三个月。", "score": 5}]
        out = core.local_reply("薪资多少？", {}, kb, {})
        self.assertIn("3000", out)

    def test_miss_instruction_used(self):
        cfg = {"instructions": {"miss": "可以发一份简历，让我们领导看一下。"}}
        out = core.local_reply("你们公司还招别的人吗", cfg, [], {})
        self.assertIn("简历", out)


class TestPromptAndConfig(unittest.TestCase):
    def test_default_config_shape(self):
        c = core.default_config("项目社工")
        self.assertEqual(c["job_key"], "项目社工")
        for k in ("requirements", "scoring", "auto_reply", "instructions",
                  "exchange", "interview", "model"):
            self.assertIn(k, c)
        self.assertFalse(c["auto_reply"]["auto_send"])
        self.assertFalse(c["auto_reply"]["enabled"])

    def test_recommended_rules_complete(self):
        rules = core.recommended_rules()
        for tag in ["不提岗位名", "不复述待遇", "短问短答", "岗位隔离",
                    "不重复句式", "只答不编", "只在被问时说", "不发票码",
                    "不谈流程", "不承诺", "语气"]:
            self.assertIn(tag, rules)

    def test_system_prompt_contains_all_parts(self):
        cfg = core.default_config("项目社工")
        cfg["instructions"]["extra"] = "补充指令ABC"
        p = core.build_system_prompt(cfg, "知识库内容XYZ", {"skills": "档案管理"}, "项目社工")
        self.assertIn("补充指令ABC", p)
        self.assertIn("知识库内容XYZ", p)
        self.assertIn("项目社工", p)

    def test_prompt_does_not_leak_other_job(self):
        cfg = core.default_config("项目社工")
        p = core.build_system_prompt(cfg, "", {}, "项目社工")
        self.assertIn("岗位隔离", p)

    def test_extract_text_txt(self):
        self.assertIn("薪资", core.extract_text("岗位说明.txt", "薪资：3000元".encode("gb18030")))
        self.assertIn("薪资", core.extract_text("岗位说明.txt", "薪资：3000元".encode("utf-8")))

    def test_to_int_robust(self):
        self.assertEqual(core.to_int("3K"), 3)
        self.assertEqual(core.to_int("3-10"), 3)
        self.assertIsNone(core.to_int(""))
        self.assertIsNone(core.to_int(None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
