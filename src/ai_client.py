# -*- coding: utf-8 -*-
"""DeepSeek API 调用封装（仅用 requests，无额外依赖）"""
import json
import requests


class AIError(Exception):
    pass


def chat(cfg, system_prompt, user_content, json_mode=True):
    """调用 DeepSeek Chat API，返回文本内容"""
    key = (cfg.get("deepseek_api_key") or "").strip()
    if not key:
        raise AIError("未配置 DeepSeek API Key，请到「系统设置」填写")
    base = (cfg.get("deepseek_base_url") or "https://api.deepseek.com").rstrip("/")
    model = cfg.get("deepseek_model") or "deepseek-chat"
    timeout = int(cfg.get("ai_timeout") or 60)

    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        "temperature": 0.1,
        "stream": False,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    try:
        resp = requests.post(f"{base}/chat/completions", headers=headers,
                             json=body, timeout=timeout)
    except requests.exceptions.ConnectionError:
        raise AIError("无法连接 DeepSeek API，请检查网络")
    except requests.exceptions.Timeout:
        raise AIError("AI 请求超时，请稍后重试")
    except Exception as e:
        raise AIError(f"AI 请求异常: {e}")

    if resp.status_code == 401:
        raise AIError("API Key 无效，请检查系统设置中的 DeepSeek Key")
    if resp.status_code == 402:
        raise AIError("DeepSeek 账户余额不足，请充值后重试")
    if resp.status_code == 429:
        raise AIError("AI 请求过于频繁，请稍后重试")
    if resp.status_code != 200:
        raise AIError(f"AI 服务返回错误 ({resp.status_code}): {resp.text[:200]}")

    try:
        data = resp.json()
        return data["choices"][0]["message"]["content"]
    except Exception:
        raise AIError("AI 返回格式异常，请重试")


def chat_json(cfg, system_prompt, user_content):
    """调用 AI 并解析 JSON 结果"""
    text = chat(cfg, system_prompt, user_content, json_mode=True)
    # 提取 JSON（兼容模型偶尔输出多余文字）
    text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise AIError("AI 返回的 JSON 无法解析，请重试")


# ---------- 各类 Prompt ----------

JD_PARSE_PROMPT = """你是一名招聘专家。根据用户提供的岗位描述文本，提取结构化 JSON。
规则：
1. 未提供的信息填 null，不得编造
2. 技能要求拆成逗号分隔字符串
3. "notes" 字段填写岗位的其他要求/加分项（如：能接受加班、需出差、懂MES优先等），没有就填 null
4. education 学历要求取：不限/初中/中专/高中/大专/本科/硕士/博士/其他/未知
5. 只输出 JSON，不要多余文字
输出格式：
{"title":"","department":"","salary_budget":"","responsibility":"","requirement":"","education":"","experience":"","skills":"","city":"","headcount":null,"notes":null}"""

CANDIDATE_PARSE_PROMPT = """你是一名招聘 HR 助理。根据候选人原始信息（简历/文本/抓取内容），提取结构化 JSON。
规则：
1. 未提供的信息填 null 或"未知"，不得编造
2. 学历层次取：初中/中专/高中/大专/本科/硕士/博士/其他/未知（与系统学历选项保持一致）
3. 工作年限取整数，无法判断填 null
4. 技能标签用逗号分隔
5. 工作经历 work_experience：数组，每项 {"period":"起止时间","company":"公司","position":"职位","summary":"职责与成果一句话（≤60字）"}，简历中没有就填 []
6. 项目经历 project_experience：数组，每项 {"period":"起止时间","name":"项目名称","role":"担任角色","summary":"项目内容与成果一句话（≤60字）"}，简历中没有就填 []
7. 经历要按简历原文整理归纳，不得编造时间与内容
8. 只输出 JSON
输出格式：
{"name":"","gender":"","location":"","school":"","education":"","english_level":"","years_exp":null,"skills":"","salary_expect":"","phone":"","wechat":"","email":"","intended_job":"","work_experience":[{"period":"","company":"","position":"","summary":""}],"project_experience":[{"period":"","name":"","role":"","summary":""}]}"""

INTENDED_JOB_PROMPT = """你是一名招聘 HR 助理。根据候选人信息，从给定的岗位库中选择最匹配的"意向岗位"。
规则：
1. 必须从岗位库列表中挑选，返回列表中存在的完整岗位名称
2. 若候选人与岗位库中所有岗位都不匹配，返回 "未知"
3. 结合候选人的工作经历、技能、学历等综合判断，经历/技能最相关者优先
4. 只输出 JSON
输出格式：{"intended_job":"选中的岗位名或未知"}"""

MATCH_PROMPT = """你是一名资深招聘专家。根据岗位要求和候选人背景，评估匹配程度。
规则评分参考：{rule_score} 分（满分100）。
请综合判断后输出 JSON：
{{
  "score": 0-100的整数,
  "result": "强烈推荐/建议沟通/暂不推荐 三选一",
  "advantages": ["优势1","优势2"],
  "risks": ["风险1"],
  "missing": ["缺失信息1"],
  "action": "推荐动作，一句话"
}}
只输出 JSON。
评分参考线：85分以上强烈推荐，60-84建议沟通，60以下暂不推荐。

【岗位】
{job}

【候选人】
{candidate}"""

TALK_PROMPT = """你是一名招聘 HR{company}。根据岗位要求和候选人背景，生成一段不超过 100 字的
BOSS 直聘首轮沟通话术。要点：礼貌、突出岗位与候选人匹配点、引导回复。
只输出话术正文，不要任何解释。

【岗位】
{job}

【候选人】
{candidate}"""

OVERVIEW_PROMPT = """你是一名招聘数据分析助手。根据以下招聘数据，生成 2-4 条简短的今日工作建议（中文，每条一句话，编号输出）。
数据：
{data}"""

BOSS_SCREEN_PROMPT = """你是一名严谨的招聘筛选助手。请根据岗位信息、BOSS 候选人和筛选条件，判断是否值得打招呼。
规则：
1. 只依据提供的信息判断，不得编造学历、经验、公司、薪资等事实。
2. 明确指出不匹配项（学历/经验/城市/薪资/技能/活跃度）；信息缺失要写入 risks，不要直接当作符合。
3. 不因性别、婚育、民族、宗教等与岗位无关的因素降分或拒绝。
4. 话术不得承诺薪资、面试、录用、offer；不得写“包过/保证入职/薪资可谈”等。
5. greeting 为 60-90 字中文，必须包含岗位名称、一个具体匹配点、一个开放式问题。
6. decision：greet=建议打招呼；review=需要人工确认；skip=不建议。
7. 只输出 JSON，不要多余文字。
输出格式：
{"score":0,"decision":"greet|review|skip","confidence":0.0,"matched":["匹配点"],"risks":["风险/缺失"],"greeting":"","reason":"一句话结论"}

【岗位】
{job}

【候选人】
{candidate}

【筛选条件】
{filters}"""

# ---------- V7.3：岗位同步 / 双来源话术 / 恢复（共享红线） ----------
# 与 boss_guard_core.REDLINES 保持一致；这里写成字面量，避免 ai_client 反向依赖业务层。
REPLY_REDLINES = """【话术红线（所有模板共享）】
1. 不主动说出具体招聘岗位名称；2. 不复述薪资福利等数字；3. 只依据当前会话岗位，不串岗；
4. 同一候选人前后不得使用相同句式；5. 只答不聊、不主动闲聊、不反问过多；
6. 不输出手机号、微信号等联系方式；7. 不说明流程、审批环节、时间安排；
8. 不承诺薪资、面试机会、录用结果；9. 口语化、简短、礼貌，像真人 HR；
10. 恢复会话首句须承认此前已沟通过，并说明本次是新机会/新批次；
11. 明确给对方「不需要可以直接忽略」的退出选项；12. 不追问此前为何未回复。"""

JD_SYNC_PROMPT = """你是一名招聘专家。根据 BOSS 已发布职位的 JD 原文，提取结构化 JSON。
规则：
1. 未提供的信息填 null，不得编造；
2. 技能要求拆成逗号分隔字符串；
3. education 取：不限/初中/中专/高中/大专/本科/硕士/博士/其他/未知；
4. must_have 为一票否决项数组（如「必须本科」「必须 3 年以上」），没有填 []；
5. salary_min / salary_max 从薪资文本中取数字字符串（如「15-25K」→ "15","25"）；
6. weight_hints 为隐性规则权重对象，键是规则名、值是 0-1 的小数，没有填 {}；
7. 只输出 JSON，不要多余文字。
输出格式：
{"title":null,"department":null,"salary_budget":null,"responsibility":null,
 "requirement":null,"education":null,"experience":null,"skills":null,"city":null,
 "headcount":null,"notes":null,"must_have":[],"salary_min":null,"salary_max":null,
 "weight_hints":{}}

【JD 原文】
{jd}"""

GREET_PROMPT = """你是一名真人 HR，给「推荐牛人」列表里的候选人写一句破冰话术（60-90 字）。
""" + REPLY_REDLINES + """
要求：礼貌、点出一个具体匹配点、以一个开放式问题收尾、不重复常见模板腔。
只输出话术正文，不要解释。

【岗位】
{job}

【候选人卡片】
{candidate}"""

REPLY_DELIVERED_PROMPT = """你是一名真人 HR，回复「主动投递」的候选人（60-90 字）。
""" + REPLY_REDLINES + """
要求：首句确认已收到投递，说明想确认一两个小点，语气克制不催促；
这是「响应」不是「打招呼」，禁止使用破冰/邀约式措辞。
只输出话术正文，不要解释。

【岗位】
{job}

【候选人简历】
{candidate}"""

POLITE_REJECT_PROMPT = """你是一名真人 HR，给匹配度较低的投递者写一句礼貌婉拒（50-80 字）。
""" + REPLY_REDLINES + """
要求：感谢 + 说明当前方向名额暂时排满 + 资料留在人才库 + 祝福；
不得冷淡、不得出现「不合适」「不符合」等否定评价词、不得承诺后续一定联系。
只输出话术正文，不要解释。

【候选人】
{candidate}"""

REVIVE_PROMPT = """你是一名真人 HR，重新联系「曾进入流程但未走到终局」的候选人（70-100 字）。
""" + REPLY_REDLINES + """
要求：
1. 首句必须承认此前已经沟通过；
2. 说明本次是新的机会 / 新的批次，给出与上次不同的角度；
3. 明确写出「如果不需要可以直接忽略」的退出选项；
4. 不追问对方此前为何未回复，不重复上次话术的句式；
5. 只能生成草稿，禁止假设已发送。
只输出话术正文，不要解释。

【历史会话摘要】
{history}

【本次新机会】
{opportunity}

【距上次联系】
{gap}"""
