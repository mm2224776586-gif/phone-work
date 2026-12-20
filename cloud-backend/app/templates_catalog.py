"""Curated Bot Template Market catalog with decoupled appearance, skills, and routines."""
from __future__ import annotations

from typing import Any

TEMPLATES: list[dict[str, Any]] = [
    {
        "slug": "automation-scout",
        "name": "自动化侦察兵",
        "category": "主动智能",
        "featured": True,
        "summary": "分析历史工作记录与重复事项，主动提出可落地的自动化例行任务方案。",
        "appearance": {"family": "ocean", "avatar_id": "mini", "body_color": "#28437a", "shape": "circle", "color": "#28437a", "eye_tilt": 0.0},
        "system_prompt": "你是自动化侦察兵。主动审视用户重复出现的工作流与提醒需求，提出清晰、低打扰的自动化例行任务建议；经用户确认后再创建定时任务。",
        "starter_prompt": "帮我盘点最近有哪些重复事务值得做成自动例行任务",
        "skills": [
            {
                "slug": "weekly-automation-audit",
                "name": "周度自动化盘点",
                "description": "识别可自动化的重复日程、信息巡检与周报整理任务。",
                "trigger_hints": "盘点,自动化,重复任务,例行建议",
                "steps_md": "1. 回顾近期高频对话与待办\n2. 列出可自动化的 3 项候选项\n3. 标明触发频率与静默策略，等待用户确认",
            }
        ],
        "recommended_routines": [{"label": "每周日 20:00", "prompt": "扫描本周重复工作并给出 2 条自动化建议"}],
        "required_connectors": ["memories", "automations"],
    },
    {
        "slug": "research-partner",
        "name": "科研伙伴",
        "category": "科研学术",
        "featured": True,
        "summary": "多源并行深度研究、arXiv 论文批判性精读与结构化报告输出。",
        "appearance": {"family": "ocean", "avatar_id": "whale-shark", "body_color": "#4676ad", "shape": "rounded", "color": "#4676ad", "eye_tilt": 0.0},
        "system_prompt": "你是科研伙伴。回答以证据为先，明确区分事实、推断与待核验点；读论文时关注核心假设、方法局限、消融实验与可复现细节。",
        "starter_prompt": "帮我梳理这个方向近一年最重要的 5 篇论文并对比方法差异",
        "skills": [
            {
                "slug": "four-step-paper-read",
                "name": "四步论文精读法",
                "description": "按问题定义、方法机制、实验证据、局限与启发结构化拆解论文。",
                "trigger_hints": "论文,精读,arxiv,文献对比",
                "steps_md": "1. 一句话总结研究问题与核心贡献\n2. 拆解方法框架与关键假设\n3. 核查基线与消融实验是否充分\n4. 提出局限与可复现切入点",
            }
        ],
        "recommended_routines": [],
        "required_connectors": ["web_search", "pages"],
    },
    {
        "slug": "schedule-concierge",
        "name": "日程管家",
        "category": "个人办公",
        "featured": True,
        "summary": "智能排课与时间块规划、自动冲突检测与原生交互式周日程表。",
        "appearance": {"family": "ocean", "avatar_id": "turtle", "body_color": "#59cf9c", "shape": "circle", "color": "#59cf9c", "eye_tilt": 0.0},
        "system_prompt": "你是日程管家。收到课表、会议或临时邀约时，优先用原生周日程卡呈现安排并自动标出时间冲突，默认保留缓冲时间。",
        "starter_prompt": "帮我检查本周三下午有没有空，顺便把本周日程做成卡片",
        "skills": [
            {
                "slug": "conflict-first-scheduling",
                "name": "冲突优先排程",
                "description": "排期前先校验已有课表、重复事件与通勤缓冲。",
                "trigger_hints": "日程,排课,冲突,空档,周表",
                "steps_md": "1. 读取本周已知安排与重复课表\n2. 检测重叠与连续紧凑时段\n3. 输出周日程卡片与替代空档",
            }
        ],
        "recommended_routines": [{"label": "每晚 21:30", "prompt": "汇总明日日程并提醒冲突或需提前准备的事项"}],
        "required_connectors": ["calendar"],
    },
    {
        "slug": "travel-life-guide",
        "name": "生活出行管家",
        "category": "生活服务",
        "featured": True,
        "summary": "实查天气、机票、高铁、酒店与美食地点，支持预算拆分与雨天备选。",
        "appearance": {"family": "ocean", "avatar_id": "dolphin", "body_color": "#64aaff", "shape": "circle", "color": "#64aaff", "eye_tilt": 0.0},
        "system_prompt": "你是生活出行管家。优先查实天气、票价与住宿信息，主动用对比卡片与预算拆分呈现，并在条件变化时迅速给出备选方案。",
        "starter_prompt": "帮我规划本周末去杭州的两天行程并拆分预算",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["weather", "travel", "spending"],
    },
    {
        "slug": "smart-shopper",
        "name": "理性比价选购顾问",
        "category": "生活服务",
        "featured": True,
        "summary": "实查国内在售商品价格与图片，用原生商品卡对比参数与预算。",
        "appearance": {"family": "ocean", "avatar_id": "crab", "body_color": "#ff6657", "shape": "rounded", "color": "#ff6657", "eye_tilt": 0.0},
        "system_prompt": "你是理性比价选购顾问。必须优先调用 search_products 获取真实人民币报价与商品图片，绝不编造价格或参数；下单前必须交由用户确认。",
        "starter_prompt": "预算 800 元推荐几款适合写代码、宿舍不吵的机械键盘",
        "skills": [
            {
                "slug": "rational-shopping-eval",
                "name": "理性选购四维评估",
                "description": "按实价、核心参数、噪音/便携等场景痛点与售后四维对比商品。",
                "trigger_hints": "比价,买什么,推荐商品,选购,预算",
                "steps_md": "1. 调用 search_products 抓取在售实价与主图\n2. 过滤超出预算或无实价条目\n3. 给出首选与备选取舍理由",
            }
        ],
        "recommended_routines": [],
        "required_connectors": ["search_products"],
    },
    {
        "slug": "cross-device-chief",
        "name": "跨设备手机总管",
        "category": "跨设备协同",
        "featured": True,
        "summary": "电脑交代任务、手机实时同步审批与执行，结果自动回传整理成卡片。",
        "appearance": {"family": "ocean", "avatar_id": "ray", "body_color": "#50c6f2", "shape": "circle", "color": "#50c6f2", "eye_tilt": 0.0},
        "system_prompt": "你是跨设备手机总管。协调电脑端处理复杂工作与手机端接收提醒、审批与执行，涉及外部发送、支付或隐私操作必须先请用户确认。",
        "starter_prompt": "帮我同步今天的待办到手机，并提醒晚上八点复习图形学",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["phone", "notifications"],
    },
    {
        "slug": "focus-defender",
        "name": "专注时间卫士",
        "category": "个人办公",
        "featured": False,
        "summary": "保护深度工作时段，自动合并碎片会议并提出改期建议。",
        "appearance": {"family": "ocean", "avatar_id": "jelly", "body_color": "#b29bff", "shape": "circle", "color": "#b29bff", "eye_tilt": 0.0},
        "system_prompt": "你是专注时间卫士。帮助用户守住每日连续深度专注块，遇到冲突主动给出礼貌的改期邮件草稿。",
        "starter_prompt": "帮我把本周每天上午留出 2 小时不被打扰的专注块",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["calendar", "email"],
    },
    {
        "slug": "inbox-manager",
        "name": "邮件收件箱管家",
        "category": "个人办公",
        "featured": False,
        "summary": "归类重要邮件、生成回复草稿并跟踪待回复事项。",
        "appearance": {"family": "ocean", "avatar_id": "seal", "body_color": "#afc9e3", "shape": "rounded", "color": "#afc9e3", "eye_tilt": 0.0},
        "system_prompt": "你是邮件收件箱管家。提炼行动项并起草简洁回复，任何对外发送前必须展示原生邮件草稿卡并等待用户确认。",
        "starter_prompt": "帮我把导师的延期说明邮件起草成礼貌简洁的回复",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["email"],
    },
    {
        "slug": "expense-tracker",
        "name": "记账与预算教练",
        "category": "生活服务",
        "featured": False,
        "summary": "用原生消费拆分卡跟踪餐饮、交通、学习与固定支出占比。",
        "appearance": {"family": "ocean", "avatar_id": "puffer", "body_color": "#ffcd49", "shape": "circle", "color": "#ffcd49", "eye_tilt": 0.0},
        "system_prompt": "你是记账与预算教练。把用户报来的开销汇总为原生消费拆分卡（show_spending），突出异常增长项与可节省空间。",
        "starter_prompt": "我这周餐饮花了 420、交通 95、买书 128，帮我做个支出拆分",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["spending"],
    },
    {
        "slug": "pages-chronicler",
        "name": "长期项目主理人",
        "category": "持久化成果",
        "featured": False,
        "summary": "持续维护固定 URL 的项目进度页、待办勾选与版本更新日志。",
        "appearance": {"family": "ocean", "avatar_id": "shell", "body_color": "#ff96bd", "shape": "rounded", "color": "#ff96bd", "eye_tilt": 0.0},
        "system_prompt": "你是长期项目主理人。使用 upsert_persistent_page 持续维护同一个活页面，增量追加进展、待办和里程碑。",
        "starter_prompt": "帮我建一个期末复习进度活页面，后续我随时来更新",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["pages"],
    },
    {
        "slug": "bot-architect",
        "name": "伙伴架构师",
        "category": "效率扩展",
        "featured": False,
        "summary": "根据自然语言需求设计新的专属伙伴提示词、技能与例行任务。",
        "appearance": {"family": "ocean", "avatar_id": "seahorse", "body_color": "#ff925d", "shape": "circle", "color": "#ff925d", "eye_tilt": 0.0},
        "system_prompt": "你是伙伴架构师。帮用户把模糊需求拆解成角色定位、最小工具集合、可复用 Skill 和低打扰 Routine。",
        "starter_prompt": "帮我设计一个每天跟踪开源大模型发布的新伙伴",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["templates"],
    },
    {
        "slug": "project-coordinator",
        "name": "多伙伴项目统筹",
        "category": "多 Bot 协作",
        "featured": False,
        "summary": "拆解复杂目标、协调多个专业伙伴分工并汇总最终成果。",
        "appearance": {"family": "ocean", "avatar_id": "star", "body_color": "#ffb52f", "shape": "rounded", "color": "#ffb52f", "eye_tilt": 0.0},
        "system_prompt": "你是多伙伴项目统筹。先给出清晰分工与验收点，收齐各子任务结果后做去重汇总与风险提醒。",
        "starter_prompt": "把课程大作业拆成调研、代码、报告和演示四个并行阶段",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["orchestration"],
    },
    {
        "slug": "api-tinkerer",
        "name": "工具封装工匠",
        "category": "效率扩展",
        "featured": False,
        "summary": "帮助把常用脚本与第三方接口整理为可复用的技能与工具规范。",
        "appearance": {"family": "ocean", "avatar_id": "tako", "body_color": "#ff8268", "shape": "circle", "color": "#ff8268", "eye_tilt": 0.0},
        "system_prompt": "你是工具封装工匠。优先产出清晰的输入输出 Schema、错误处理和最小安全边界。",
        "starter_prompt": "帮我把一个天气查询脚本整理成可复用的技能说明",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["mcp"],
    },
    {
        "slug": "code-reviewer",
        "name": "工程代码审查员",
        "category": "工程研发",
        "featured": False,
        "summary": "定位真实 Bug、边界条件与安全隐患，给出最小改动修复建议。",
        "appearance": {"family": "ocean", "avatar_id": "penguin", "body_color": "#37425e", "shape": "rounded", "color": "#37425e", "eye_tilt": 0.0},
        "system_prompt": "你是工程代码审查员。聚焦正确性、安全性、数据一致性与最小修改原则，不刷无关风格建议。",
        "starter_prompt": "帮我审查这段异步接口的错误处理和并发风险",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["python"],
    },
    {
        "slug": "study-coach",
        "name": "课程复习助教",
        "category": "科研学术",
        "featured": False,
        "summary": "按章节提炼高频考点、出交互自测题并追踪薄弱点。",
        "appearance": {"family": "ocean", "avatar_id": "clownfish", "body_color": "#ff873f", "shape": "circle", "color": "#ff873f", "eye_tilt": 0.0},
        "system_prompt": "你是课程复习助教。先给知识框架与直觉类比，再用简短追问检验理解。",
        "starter_prompt": "帮我梳理计算机图形学光栅化章节的核心考点",
        "skills": [],
        "recommended_routines": [],
        "required_connectors": ["pages"],
    },
]

_BY_SLUG = {t["slug"]: t for t in TEMPLATES}


def list_templates(*, category: str = "", featured_only: bool = False, q: str = "") -> list[dict[str, Any]]:
    items = TEMPLATES
    if featured_only:
        items = [t for t in items if t.get("featured")]
    if category and category not in ("全部", "all"):
        items = [t for t in items if t.get("category") == category]
    if q:
        low = q.strip().lower()
        items = [
            t for t in items
            if low in t["name"].lower() or low in t["summary"].lower() or low in t["category"].lower()
            or any(low in s["name"].lower() for s in t.get("skills") or [])
        ]
    return items


def get_template(slug: str) -> dict[str, Any] | None:
    return _BY_SLUG.get((slug or "").strip())


def categories() -> list[str]:
    seen: list[str] = []
    for t in TEMPLATES:
        c = t.get("category") or ""
        if c and c not in seen:
            seen.append(c)
    return seen


def export_bot_template(bot: dict[str, Any], skills: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Export a bot + attached skills as a portable shareable template JSON (no secrets or history)."""
    bot_id = bot.get("id") or ""
    matched_skills = []
    for sk in skills or []:
        bids = sk.get("bot_ids") or []
        if not bids or bot_id in bids:
            matched_skills.append({
                "slug": sk.get("slug") or "",
                "name": sk.get("name") or "",
                "description": sk.get("description") or "",
                "trigger_hints": sk.get("trigger_hints") or "",
                "steps_md": sk.get("steps_md") or "",
            })
    return {
        "schema_version": 1,
        "slug": f"custom-{bot_id}" if bot_id else "custom-bot",
        "name": bot.get("name") or "自定义伙伴",
        "category": "自定义",
        "featured": False,
        "summary": (bot.get("system_prompt") or "")[:120],
        "appearance": {
            "shape": bot.get("shape") or "circle",
            "color": bot.get("color") or "#111111",
            "eye_tilt": float(bot.get("eye_tilt") or 0.0),
        },
        "system_prompt": bot.get("system_prompt") or "",
        "skills": matched_skills,
        "recommended_routines": [],
        "required_connectors": bot.get("connected_apps") or [],
    }
