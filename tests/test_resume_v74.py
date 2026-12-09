# -*- coding: utf-8 -*-
"""V7.4 简历归档：命名 / 识别 / 归档导入 / API 回归测试。

运行：
    py -3.8 -m unittest discover -s tests -p "test_resume_v74.py" -v
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, "..", "platform", "src"))
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import database  # noqa: E402
import resume_naming as naming  # noqa: E402
import resume_parse as parsing  # noqa: E402
from resume_flow import ResumeFlow, create_blueprint  # noqa: E402
from resume_store import ResumeStore  # noqa: E402

JOBS = [
    {"id": 1, "title": "Java开发工程师", "job_no": "JOB-2026-0001", "batch": "第1批"},
    {"id": 2, "title": "电气工程师", "job_no": "JOB-2026-0002", "batch": "第1批"},
]

CFG = {
    "ai_enabled": "0", "deepseek_api_key": "", "company_name": "示例科技",
    "resume_enabled": "1", "resume_confirm": "1", "resume_auto_import": "0",
    "resume_duplicate": "ask", "resume_collision": "rename",
    "resume_allowed_ext": ".txt,.pdf,.docx,.doc,.md,.rtf",
    "resume_min_kb": "0", "resume_ignore_keywords": "", "resume_move": "1",
    "resume_scan_depth": "1", "resume_import_status": "待联系",
}


class NamingTests(unittest.TestCase):
    def test_render_and_missing(self):
        from datetime import datetime
        v = naming.sample_values()
        expect = "张三_Java开发工程师_" + datetime.now().strftime("%Y%m%d")
        self.assertEqual(naming.render_pattern("{姓名}_{应聘岗位}_{日期}", v), expect)
        self.assertEqual(naming.render_pattern("{姓名}_{不存在}_{学历}", v), "张三_本科")

    def test_clean_stem(self):
        self.assertEqual(naming.clean_stem("【BOSS直聘】张三-Java开发-5年(1).pdf"), "张三-Java开发-5年")
        self.assertEqual(naming.clean_stem("个人简历_李四.docx"), "李四")

    def test_sanitize(self):
        self.assertEqual(naming.sanitize_component('a/b:c*?"<>|'), "a_b_c______")
        self.assertTrue(naming.sanitize_component("CON").startswith("_"))

    def test_unique_path(self):
        root = tempfile.mkdtemp(prefix="v74name_")
        try:
            p = os.path.join(root, "张三.pdf")
            open(p, "wb").close()
            self.assertTrue(naming.unique_path(p).endswith("张三_2.pdf"))
            self.assertIsNone(naming.unique_path(p, "skip"))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_next_sequence(self):
        root = tempfile.mkdtemp(prefix="v74seq_")
        try:
            pattern = "{姓名}_{序号}"
            for name in ("张三_001.pdf", "张三_007.pdf", "李四_003.pdf"):
                open(os.path.join(root, name), "wb").close()
            self.assertEqual(naming.next_sequence(root, pattern, "pdf"), 8)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_target_escape_rejected(self):
        with self.assertRaises(ValueError):
            naming.resolve_target(r"C:\base", r"..\..\Windows", {})


class ParseTests(unittest.TestCase):
    def test_filename_fields(self):
        p = parsing.parse_filename("【BOSS直聘】张三-Java开发-5年(1).pdf", JOBS)
        self.assertEqual(p["name"], "张三")
        self.assertEqual(p["intended_job"], "Java开发工程师")
        self.assertEqual(p["years_exp"], 5)
        self.assertEqual(p["_confidence"], "high")

    def test_phone_and_edu(self):
        p = parsing.parse_filename("李四_电气工程师_本科_13800138000.docx", JOBS)
        self.assertEqual(p["name"], "李四")
        self.assertEqual(p["phone"], "13800138000")
        self.assertEqual(p["education"], "本科")

    def test_no_name(self):
        p = parsing.parse_filename("Java开发工程师_5年.pdf", JOBS)
        self.assertFalse(p["name"])


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="v74flow_")
        self.db = database.DB(os.path.join(self.root, "data.db"))
        self.jid = self.db.add_job({
            "title": "Java开发工程师", "department": "研发", "job_no": "JOB-2026-9001",
            "batch": "测试批",
        })
        self.cfg = dict(CFG)
        self.flow = ResumeFlow(self.db, lambda: self.cfg, self.root,
                               os.path.join(SRC, "static"), "7.4.0")
        self.archive_dir = os.path.join(self.root, "归档")
        self.rule = self.flow.store.save_rule({
            "name": "测试规则", "folder": self.archive_dir,
            "pattern": "{姓名}_{应聘岗位}_{日期}", "source_label": "测试来源",
            "default_job_id": self.jid, "is_default": 1, "enabled": 1,
            "auto_import": 1,
        })

    def tearDown(self):
        try:
            self.db.conn.close()
        except Exception:
            pass
        shutil.rmtree(self.root, ignore_errors=True)

    def _file(self, name, text):
        p = os.path.join(self.root, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def test_archive_import_and_move(self):
        p = self._file("张三-Java开发-5年.txt",
                       "姓名：张三\n电话：13800138000\n应聘岗位：Java开发工程师\n学历：本科\n")
        item, state = self.flow._create_item(p, source="BOSS直聘", url="https://www.zhipin.com/x",
                                             title="BOSS", download_id="d1")
        self.assertEqual(state, "created")
        pub, meta = self.flow._do_archive(item, {"rule_id": self.rule["id"], "import": 1,
                                                 "duplicate": "new"})
        self.assertEqual(pub["status"], "imported")
        self.assertTrue(os.path.isfile(pub["stored_path"]))
        self.assertFalse(os.path.exists(p))
        self.assertEqual(meta["candidate_id"], 1)
        c = self.db.get_candidate(1)
        self.assertEqual(c["name"], "张三")
        self.assertEqual(c["source"], "测试来源")

    def test_duplicate_ask_then_update(self):
        p1 = self._file("张三-Java开发-5年.txt",
                        "姓名：张三\n电话：13800138000\n应聘岗位：Java开发工程师\n学历：本科\n")
        item1, _ = self.flow._create_item(p1, source="BOSS直聘", download_id="d1")
        self.flow._do_archive(item1, {"rule_id": self.rule["id"], "import": 1, "duplicate": "new"})

        p2 = self._file("张三-Java开发-更新.txt",
                        "姓名：张三\n电话：13800138000\n应聘岗位：Java开发工程师\n学历：硕士\n")
        item2, _ = self.flow._create_item(p2, source="BOSS直聘", download_id="d2")
        pub, meta = self.flow._do_archive(item2, {"rule_id": self.rule["id"], "import": 1,
                                                  "duplicate": "ask"})
        self.assertEqual(pub["status"], "archived")
        self.assertTrue(meta.get("needs_decision"))
        # 已归档状态再次导入：更新已有候选人，不新增
        item2 = self.flow.store.get_item(item2["id"])
        cid, meta2 = self.flow._do_import(item2, self.flow.store.parsed(item2),
                                          {"duplicate": "update", "candidate_id": 1})
        self.assertEqual(cid, 1)
        self.assertEqual(len(self.db.list_candidates({})), 1)

    def test_collision_adds_suffix(self):
        for i, fname in enumerate(("张三-Java开发.txt", "张三-Java开发2.txt")):
            p = self._file(fname, "姓名：张三\n电话：1380013800%d\n应聘岗位：Java开发工程师\n" % i)
            item, _ = self.flow._create_item(p, source="手动", download_id="c%d" % i)
            pub, _ = self.flow._do_archive(item, {"rule_id": self.rule["id"], "import": 0})
            self.assertTrue(os.path.isfile(pub["stored_path"]))
        names = sorted(os.listdir(self.archive_dir))
        self.assertEqual(len(names), 2)
        self.assertTrue(any("_2" in n for n in names), names)

    def test_subfolder_and_sequence(self):
        rule = self.flow.store.save_rule({
            "name": "按岗位", "folder": self.archive_dir,
            "subfolder_pattern": "{应聘岗位}\\{年}-{月}",
            "pattern": "{日期}_{序号}_{姓名}", "enabled": 1,
        })
        for i in range(2):
            p = self._file("李四_%d.txt" % i,
                           "姓名：李四\n电话：1390013900%d\n应聘岗位：电气工程师\n" % i)
            item, _ = self.flow._create_item(p, source="手动", download_id="s%d" % i, rule_id=rule["id"])
            pub, _ = self.flow._do_archive(item, {"rule_id": rule["id"], "import": 0})
            self.assertIn("电气工程师", pub["stored_path"])
        files = []
        for dp, _, fs in os.walk(self.archive_dir):
            files.extend(fs)
        self.assertEqual(len(files), 2)
        self.assertNotEqual(files[0], files[1])

    def test_scan(self):
        sub = os.path.join(self.root, "下载")
        os.makedirs(sub)
        self._file(os.path.join("下载", "王五_Java开发.txt"), "姓名：王五\n")
        folder, files = self.flow._scan_files(sub, days=0, recursive=False)
        self.assertEqual(len(files), 1)


class ApiTests(unittest.TestCase):
    def setUp(self):
        from flask import Flask
        self.root = tempfile.mkdtemp(prefix="v74api_")
        self.db = database.DB(os.path.join(self.root, "data.db"))
        self.jid = self.db.add_job({"title": "Java开发工程师", "job_no": "JOB-2026-9201"})
        self.cfg = dict(CFG)
        self.app = Flask(__name__)
        self.app.register_blueprint(create_blueprint(
            self.db, lambda: self.cfg, self.root, os.path.join(SRC, "static"), "7.4.0"))
        self.client = self.app.test_client()
        self.token = self.client.get("/api/resume/token").get_json()["data"]["token"]
        self.headers = {"X-Resume-Token": self.token}

    def tearDown(self):
        try:
            self.db.conn.close()
        except Exception:
            pass
        shutil.rmtree(self.root, ignore_errors=True)

    def test_requires_token(self):
        r = self.client.post("/api/resume/rules", json={"name": "x", "folder": self.root})
        self.assertEqual(r.status_code, 403)

    def test_rule_and_download_and_archive(self):
        r = self.client.post("/api/resume/rules", headers=self.headers, json={
            "name": "API", "folder": os.path.join(self.root, "out"),
            "pattern": "{姓名}_{日期}", "default_job_id": self.jid,
            "source_label": "API来源", "is_default": 1, "enabled": 1,
        })
        self.assertTrue(r.get_json()["success"])
        rid = r.get_json()["data"]["id"]
        p = os.path.join(self.root, "张三_Java开发.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("姓名：张三\n电话：13800138000\n应聘岗位：Java开发工程师\n")
        r = self.client.post("/api/resume/download", headers=self.headers, json={
            "path": p, "url": "https://www.zhipin.com/x", "page_title": "BOSS",
            "download_id": "api1",
        })
        j = r.get_json()
        self.assertTrue(j["success"], j)
        iid = j["data"]["item"]["id"]
        self.assertEqual(j["data"]["item"]["status"], "pending")
        r = self.client.post("/api/resume/items/%d/archive" % iid, headers=self.headers,
                             json={"rule_id": rid, "import": 1, "duplicate": "new"})
        j = r.get_json()
        self.assertTrue(j["success"], j)
        self.assertEqual(j["data"]["item"]["status"], "imported")
        self.assertEqual(len(self.db.list_candidates({})), 1)

    def test_auto_archive(self):
        r = self.client.post("/api/resume/rules", headers=self.headers, json={
            "name": "自动", "folder": os.path.join(self.root, "auto"),
            "pattern": "{姓名}_{原文件名}", "auto_archive": 1, "auto_import": 0,
            "enabled": 1, "is_default": 1,
        })
        rid = r.get_json()["data"]["id"]
        p = os.path.join(self.root, "赵六.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("姓名：赵六\n")
        r = self.client.post("/api/resume/download", headers=self.headers, json={
            "path": p, "download_id": "auto1", "url": "", "page_title": "",
        })
        j = r.get_json()
        self.assertTrue(j["success"], j)
        self.assertTrue(j["data"]["auto_archived"])
        self.assertEqual(j["data"]["item"]["status"], "archived")


if __name__ == "__main__":
    unittest.main(verbosity=2)


