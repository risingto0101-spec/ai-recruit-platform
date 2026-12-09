# -*- coding: utf-8 -*-
"""V7.4 简历归档数据访问：resume_rules / resume_files。"""
import json

from database import now

RULE_FIELDS = (
    "name", "folder", "subfolder_pattern", "pattern", "match_sites",
    "match_keywords", "default_job_id", "source_label", "auto_import",
    "auto_archive", "enabled", "is_default", "sort_order",
)
ITEM_FIELDS = (
    "download_id", "source", "source_url", "page_title", "original_path",
    "original_name", "stored_path", "stored_name", "rule_id", "candidate_id",
    "size", "sha256", "ext", "status", "parse_mode", "parsed_json", "error",
    "archived_at", "imported_at",
)


def _int(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


class ResumeStore:
    def __init__(self, db):
        self.db = db

    # ---------------- 规则 ----------------
    def list_rules(self, include_disabled=True):
        sql = ("SELECT r.*, j.title AS job_title, j.job_no AS job_no, j.batch AS batch "
               "FROM resume_rules r LEFT JOIN jobs j ON j.id=r.default_job_id WHERE 1=1")
        if not include_disabled:
            sql += " AND r.enabled=1"
        sql += " ORDER BY r.is_default DESC, r.sort_order ASC, r.id ASC"
        return self.db.q(sql)

    def get_rule(self, rid):
        try:
            rid = int(rid)
        except Exception:
            return None
        return self.db.one(
            "SELECT r.*, j.title AS job_title, j.job_no AS job_no, j.batch AS batch "
            "FROM resume_rules r LEFT JOIN jobs j ON j.id=r.default_job_id WHERE r.id=?",
            (rid,))

    def default_rule(self):
        row = self.db.one(
            "SELECT r.*, j.title AS job_title, j.job_no AS job_no, j.batch AS batch "
            "FROM resume_rules r LEFT JOIN jobs j ON j.id=r.default_job_id "
            "WHERE r.enabled=1 AND r.is_default=1 ORDER BY r.id LIMIT 1")
        if row:
            return row
        return self.db.one(
            "SELECT r.*, j.title AS job_title, j.job_no AS job_no, j.batch AS batch "
            "FROM resume_rules r LEFT JOIN jobs j ON j.id=r.default_job_id "
            "WHERE r.enabled=1 ORDER BY r.sort_order, r.id LIMIT 1")

    def save_rule(self, data, rid=None):
        d = dict(data or {})
        if not str(d.get("name") or "").strip():
            raise ValueError("规则名称不能为空")
        if not str(d.get("folder") or "").strip():
            raise ValueError("目标文件夹不能为空")
        name = str(d["name"]).strip()
        folder = str(d["folder"]).strip()
        pattern = str(d.get("pattern") or "").strip() or "{姓名}_{应聘岗位}_{日期}"
        vals = (
            name, folder, str(d.get("subfolder_pattern") or "").strip(), pattern,
            str(d.get("match_sites") or "").strip(),
            str(d.get("match_keywords") or "").strip(),
            _int(d.get("default_job_id"), 0) or None,
            str(d.get("source_label") or "").strip(),
            1 if _int(d.get("auto_import"), 0) else 0,
            1 if _int(d.get("auto_archive"), 0) else 0,
            1 if _int(d.get("enabled", 1), 1) else 0,
            1 if _int(d.get("is_default"), 0) else 0,
            _int(d.get("sort_order"), 0),
        )
        if rid:
            self.db.exe(
                "UPDATE resume_rules SET name=?,folder=?,subfolder_pattern=?,pattern=?,"
                "match_sites=?,match_keywords=?,default_job_id=?,source_label=?,"
                "auto_import=?,auto_archive=?,enabled=?,is_default=?,sort_order=?,"
                "updated_at=? WHERE id=?",
                vals + (now(), int(rid)))
            new_id = int(rid)
        else:
            new_id = self.db.exe(
                "INSERT INTO resume_rules (name,folder,subfolder_pattern,pattern,"
                "match_sites,match_keywords,default_job_id,source_label,auto_import,"
                "auto_archive,enabled,is_default,sort_order,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                vals + (now(), now()))
        if vals[11]:
            self.db.exe("UPDATE resume_rules SET is_default=0 WHERE id!=?", (new_id,))
        return self.get_rule(new_id)

    def delete_rule(self, rid):
        self.db.exe("DELETE FROM resume_rules WHERE id=?", (int(rid),))

    # ---------------- 文件记录 ----------------
    def create_item(self, data):
        d = dict(data or {})
        t = now()
        rid = self.db.exe(
            "INSERT INTO resume_files (download_id,source,source_url,page_title,"
            "original_path,original_name,stored_path,stored_name,rule_id,candidate_id,"
            "size,sha256,ext,status,parse_mode,parsed_json,error,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (d.get("download_id") or "", d.get("source") or "", d.get("source_url") or "",
             d.get("page_title") or "", d.get("original_path") or "",
             d.get("original_name") or "", d.get("stored_path") or "",
             d.get("stored_name") or "", d.get("rule_id") or None,
             d.get("candidate_id") or None, _int(d.get("size"), 0),
             d.get("sha256") or "", d.get("ext") or "",
             d.get("status") or "pending", d.get("parse_mode") or "",
             d.get("parsed_json") or "{}", d.get("error") or "", t))
        return self.get_item(rid)

    def get_item(self, iid):
        try:
            iid = int(iid)
        except Exception:
            return None
        return self.db.one(
            "SELECT f.*, r.name AS rule_name, r.folder AS rule_folder, "
            "r.pattern AS rule_pattern, r.subfolder_pattern AS rule_subfolder, "
            "r.source_label AS rule_source_label, r.auto_import AS rule_auto_import, "
            "c.name AS candidate_name "
            "FROM resume_files f LEFT JOIN resume_rules r ON r.id=f.rule_id "
            "LEFT JOIN candidates c ON c.id=f.candidate_id WHERE f.id=?", (iid,))

    def list_items(self, status=None, keyword="", limit=300, offset=0):
        sql = ("SELECT f.*, r.name AS rule_name, r.folder AS rule_folder, "
               "r.pattern AS rule_pattern, r.subfolder_pattern AS rule_subfolder, "
               "c.name AS candidate_name "
               "FROM resume_files f LEFT JOIN resume_rules r ON r.id=f.rule_id "
               "LEFT JOIN candidates c ON c.id=f.candidate_id WHERE 1=1")
        args = []
        if status and status != "all":
            if status == "done":
                sql += " AND f.status IN ('archived','imported')"
            else:
                sql += " AND f.status=?"
                args.append(status)
        kw = str(keyword or "").strip()
        if kw:
            sql += (" AND (f.original_name LIKE ? OR f.stored_name LIKE ? "
                    "OR f.page_title LIKE ? OR f.parsed_json LIKE ?)")
            args.extend(["%" + kw + "%"] * 4)
        sql += " ORDER BY f.id DESC LIMIT ? OFFSET ?"
        args.extend([max(1, min(1000, int(limit))), max(0, int(offset))])
        return self.db.q(sql, args)

    def counts(self):
        rows = self.db.q("SELECT status, COUNT(*) AS n FROM resume_files GROUP BY status")
        out = {"pending": 0, "archived": 0, "imported": 0, "ignored": 0,
               "failed": 0, "missing": 0, "all": 0}
        for r in rows:
            k = r.get("status") or "pending"
            n = _int(r.get("n"), 0)
            out[k] = n
            out["all"] += n
        return out

    def find_by_sha(self, sha):
        if not sha:
            return None
        return self.db.one(
            "SELECT * FROM resume_files WHERE sha256=? AND status NOT IN ('failed','ignored') "
            "ORDER BY id DESC LIMIT 1", (sha,))

    def find_by_download(self, download_id):
        if not download_id:
            return None
        return self.db.one("SELECT * FROM resume_files WHERE download_id=? ORDER BY id DESC LIMIT 1",
                           (str(download_id),))

    def find_by_original(self, path):
        if not path:
            return None
        return self.db.one(
            "SELECT * FROM resume_files WHERE original_path=? AND status NOT IN ('failed','ignored') "
            "ORDER BY id DESC LIMIT 1", (str(path),))

    def items_for_candidate(self, cid):
        return self.db.q(
            "SELECT id,original_name,stored_name,stored_path,source,size,status,"
            "created_at,archived_at,imported_at FROM resume_files WHERE candidate_id=? "
            "ORDER BY id DESC", (int(cid),))

    def update_item(self, iid, data):
        d = dict(data or {})
        fields, vals = [], []
        for k in ITEM_FIELDS:
            if k in d:
                fields.append("%s=?" % k)
                vals.append(d[k])
        if not fields:
            return self.get_item(iid)
        vals.append(int(iid))
        self.db.exe("UPDATE resume_files SET " + ",".join(fields) + " WHERE id=?", vals)
        return self.get_item(iid)

    def parsed(self, item):
        try:
            data = json.loads((item or {}).get("parsed_json") or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def set_parsed(self, iid, fields, mode=""):
        upd = {"parsed_json": json.dumps(fields or {}, ensure_ascii=False)}
        if mode:
            upd["parse_mode"] = mode
        return self.update_item(iid, upd)
