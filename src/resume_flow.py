# -*- coding: utf-8 -*-
"""V7.4 简历收件箱：下载回传、归档、命名、解析导入。

边界：
  * 浏览器扩展只回传“下载完成”的本地路径；本模块负责移动/改名；
  * 所有落盘操作先校验路径、扩展名、大小；
  * 导入复用平台现有 AI / 本地解析与岗位库，不另造一套字段规则。
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timedelta

from flask import Blueprint, jsonify, request, send_from_directory

import ai_client
import matcher
from resume_naming import (
    build_filename, human_size, is_subpath, next_sequence, render_pattern,
    resolve_target, sample_values, sanitize_component, unique_path,
)
from resume_parse import (
    choose_job, extract_text, merge_fields, parse_filename, parse_resume_file,
)
from resume_store import ResumeStore

RESUME_TOKEN = uuid.uuid4().hex

STATUS_TEXT = {
    "pending": "待确认",
    "archived": "已归档",
    "imported": "已导入",
    "ignored": "已忽略",
    "failed": "失败",
    "missing": "文件丢失",
}

IMPORT_FIELDS = (
    "name", "gender", "location", "school", "education", "english_level",
    "years_exp", "intended_job", "skills", "salary_expect", "phone", "wechat",
    "email", "work_experience", "project_experience",
)


def _ok(data=None, **kw):
    r = {"success": True}
    if data is not None:
        r["data"] = data
    r.update(kw)
    return jsonify(r)


def _fail(msg, code=400):
    return jsonify({"success": False, "error": str(msg)}), code


def _int(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


def _flag(v, default=0):
    if v is None:
        return default
    return 1 if str(v) not in ("0", "", "false", "False", "None", "off") else 0


class ResumeFlow:
    def __init__(self, db, cfg_getter, base_dir, static_dir, version):
        self.db = db
        self.cfg_getter = cfg_getter
        self.base_dir = os.path.abspath(base_dir)
        self.static_dir = static_dir
        self.version = version
        self.store = ResumeStore(db)
        self.lock = threading.Lock()
        self.upload_dir = os.path.join(self.base_dir, "uploads")
        os.makedirs(self.upload_dir, exist_ok=True)

    # ---------------- 基础 ----------------
    def cfg(self):
        try:
            return self.cfg_getter() or {}
        except Exception:
            return {}

    def setting(self, key, default=""):
        return self.cfg().get(key, default)

    def enabled(self):
        return str(self.setting("resume_enabled", "1")) != "0"

    def allowed_exts(self):
        raw = str(self.setting("resume_allowed_ext", ".pdf,.docx,.doc,.txt,.md,.rtf"))
        out = []
        for x in re.split(r"[,，;\s]+", raw):
            x = x.strip().lower()
            if not x:
                continue
            if not x.startswith("."):
                x = "." + x
            out.append(x)
        return set(out) or {".pdf", ".docx", ".doc", ".txt", ".md"}

    def min_bytes(self):
        try:
            kb = float(self.setting("resume_min_kb", "20"))
        except Exception:
            kb = 20
        return max(0, int(kb * 1024))

    def ignore_keywords(self):
        raw = str(self.setting("resume_ignore_keywords", ""))
        return [x.strip().lower() for x in re.split(r"[,，;]", raw) if x.strip()]

    def jobs(self):
        try:
            return self.db.list_jobs(archived="all")
        except Exception:
            return []

    def token_ok(self):
        supplied = (request.headers.get("X-Resume-Token")
                    or request.args.get("token") or "")
        if not supplied:
            d = request.get_json(silent=True) or {}
            supplied = d.get("_token") or ""
        return str(supplied) == RESUME_TOKEN

    def require_token(self):
        if self.token_ok():
            return None
        return _fail("本机令牌无效，请刷新页面后重试", 403)

    # ---------------- 文件/规则 ----------------
    def _sha256(self, path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                block = f.read(1024 * 1024)
                if not block:
                    break
                h.update(block)
        return h.hexdigest()

    def _validate_file(self, path):
        p = os.path.abspath(os.path.expandvars(os.path.expanduser(str(path or "").strip())))
        if not p or not os.path.isfile(p):
            raise ValueError("文件不存在：%s" % (path or ""))
        ext = os.path.splitext(p)[1].lower()
        if ext not in self.allowed_exts():
            raise ValueError("不支持的简历格式：%s" % (ext or "无扩展名"))
        size = os.path.getsize(p)
        if size < self.min_bytes():
            raise ValueError("文件过小（%s），已忽略" % human_size(size))
        name = os.path.basename(p)
        low = name.lower()
        for kw in self.ignore_keywords():
            if kw and kw in low:
                raise ValueError("文件名包含忽略词「%s」" % kw)
        return p, ext, size

    def _source_label(self, site="", url="", title=""):
        text = "%s %s %s" % (site or "", url or "", title or "")
        low = text.lower()
        if "zhipin" in low or "boss" in low:
            return "BOSS直聘"
        if "zhaopin" in low or "智联" in text:
            return "智联招聘"
        if "liepin" in low or "猎聘" in text:
            return "猎聘"
        if "51job" in low or "前程无忧" in text:
            return "前程无忧"
        if "lagou" in low or "拉勾" in text:
            return "拉勾"
        return (site or "").strip() or "浏览器下载"

    def _rule_score(self, rule, url, title, filename, parsed):
        text = ("%s %s %s" % (url or "", title or "", filename or "")).lower()
        score = 0
        for site in re.split(r"[,，;\s]+", str(rule.get("match_sites") or "")):
            site = site.strip().lower()
            if site and site in text:
                score += 100
        for kw in re.split(r"[,，;\s]+", str(rule.get("match_keywords") or "")):
            kw = kw.strip().lower()
            if kw and kw in text:
                score += 60
        if rule.get("default_job_id") and parsed.get("intended_job"):
            if str(parsed.get("intended_job")) == str(rule.get("job_title") or ""):
                score += 30
        if _int(rule.get("is_default")):
            score += 10
        return score

    def _match_rule(self, url="", title="", filename="", parsed=None):
        parsed = parsed or {}
        rules = self.store.list_rules(include_disabled=False)
        best, best_score = None, -1
        for r in rules:
            s = self._rule_score(r, url, title, filename, parsed)
            if s > best_score:
                best, best_score = r, s
        if best and best_score > 0:
            return best
        return self.store.default_rule() or (best if best else None)

    def _values(self, item, parsed, rule, job=None, seq=1, when=None):
        when = when or datetime.now()
        rule = rule or {}
        job = job or {}
        name = str(parsed.get("name") or "").strip()
        job_title = str((rule or {}).get("job_title") or job.get("title")
                        or parsed.get("intended_job") or "").strip()
        return {
            "姓名": name or "未识别",
            "应聘岗位": job_title,
            "岗位编号": str(job.get("job_no") or rule.get("job_no") or ""),
            "批次": str(job.get("batch") or rule.get("batch") or ""),
            "学历": parsed.get("education") or "",
            "学校": parsed.get("school") or "",
            "工作年限": parsed.get("years_exp") or "",
            "电话": parsed.get("phone") or "",
            "邮箱": parsed.get("email") or "",
            "性别": parsed.get("gender") or "",
            "现居地": parsed.get("location") or "",
            "来源": item.get("source") or rule.get("source_label") or "",
            "公司": self.setting("company_name", ""),
            "序号": "%03d" % max(1, int(seq or 1)),
            "原文件名": os.path.splitext(item.get("original_name") or "")[0] or "简历",
            "扩展名": str(item.get("ext") or "").lstrip("."),
        }

    def _suggest(self, item, parsed, rule, job=None, seq=1):
        pattern = (rule or {}).get("pattern") or "{姓名}_{原文件名}"
        values = self._values(item, parsed, rule, job, seq)
        stem = build_filename(pattern, values, item.get("ext") or "pdf")
        try:
            target_dir = resolve_target((rule or {}).get("folder") or self.upload_dir,
                                        (rule or {}).get("subfolder_pattern") or "",
                                        values)
        except Exception:
            target_dir = (rule or {}).get("folder") or self.upload_dir
        return stem, target_dir, pattern, values

    def _item_public(self, item, detail=False):
        if not item:
            return None
        parsed = self.store.parsed(item)
        rule = self.store.get_rule(item.get("rule_id")) if item.get("rule_id") else None
        if not rule:
            rule = self._match_rule(item.get("source_url") or "", item.get("page_title") or "",
                                    item.get("original_name") or "", parsed)
        job = None
        if parsed.get("_job_id"):
            try:
                job = self.db.get_job(int(parsed.get("_job_id")))
            except Exception:
                job = None
        suggested, target_dir, pattern, values = self._suggest(item, parsed, rule, job)
        out = dict(item)
        out["parsed"] = parsed
        out["status_text"] = STATUS_TEXT.get(item.get("status"), item.get("status") or "")
        out["size_text"] = human_size(item.get("size"))
        out["suggested_name"] = suggested
        out["target_dir"] = target_dir
        out["pattern"] = pattern
        out["values"] = values
        out["rule"] = dict(rule) if rule else None
        paths = [item.get("original_path"), item.get("stored_path")]
        out["file_exists"] = any(p and os.path.isfile(p) for p in paths)
        if detail:
            dups = self._find_duplicates(parsed)
            out["duplicates"] = dups
            out["rules"] = self.store.list_rules(include_disabled=False)
            out["jobs"] = self.jobs()
            out["text_len"] = 0
            p = item.get("stored_path") or item.get("original_path")
            if p and os.path.isfile(p):
                try:
                    out["text_len"] = len(extract_text(p, max_chars=30000))
                except Exception:
                    pass
        return out

    # ---------------- 查重 ----------------
    def _find_duplicates(self, fields):
        out, seen = [], set()

        def add(rows, reason):
            for r in rows:
                cid = r.get("id")
                if cid in seen:
                    continue
                seen.add(cid)
                r = dict(r)
                r["match_reason"] = reason
                out.append(r)

        phone = re.sub(r"\D", "", str(fields.get("phone") or ""))
        if len(phone) >= 7:
            add(self.db.q(
                "SELECT id,name,phone,email,status,intended_job,job_id,archived,updated_at "
                "FROM candidates WHERE REPLACE(REPLACE(REPLACE(phone,' ',''),'-',''),'+86','')=? "
                "ORDER BY archived ASC, updated_at DESC LIMIT 5", (phone,)), "手机号一致")
        email = str(fields.get("email") or "").strip().lower()
        if email:
            add(self.db.q(
                "SELECT id,name,phone,email,status,intended_job,job_id,archived,updated_at "
                "FROM candidates WHERE LOWER(email)=? ORDER BY archived ASC, updated_at DESC LIMIT 5",
                (email,)), "邮箱一致")
        name = str(fields.get("name") or "").strip()
        if name and name != "未识别":
            jid = fields.get("_job_id")
            if jid:
                add(self.db.q(
                    "SELECT id,name,phone,email,status,intended_job,job_id,archived,updated_at "
                    "FROM candidates WHERE name=? AND job_id=? ORDER BY archived ASC, updated_at DESC LIMIT 5",
                    (name, int(jid))), "姓名+岗位一致")
            else:
                add(self.db.q(
                    "SELECT id,name,phone,email,status,intended_job,job_id,archived,updated_at "
                    "FROM candidates WHERE name=? ORDER BY archived ASC, updated_at DESC LIMIT 5",
                    (name,)), "姓名一致")
        for r in out:
            r["archived_text"] = "已归档" if _int(r.get("archived")) else "在途"
            if r.get("job_id"):
                j = self.db.get_job(r["job_id"])
                r["job_title"] = (j or {}).get("title") or ""
            else:
                r["job_title"] = r.get("intended_job") or ""
        return out[:8]

    # ---------------- 创建待确认项 ----------------
    def _create_item(self, path, source="", url="", title="", download_id="", size=None,
                     rule_id=None):
        p, ext, real_size = self._validate_file(path)
        if download_id:
            old = self.store.find_by_download(download_id)
            if old:
                return old, "exists"
        sha = self._sha256(p)
        old = self.store.find_by_sha(sha)
        if old:
            return old, "duplicate"
        jobs = self.jobs()
        parsed = parse_filename(os.path.basename(p), jobs)
        parsed.pop("_job_id", None)
        parse_mode = "filename"
        # 本地读正文补全姓名/岗位（不调用 AI，下载时也很快）；失败不影响归档
        try:
            res = parse_resume_file(self.cfg(), p, os.path.basename(p), jobs, use_ai=False)
            parsed = merge_fields(parsed, res.get("fields") or {}, overwrite=False)
            if res.get("job_id"):
                parsed["_job_id"] = res.get("job_id")
            if res.get("mode") and res.get("mode") != "none":
                parse_mode = res.get("mode")
        except Exception:
            pass
        rule = self.store.get_rule(rule_id) if rule_id else None
        if not rule:
            rule = self._match_rule(url, title, os.path.basename(p), parsed)
        if rule and rule.get("default_job_id") and not parsed.get("intended_job"):
            parsed["intended_job"] = rule.get("job_title") or ""
            parsed["_job_id"] = rule.get("default_job_id")
        item = self.store.create_item({
            "download_id": str(download_id or ""),
            "source": source or self._source_label("", url, title),
            "source_url": url or "",
            "page_title": title or "",
            "original_path": p,
            "original_name": os.path.basename(p),
            "rule_id": (rule or {}).get("id") or None,
            "size": size or real_size,
            "sha256": sha,
            "ext": ext.lstrip("."),
            "status": "pending",
            "parse_mode": parse_mode,
            "parsed_json": json.dumps(parsed, ensure_ascii=False),
        })
        return item, "created"

    # ---------------- 归档 ----------------
    def _do_archive(self, item, body=None):
        body = body or {}
        with self.lock:
            item = self.store.get_item(item["id"])
            if not item:
                raise ValueError("记录不存在")
            if item.get("status") == "imported":
                return self._item_public(item, detail=True), None
            src = item.get("original_path") or ""
            if item.get("status") == "archived" and src and not os.path.isfile(src):
                stored = item.get("stored_path") or ""
                if _flag(body.get("import"), 0) and stored and os.path.isfile(stored):
                    _cid, meta = self._do_import(item, self.store.parsed(item), body)
                    return self._item_public(self.store.get_item(item["id"]), detail=True), meta
                return self._item_public(item, detail=True), None
            if not src or not os.path.isfile(src):
                self.store.update_item(item["id"], {"status": "missing", "error": "源文件不存在"})
                raise ValueError("源文件已被移动或删除，请重新选择文件")
            parsed = self.store.parsed(item)
            fields = body.get("fields") or {}
            if isinstance(fields, dict):
                for k in IMPORT_FIELDS:
                    if fields.get(k) not in (None, ""):
                        parsed[k] = fields.get(k)
            rule = self.store.get_rule(body.get("rule_id") or item.get("rule_id"))
            if not rule:
                rule = self._match_rule(item.get("source_url") or "", item.get("page_title") or "",
                                        item.get("original_name") or "", parsed)
            job = None
            if (rule or {}).get("default_job_id"):
                job = self.db.get_job(rule.get("default_job_id"))
            values = self._values(item, parsed, rule, job, seq=1)
            target_dir = resolve_target((rule or {}).get("folder") or self.upload_dir,
                                        (rule or {}).get("subfolder_pattern") or "",
                                        values)
            os.makedirs(target_dir, exist_ok=True)
            if not os.access(target_dir, os.W_OK):
                raise ValueError("目标文件夹不可写：%s" % target_dir)
            seq = next_sequence(target_dir, (rule or {}).get("pattern") or "", item.get("ext") or "")
            values = self._values(item, parsed, rule, job, seq=seq)
            name_in = str(body.get("filename") or "").strip()
            if name_in:
                name_in = os.path.basename(name_in.replace("\\", "/"))
                stem, ext = os.path.splitext(name_in)
                if not ext:
                    ext = "." + str(item.get("ext") or "pdf").lstrip(".")
                filename = sanitize_component(stem, max_len=140) + ext.lower()
            else:
                filename = build_filename((rule or {}).get("pattern") or "{姓名}_{原文件名}",
                                          values, item.get("ext") or "pdf")
            target = os.path.join(target_dir, filename)
            collision = str(self.setting("resume_collision", "rename"))
            if os.path.exists(target) and os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(target)):
                pass
            elif collision == "overwrite":
                try:
                    if os.path.isfile(target):
                        os.remove(target)
                except OSError:
                    raise ValueError("无法覆盖同名文件：%s" % target)
            else:
                target = unique_path(target, collision)
                if not target:
                    raise ValueError("同名文件已存在，按设置跳过")
            move = body.get("move")
            if move is None:
                move = str(self.setting("resume_move", "1")) != "0"
            same = os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(target))
            try:
                if not same:
                    if move:
                        shutil.move(src, target)
                    else:
                        shutil.copy2(src, target)
            except Exception as e:
                raise ValueError("归档失败：%s" % e)
            self.store.update_item(item["id"], {
                "stored_path": target,
                "stored_name": os.path.basename(target),
                "rule_id": (rule or {}).get("id") or None,
                "status": "archived",
                "archived_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "parsed_json": json.dumps(parsed, ensure_ascii=False),
                "error": "",
            })
            item = self.store.get_item(item["id"])
            cand = None
            decision = body.get("duplicate") or ""
            if _flag(body.get("import"), 0):
                cand, meta = self._do_import(item, parsed, body)
                item = self.store.get_item(item["id"])
                return self._item_public(item, detail=True), meta
            return self._item_public(item, detail=True), None

    # ---------------- 导入 ----------------
    def _do_import(self, item, parsed, body=None):
        body = body or {}
        path = item.get("stored_path") or item.get("original_path")
        if not path or not os.path.isfile(path):
            return None, {"error": "归档文件不存在"}
        use_ai = str(body.get("use_ai", "1")) != "0"
        jobs = self.jobs()
        res = parse_resume_file(self.cfg(), path, item.get("original_name") or "", jobs, use_ai=use_ai)
        fields = merge_fields(parsed, res.get("fields") or {}, overwrite=False)
        overrides = body.get("fields") or {}
        if isinstance(overrides, dict):
            for k in IMPORT_FIELDS:
                if overrides.get(k) not in (None, ""):
                    fields[k] = overrides.get(k)
        text = extract_text(path, max_chars=30000)
        if res.get("job_id"):
            fields["_job_id"] = res.get("job_id")
        # 正文里没有姓名时，用文件名里的姓名；仍没有则要求补录
        name = str(fields.get("name") or "").strip()
        if not name or name == "未识别":
            return None, {"needs_name": True, "message": "未识别出姓名，请手动补录后再导入"}
        rule = self.store.get_rule(item.get("rule_id"))
        job = None
        if (rule or {}).get("default_job_id"):
            job = self.db.get_job(rule.get("default_job_id"))
        if job:
            fields["intended_job"] = job.get("title") or fields.get("intended_job")
            fields["_job_id"] = job.get("id")
        elif not fields.get("_job_id"):
            title, jid, hint = choose_job(self.cfg(), text, fields, jobs, use_ai=use_ai)
            if title:
                fields["intended_job"] = title
            if jid:
                fields["_job_id"] = jid
        dups = self._find_duplicates(fields)
        decision = str(body.get("duplicate") or "").strip().lower()
        if dups and decision in ("", "ask"):
            return None, {"needs_decision": True, "duplicates": dups,
                          "message": "发现可能重复的候选人，请选择更新/新建/仅归档"}
        if decision == "skip":
            return None, {"skipped": True, "duplicates": dups}
        target_cid = None
        if decision == "update":
            target_cid = body.get("candidate_id")
            if not target_cid and dups:
                target_cid = dups[0].get("id")
            if target_cid:
                self._update_candidate(target_cid, fields, item)
        if not target_cid:
            target_cid = self._create_candidate(fields, item, res)
        if target_cid:
            self.store.update_item(item["id"], {
                "candidate_id": target_cid,
                "status": "imported",
                "imported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "parse_mode": res.get("mode") or item.get("parse_mode") or "",
            })
            self.db.add_import_log("简历归档", item.get("stored_name") or item.get("original_name"), 1)
            self.db.log(target_cid, "简历归档",
                        "归档并导入：%s" % (item.get("stored_name") or ""))
            return target_cid, {"candidate_id": target_cid, "mode": res.get("mode"),
                                "text_len": res.get("text_len", 0)}
        return None, {"error": "导入失败"}

    def _create_candidate(self, fields, item, res=None):
        name = str(fields.get("name") or "").strip()
        if not name or name == "未识别":
            return None
        rule = self.store.get_rule(item.get("rule_id"))
        source = ((rule or {}).get("source_label") or item.get("source") or "简历归档").strip()
        data = {k: fields.get(k) for k in IMPORT_FIELDS if fields.get(k) not in (None, "")}
        data["name"] = name
        data["source"] = source
        data["status"] = str(self.setting("resume_import_status", "待联系") or "待联系")
        data["job_id"] = fields.get("_job_id") or ((rule or {}).get("default_job_id") or None)
        data["notes"] = "简历归档：%s" % (item.get("stored_path") or item.get("original_path") or "")
        text = extract_text(item.get("stored_path") or item.get("original_path"), max_chars=20000)
        if text:
            data["raw_text"] = text
        data["work_experience"] = fields.get("work_experience") or "[]"
        data["project_experience"] = fields.get("project_experience") or "[]"
        try:
            cid = self.db.add_candidate(data)
            return cid
        except Exception:
            return None

    def _update_candidate(self, cid, fields, item):
        old = self.db.get_candidate(cid)
        if not old:
            return
        upd = {}
        for k in IMPORT_FIELDS:
            v = fields.get(k)
            if v in (None, "") or str(v) == "未识别":
                continue
            if not str(old.get(k) or "").strip():
                upd[k] = v
        if fields.get("_job_id") and not old.get("job_id"):
            upd["job_id"] = fields.get("_job_id")
        if not str(old.get("source") or "").strip():
            upd["source"] = item.get("source") or ""
        note = "简历归档：%s" % (item.get("stored_name") or "")
        if note not in str(old.get("notes") or ""):
            upd["notes"] = (str(old.get("notes") or "").strip() + "\n" + note).strip()
        if upd:
            self.db.update_candidate(cid, upd, operator="系统")
            self.db.log(cid, "简历归档", "补充简历信息：%s" % (item.get("stored_name") or ""))

    # ---------------- 扫描 ----------------
    def _scan_files(self, folder, days=0, recursive=False, limit=500):
        folder = os.path.abspath(os.path.expandvars(os.path.expanduser(str(folder or "").strip())))
        if not os.path.isdir(folder):
            raise ValueError("文件夹不存在：%s" % folder)
        cutoff = None
        try:
            days = int(days or 0)
        except Exception:
            days = 0
        if days > 0:
            cutoff = time.time() - days * 86400
        exts = self.allowed_exts()
        min_size = self.min_bytes()
        out = []

        def visit(d, depth):
            if len(out) >= limit:
                return
            try:
                entries = list(os.scandir(d))
            except OSError:
                return
            for e in entries:
                if len(out) >= limit:
                    return
                try:
                    if e.is_dir(follow_symlinks=False):
                        if recursive and depth < 3:
                            visit(e.path, depth + 1)
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    ext = os.path.splitext(e.name)[1].lower()
                    if ext not in exts:
                        continue
                    st = e.stat()
                    if st.st_size < min_size:
                        continue
                    if cutoff and st.st_mtime < cutoff:
                        continue
                except OSError:
                    continue
                out.append(e.path)

        visit(folder, 0)
        return folder, out

    # ---------------- 路由 ----------------
    def register(self, app=None):
        bp = Blueprint("resume_v74", __name__)

        @bp.route("/api/resume/health")
        def health():
            return _ok({"app": "resume", "version": self.version,
                        "enabled": self.enabled(), "token_required": True})

        @bp.route("/api/resume/token")
        def token():
            return _ok({"token": RESUME_TOKEN, "version": self.version})

        @bp.route("/api/resume/rules", methods=["GET"])
        def rules_list():
            return _ok(self.store.list_rules(include_disabled=True))

        @bp.route("/api/resume/rules", methods=["POST"])
        def rules_add():
            bad = self.require_token()
            if bad:
                return bad
            try:
                return _ok(self.store.save_rule(request.get_json(force=True) or {}))
            except Exception as e:
                return _fail(e)

        @bp.route("/api/resume/rules/<int:rid>", methods=["PUT"])
        def rules_update(rid):
            bad = self.require_token()
            if bad:
                return bad
            try:
                return _ok(self.store.save_rule(request.get_json(force=True) or {}, rid=rid))
            except Exception as e:
                return _fail(e)

        @bp.route("/api/resume/rules/<int:rid>", methods=["DELETE"])
        def rules_delete(rid):
            bad = self.require_token()
            if bad:
                return bad
            self.store.delete_rule(rid)
            return _ok()

        @bp.route("/api/resume/validate-folder", methods=["POST"])
        def validate_folder():
            bad = self.require_token()
            if bad:
                return bad
            d = request.get_json(force=True) or {}
            folder = str(d.get("folder") or "").strip()
            if not folder:
                return _fail("请填写文件夹路径")
            folder = os.path.abspath(os.path.expandvars(os.path.expanduser(folder)))
            create = _flag(d.get("create"), 1)
            if not os.path.isdir(folder):
                if not create:
                    return _fail("文件夹不存在：%s" % folder)
                try:
                    os.makedirs(folder, exist_ok=True)
                except OSError as e:
                    return _fail("创建文件夹失败：%s" % e)
            okwrite = True
            try:
                test = os.path.join(folder, ".resume_write_test_%s" % uuid.uuid4().hex[:8])
                with open(test, "wb") as f:
                    f.write(b"ok")
                os.remove(test)
            except Exception:
                okwrite = False
            if not okwrite:
                return _fail("文件夹不可写：%s" % folder)
            return _ok({"folder": folder, "writable": True})

        @bp.route("/api/resume/preview", methods=["POST"])
        def preview():
            d = request.get_json(force=True) or {}
            pattern = str(d.get("pattern") or "{姓名}_{应聘岗位}_{日期}")
            values = dict(sample_values())
            values.update(d.get("values") or {})
            ext = str(d.get("ext") or "pdf").lstrip(".")
            try:
                sub = str(d.get("subfolder_pattern") or "").strip()
                return _ok({"filename": build_filename(pattern, values, ext),
                            "folder": render_pattern(sub, values) if sub else "",
                            "values": values})
            except Exception as e:
                return _fail(e)

        @bp.route("/api/resume/download", methods=["POST"])
        def download_seen():
            bad = self.require_token()
            if bad:
                return bad
            if not self.enabled():
                return _fail("简历归档总开关已关闭", 409)
            d = request.get_json(force=True) or {}
            path = d.get("path") or d.get("filename") or ""
            try:
                item, state = self._create_item(
                    path, source=d.get("site") or "", url=d.get("url") or "",
                    title=d.get("page_title") or d.get("title") or "",
                    download_id=d.get("download_id") or "",
                    size=d.get("size") or None,
                    rule_id=d.get("rule_id") or None)
            except Exception as e:
                return _fail(e)
            public = self._item_public(item, detail=False)
            auto = False
            rule = public.get("rule") or {}
            if state in ("created", "exists") and _int(rule.get("auto_archive")):
                try:
                    public, _meta = self._do_archive(item, {"import": rule.get("auto_import"),
                                                            "duplicate": self.setting("resume_duplicate", "ask")})
                    auto = True
                except Exception as e:
                    public = self._item_public(self.store.get_item(item["id"]))
                    public["auto_error"] = str(e)
            return _ok({"item": public, "state": state, "auto_archived": auto,
                        "confirm_url": "/resume/confirm/%d" % item["id"]})

        @bp.route("/api/resume/items", methods=["GET"])
        def items():
            status = request.args.get("status") or "pending"
            keyword = request.args.get("q") or request.args.get("keyword") or ""
            limit = _int(request.args.get("limit"), 300)
            offset = _int(request.args.get("offset"), 0)
            rows = self.store.list_items(status, keyword, limit, offset)
            out = []
            for r in rows:
                try:
                    out.append(self._item_public(r, detail=False))
                except Exception:
                    out.append(dict(r, status_text=STATUS_TEXT.get(r.get("status"), "")))
            return _ok({"items": out, "counts": self.store.counts()})

        @bp.route("/api/resume/items/<int:iid>", methods=["GET"])
        def item_detail(iid):
            item = self.store.get_item(iid)
            if not item:
                return _fail("记录不存在", 404)
            return _ok(self._item_public(item, detail=True))

        @bp.route("/api/resume/items/<int:iid>/analyze", methods=["POST"])
        def item_analyze(iid):
            bad = self.require_token()
            if bad:
                return bad
            item = self.store.get_item(iid)
            if not item:
                return _fail("记录不存在", 404)
            d = request.get_json(force=True) or {}
            path = item.get("stored_path") or item.get("original_path")
            if not path or not os.path.isfile(path):
                return _fail("文件不存在，无法识别")
            try:
                res = parse_resume_file(self.cfg(), path, item.get("original_name") or "",
                                        self.jobs(), use_ai=str(d.get("use_ai", "1")) != "0")
                old = self.store.parsed(item)
                fields = merge_fields(old, res.get("fields") or {}, overwrite=False)
                self.store.set_parsed(iid, fields, res.get("mode") or "")
                return _ok(self._item_public(self.store.get_item(iid), detail=True))
            except Exception as e:
                return _fail(e)

        @bp.route("/api/resume/items/<int:iid>/archive", methods=["POST"])
        def item_archive(iid):
            bad = self.require_token()
            if bad:
                return bad
            item = self.store.get_item(iid)
            if not item:
                return _fail("记录不存在", 404)
            try:
                public, meta = self._do_archive(item, request.get_json(force=True) or {})
                return _ok({"item": public, "import": meta})
            except Exception as e:
                return _fail(e)

        @bp.route("/api/resume/items/<int:iid>/import", methods=["POST"])
        def item_import(iid):
            bad = self.require_token()
            if bad:
                return bad
            item = self.store.get_item(iid)
            if not item:
                return _fail("记录不存在", 404)
            try:
                cid, meta = self._do_import(item, self.store.parsed(item), request.get_json(force=True) or {})
                return _ok({"candidate_id": cid, "meta": meta,
                            "item": self._item_public(self.store.get_item(iid), detail=True)})
            except Exception as e:
                return _fail(e)

        @bp.route("/api/resume/items/<int:iid>/ignore", methods=["POST"])
        def item_ignore(iid):
            bad = self.require_token()
            if bad:
                return bad
            item = self.store.get_item(iid)
            if not item:
                return _fail("记录不存在", 404)
            self.store.update_item(iid, {"status": "ignored",
                                         "error": (request.get_json(force=True) or {}).get("reason") or ""})
            return _ok(self.store.get_item(iid))

        @bp.route("/api/resume/items/<int:iid>/open", methods=["POST"])
        def item_open(iid):
            bad = self.require_token()
            if bad:
                return bad
            item = self.store.get_item(iid)
            if not item:
                return _fail("记录不存在", 404)
            p = item.get("stored_path") or item.get("original_path")
            if not p or not os.path.isfile(p):
                return _fail("文件不存在")
            try:
                os.startfile(p)  # noqa: S606 - 本机工具，按用户点击打开
            except Exception as e:
                return _fail("打开失败：%s" % e)
            return _ok({"path": p})

        @bp.route("/api/resume/items/<int:iid>/reveal", methods=["POST"])
        def item_reveal(iid):
            bad = self.require_token()
            if bad:
                return bad
            item = self.store.get_item(iid)
            if not item:
                return _fail("记录不存在", 404)
            p = item.get("stored_path") or item.get("original_path")
            if not p or not os.path.isfile(p):
                return _fail("文件不存在")
            try:
                subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
            except Exception as e:
                return _fail("定位失败：%s" % e)
            return _ok({"path": p})

        @bp.route("/api/resume/candidate/<int:cid>", methods=["GET"])
        def candidate_resumes(cid):
            return _ok(self.store.items_for_candidate(cid))

        @bp.route("/api/resume/upload", methods=["POST"])
        def upload():
            bad = self.require_token()
            if bad:
                return bad
            if not self.enabled():
                return _fail("简历归档总开关已关闭", 409)
            f = request.files.get("file")
            if not f or not f.filename:
                return _fail("未收到文件")
            ext = os.path.splitext(f.filename)[1].lower()
            if ext not in self.allowed_exts():
                return _fail("不支持的简历格式：%s" % ext)
            safe = sanitize_component(os.path.splitext(os.path.basename(f.filename))[0], 80)
            tmp = os.path.join(self.upload_dir, "resume_%s_%s%s" % (
                datetime.now().strftime("%Y%m%d%H%M%S"), uuid.uuid4().hex[:6], ext))
            f.save(tmp)
            try:
                item, state = self._create_item(
                    tmp, source="手动上传", url="", title="手动选择/拖入",
                    download_id="upload-%s" % uuid.uuid4().hex,
                    rule_id=request.form.get("rule_id") or None)
                # 手动上传使用原始文件名，不用临时文件名
                parsed = self.store.parsed(item)
                parsed["_upload_name"] = safe + ext
                if not parsed.get("name"):
                    parsed["name"] = parse_filename(safe + ext, self.jobs()).get("name", "")
                self.store.update_item(item["id"], {
                    "original_name": safe + ext,
                    "parsed_json": json.dumps(parsed, ensure_ascii=False),
                })
                item = self.store.get_item(item["id"])
                return _ok({"item": self._item_public(item, detail=True), "state": state})
            except Exception as e:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                return _fail(e)

        @bp.route("/api/resume/scan", methods=["POST"])
        def scan():
            bad = self.require_token()
            if bad:
                return bad
            d = request.get_json(force=True) or {}
            try:
                folder, files = self._scan_files(d.get("folder"), d.get("days") or 0,
                                                 bool(d.get("recursive")), _int(d.get("limit"), 500))
            except Exception as e:
                return _fail(e)
            items = []
            for p in files:
                try:
                    parsed = parse_filename(os.path.basename(p), self.jobs())
                    rule = self._match_rule("", "", os.path.basename(p), parsed)
                    old = self.store.find_by_original(p)
                    items.append({
                        "path": p, "name": os.path.basename(p),
                        "size": os.path.getsize(p),
                        "size_text": human_size(os.path.getsize(p)),
                        "mtime": datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M"),
                        "parsed_name": parsed.get("name") or "",
                        "parsed_job": parsed.get("intended_job") or "",
                        "rule_id": (rule or {}).get("id"),
                        "rule_name": (rule or {}).get("name") or "",
                        "already": bool(old),
                    })
                except Exception:
                    continue
            return _ok({"folder": folder, "items": items,
                        "count": len(items), "skipped": max(0, len(files) - len(items))})

        @bp.route("/api/resume/scan/archive", methods=["POST"])
        def scan_archive():
            bad = self.require_token()
            if bad:
                return bad
            d = request.get_json(force=True) or {}
            folder = d.get("folder") or ""
            paths = d.get("paths") or []
            if not isinstance(paths, list) or not paths:
                return _fail("请选择要归档的文件")
            rule_id = d.get("rule_id") or None
            do_import = _flag(d.get("import"), 0)
            duplicate = d.get("duplicate") or self.setting("resume_duplicate", "ask")
            results, errors = [], []
            for p in paths[:200]:
                try:
                    if folder and not is_subpath(p, folder):
                        raise ValueError("文件不在扫描目录内")
                    item, state = self._create_item(p, source="扫描导入", url="", title="扫描文件夹",
                                                    rule_id=rule_id)
                    public, meta = self._do_archive(item, {
                        "import": do_import, "duplicate": duplicate, "rule_id": rule_id,
                    })
                    results.append({"path": p, "item": public, "meta": meta})
                except Exception as e:
                    errors.append({"path": p, "error": str(e)})
            return _ok({"ok": len(results), "errors": errors, "items": results})

        @bp.route("/resume/confirm/<int:iid>")
        def confirm_page(iid):
            return send_from_directory(self.static_dir, "resume_confirm.html")

        if app is not None:
            app.register_blueprint(bp)
        return bp


def create_blueprint(db, cfg_getter, base_dir, static_dir, version):
    flow = ResumeFlow(db, cfg_getter, base_dir, static_dir, version)
    return flow.register()
