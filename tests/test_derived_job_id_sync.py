# -*- coding: utf-8 -*-
"""V7.3.2 patch3 - 派生职位 ID 在平台侧「岗位同步」链路的幂等性测试。

插件在 BOSS 官方职位 ID 未确认时，用「标题|城市|薪资」派生 derived-xxxxxxxx 作为
本地幂等键。本测试用**临时 SQLite 库**（绝不碰用户的 data.db）验证：
  1) 缺少 boss_job_id 时 map_job 直接 skip（这就是必须派生 ID 的原因）；
  2) 带派生 ID 的职位第一次 create、第二次 update，不新建重复岗位；
  3) upsert_posting 两次只留一行，boss_job_id 为派生值；
  4) JD 留空时 normalize_jd 不报错、字段完整度如实为 0。

用法：D:/Python38/python.exe -m unittest discover -s tests -p "test_derived_job_id_sync.py" -v
"""
import os
import shutil
import sys
import tempfile
import unittest

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import database  # noqa: E402
import boss_guard_core as G  # noqa: E402
import boss_v732_repo  # noqa: E402


def sample_posting(bid="derived-2728bdf1"):
    return {
        "boss_job_id": bid,
        "boss_job_id_source": "derived",
        "title": "人力行政副经理",
        "salary_text": "16-22K·13薪",
        "city": "惠州",
        "exp_text": "10年以上",
        "edu_text": "本科",
        "status": "开放",
        "jd_raw": "",
        "detail_url": "",
        "field_source": {"title": "text-rules"},
        "source_frame": "iframe:/web/frame/job_v2/list?jobversion=11734",
    }


class DerivedJobIdSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v732_patch3_")
        self.db = database.DB(os.path.join(self.tmp, "test.db"))
        self.repo = boss_v732_repo.V732Repo(self.db)

    def tearDown(self):
        try:
            self.db.conn.close()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_1_missing_id_is_skipped(self):
        p = sample_posting("")
        m = G.map_job(p, self.repo.list_jobs_for_map())
        self.assertEqual(m["action"], "skip")
        self.assertIn("BOSS 职位 ID", m["reason"])

    def test_2_second_sync_updates_instead_of_creating(self):
        p = sample_posting()
        first = G.map_job(p, self.repo.list_jobs_for_map())
        self.assertEqual(first["action"], "create")

        jid = self.db.add_job({
            "title": p["title"], "salary_budget": p["salary_text"],
            "city": p["city"], "status": "招聘中"
        })
        self.repo.link_job(jid, p["boss_job_id"])

        second = G.map_job(p, self.repo.list_jobs_for_map())
        self.assertEqual(second["action"], "update")
        self.assertEqual(second["job_id"], jid)
        self.assertEqual(
            self.db.one("SELECT COUNT(*) AS n FROM jobs")["n"], 1,
            "重复同步不得新建第二个岗位")

    def test_3_upsert_posting_is_idempotent(self):
        p = sample_posting()
        jid = self.db.add_job({"title": p["title"], "status": "招聘中"})
        fields = G.normalize_jd("", {})
        self.repo.upsert_posting(dict(p, account_tag="default"),
                                 {"action": "create", "job_id": jid}, fields)
        n1 = self.db.one("SELECT COUNT(*) AS n FROM boss_job_postings")["n"]
        row1 = self.db.one("SELECT id, boss_job_id FROM boss_job_postings")
        self.assertEqual(n1, 1)
        self.assertEqual(row1["boss_job_id"], "derived-2728bdf1")

        self.repo.upsert_posting(dict(p, account_tag="default"),
                                 {"action": "update", "job_id": jid}, fields)
        n2 = self.db.one("SELECT COUNT(*) AS n FROM boss_job_postings")["n"]
        self.assertEqual(n2, 1)
        self.assertEqual(self.db.one("SELECT id FROM boss_job_postings")["id"], row1["id"])

    def test_4_empty_jd_has_zero_completeness(self):
        fields = G.normalize_jd("", {})
        self.assertEqual(fields["field_completeness"], 0)
        self.assertEqual(fields["jd_raw"], "")
        self.assertIn("field_completeness", fields)

    def test_5_derived_id_shape_is_accepted_by_map_job(self):
        for bid in ("derived-00000000", "derived-ffffffff", "derived-6adade70"):
            m = G.map_job(sample_posting(bid), self.repo.list_jobs_for_map())
            self.assertNotEqual(m["action"], "skip")


if __name__ == "__main__":
    unittest.main(verbosity=2)
