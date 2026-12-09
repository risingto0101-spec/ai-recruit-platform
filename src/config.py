# -*- coding: utf-8 -*-
"""配置管理：读写 settings 表 + .env 文件"""
import os

DEFAULTS = {
    "deepseek_api_key": "",
    "deepseek_base_url": "https://api.deepseek.com",
    "deepseek_model": "deepseek-chat",
    "ai_enabled": "1",
    "ai_timeout": "60",
    "threshold_strong": "85",
    "threshold_normal": "60",
    "company_name": "",
    # V7：录用流程 / 信息自动填写程序
    "offer_exe_path": "",
    "offer_output_dir": "",
    # V7.3：顶部导航隐藏页（逗号分隔的 data-page）
    "hidden_nav_pages": "",
    # V7.4：简历归档 / 下载监听
    "resume_enabled": "1",
    "resume_confirm": "1",
    "resume_auto_import": "0",
    "resume_duplicate": "ask",
    "resume_collision": "rename",
    "resume_allowed_ext": ".pdf,.docx,.doc,.txt,.md,.rtf",
    "resume_min_kb": "20",
    "resume_ignore_keywords": "模板,样例,说明",
    "resume_move": "1",
    "resume_scan_depth": "1",
    "resume_import_status": "待联系",
}


def load_env_file(env_path):
    """从 .env 文件读取配置（如果存在）"""
    cfg = {}
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                cfg[k.strip().lower()] = v.strip()
    return cfg


def get_all_settings(db, env_path=None):
    """合并：默认值 < .env 文件 < 数据库 settings 表"""
    result = dict(DEFAULTS)
    if env_path:
        env = load_env_file(env_path)
        # .env 的键映射到内部键
        mapping = {
            "deepseek_api_key": "deepseek_api_key",
            "deepseek_base_url": "deepseek_base_url",
            "deepseek_model": "deepseek_model",
            "company_name": "company_name",
        }
        for ek, ik in mapping.items():
            if env.get(ek):
                result[ik] = env[ek]
    rows = db.get_settings()
    for k, v in rows.items():
        if v is not None and v != "":
            result[k] = v
    return result
