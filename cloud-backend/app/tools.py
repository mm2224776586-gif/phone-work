"""Complete 4-tier Phone Bot Cloud Computer Tool Suite.

Execution priority (speed + reliability):
  L1 Native Tools: PDF/DOCX/XLSX/TXT reading & writing, workspace files, artifact delivery,
                   long-term memory, IMAP/SMTP email (configurable approval).
  L2 Sandbox Compute: Python data/chart execution & SRT-sandboxed Shell (mandatory approval gate).
  L3 Structured Browser: Persistent Chromium via CoordinatedBrowserHandoff (DOM first, vision fallback,
                         explicit human takeover request for login/2FA/CAPTCHA/payment).
  L4 Phone Bridge: Bidirectional Cloud -> Android APK bridge (add calendar, set alarm, run phone task).
"""
from __future__ import annotations

import ast
import asyncio
from .codeact_bridge import read_bridge
from .orchestration import save_plan, search_tools
import hashlib
import time
import imaplib
import json
import mimetypes
import os
import platform
import re
import shutil
import smtplib
import subprocess
import signal
import tempfile
import sys
from email.header import decode_header
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Awaitable, Callable

from .browser_handoff import PersistentCloudBrowser
from .config import CloudSettings
from .workspace import excerpt, workspace_path
from .browser_handoff import BrowserStalePlanError
from .db import Database, short_id
from .skills_manager import SkillsManager
from .routines import AutomationCreateReq, routine_fields
from .desktop_control import DesktopController


class ApprovalRequired(Exception):
    """Raised by sensitive tools before any side effect occurs."""

    def __init__(self, kind: str, title: str, description: str, meta: str, args: dict[str, Any]):
        super().__init__(title)
        self.kind = kind
        self.title = title
        self.description = description
        self.meta = meta
        self.payload = args


class TakeoverRequired(Exception):
    """Raised when the browser hits login, 2FA, CAPTCHA, or payment requiring human takeover."""

    def __init__(self, reason: str, message: str, url: str = ""):
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.url = url


class SecureCredentialRequired(Exception):
    """Raised when the user should enter/save a site password in the encrypted Secure Store sheet."""

    def __init__(self, site_url: str, message: str, account_hint: str = "", purpose: str = "login"):
        super().__init__(message)
        self.site_url = site_url
        self.message = message
        self.account_hint = account_hint
        self.purpose = purpose


# Fixed OpenAI Function-Calling Tool Schema (static across turns for KV-cache efficiency!)
CLOUD_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_workspace",
            "description": "列出云电脑工作区中的文件与目录（含用户上传的文件和历史产物）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "subdir": {"type": "string", "description": "相对工作区的子目录，留空列根目录"}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_document",
            "description": "读取云电脑中的 PDF、Word(DOCX)、Excel(XLSX)、CSV、Markdown、TXT 或 JSON 文件正文与表格。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对工作区路径，或上传文件的 artifact_id / 文件名"}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_document",
            "description": "在云电脑工作区保存文本/Markdown/CSV/JSON/HTML/ICS 文件，并自动登记为可下载交付产物推送给手机。",
            "parameters": {
                "type": "object",
                "properties": {
                    "previous_artifact_id": {"type":"string","description":"改稿时提供上版文件 ID，输出必须另存"},
                    "filename": {"type": "string", "description": "保存的文件名（如 准备清单.md、邮件草稿.txt、日程.ics）"},
                    "content": {"type": "string", "description": "完整文件内容"},
                    "subdir": {"type": "string", "description": "可选子目录，如 artifacts 或 projects/default"},
                    "share_to_chat": {"type": "boolean", "description": "是否立即作为成果卡片发回聊天（默认 true）"},
                },
                "required": ["filename", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "share_file",
            "description": "把云电脑工作区里已生成的文件（如 Python 画出的 PNG 图表、Excel、ZIP、Word）作为成果卡片交付给用户预览与下载。",
            "parameters": {
                "type": "object",
                "properties": {
                    "previous_artifact_id": {"type":"string","description":"改稿时提供上版文件 ID，输出必须另存"},
                    "path": {"type": "string", "description": "工作区相对路径，如 artifacts/budget_chart.png"}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_python",
            "description": "在本轮独立目录中运行 Python。输入 gb.resolve(path)，输出 gb.ARTIFACTS，批量只读用 gb.search、gb.fetch、gb.read_doc、gb.mcp(server,tool,**kwargs)（适合数据分析、生成 Excel/Word/PDF、用 matplotlib 绘制中文图表 PNG、打包 ZIP）。生成的图片或文件请再调用 share_file 交付给用户。",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "完整代码。当前目录为本任务独立目录，可写 artifacts/。用 os.environ[\u0027GROKBOT_WORKSPACE\u0027] 访问工作区已有文件。报错时根据 traceback 修正后重试一次。"},
                    "purpose": {"type": "string", "description": "用一句简洁中文说明脚本要做什么"},
                    "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 120, "default": 60},
                },
                "required": ["code", "purpose"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "在受控沙盒中执行 Shell 命令（默认需用户审批卡片批准后才会真实执行）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的命令"},
                    "purpose": {"type": "string", "description": "用中文向用户清晰解释该命令的目的与产物"},
                },
                "required": ["command", "purpose"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_navigate",
            "description": "在云电脑持久 Chromium 浏览器中打开指定网址（保留登录态 Cookies）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "完整网址，如 https://docs.grok.com/grok-bot"}
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_read_page",
            "description": "读取云电脑浏览器当前页面的文字正文以及可交互元素列表（含坐标与标签）。优先用它代替盲目截图。",
            "parameters": {
                "type": "object",
                "properties": {
                    "max_chars": {"type": "integer", "description": "最多返回正文字符数，默认 6000"}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_click",
            "description": "优先使用最新页面的 element_id 点击，或传精确按钮文字。发出后检查 receipt_status，禁止重复提交。",
            "parameters": {
                "type": "object",
                "properties": {
                    "element_id":{"type":"integer","description":"当前页面编号"},
                    "selector": {"type": "string", "description": "按钮可见文字（如 '写信'、'发送'）或标准 CSS 选择器"},
                    "x": {"type": "integer", "description": "没有元素编号时使用的像素 X 坐标"},
                    "y": {"type": "integer", "description": "没有元素编号时使用的像素 Y 坐标"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_type",
            "description": "点击聚焦并在浏览器输入框或富文本编辑器（含 iframe 内）中输入文字，可选 submit=true 按回车提交。",
            "parameters": {
                "type": "object",
                "properties": {
                    "element_id":{"type":"integer"},
                    "text": {"type": "string", "description": "要输入的文字"},
                    "selector": {"type": "string", "description": "可选输入框标签文字或 CSS 选择器"},
                    "x": {"type": "integer", "description": "推荐：先点击聚焦的输入框像素 X 坐标"},
                    "y": {"type": "integer", "description": "推荐：先点击聚焦的输入框像素 Y 坐标"},
                    "submit": {"type": "boolean", "description": "输入后是否回车提交"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_scroll",
            "description": "上下滚动浏览器页面。",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": ["down", "up"]},
                    "amount": {"type": "integer", "description": "像素距离，默认 600"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_screenshot",
            "description": "截取云电脑浏览器当前画面（用于视觉核对或作为证据保存到聊天中）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "annotate":{"type":"boolean","description":"红框编号，默认开启"},
                    "save_as": {"type": "string", "description": "可选，将截图另存为工作区图片并交付，如 page_capture.jpg"}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_request_takeover",
            "description": "当云电脑浏览器遇到登录墙、短信/图形验证码、2FA 或付款确认时，暂停任务并邀请用户在手机上直接接管屏幕操作，完成后交还继续。",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "enum": ["login", "captcha", "payment", "user_decision"]},
                    "message": {"type": "string", "description": "向用户清晰说明停在哪个页面、需要他完成什么操作"},
                },
                "required": ["reason", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_auto_task",
            "description": "调用专业 browser-use 视觉网页引擎在共享持久化云浏览器中自主完成复杂多步网页任务（如登录态邮件发送、复杂表单、电商比价、多标签页采集）。共享已有登录态；遇登录墙或验证码会自动交还手机端接管。",
            "parameters": {
                "type": "object",
                "properties": {
                    "use_vision":{"type":"boolean"},
                    "goal": {"type": "string", "description": "清晰具体的网页操作目标，如：在已打开的QQ邮箱里点击写信，给demo@example.com发送主题为问候、正文为你好你好的邮件并确认已发送"},
                    "start_url": {"type": "string", "description": "可选起始网址（若当前浏览器已经停在目标网站或已登录页面，请务必留空，不要重新跳回登录页！）"},
                    "max_steps": {"type": "integer", "description": "最大操作步数，默认 10，最高 18"},
                },
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_save",
            "description": "记住用户的长期偏好、重要约定或项目规则（跨天、跨对话持续生效）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "description": "简洁清晰的记忆条目，如：用户偏好上午航班且报告默认用三段式中文"},
                    "scope": {"type": "string", "enum": ["global", "bot"], "description": "默认 global"},
                },
                "required": ["fact"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_forget",
            "description": "仅遗忘当前 Bot 最匹配的一条记忆。全局记忆请在设置中指定删除。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "要忘掉的记忆关键词"}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "email_list",
            "description": "读取用户已授权邮箱中最近的邮件主题与摘要（只读，不发信）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "读取最近几封，默认 5"},
                    "unread_only": {"type": "boolean", "description": "用户要求未读邮件时设为 true，只读且不标记已读"}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "email_send",
            "description": "准备完整邮件，用户逐版确认后才发送。只需文档请用 save_document。",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "收件人邮箱，多个用逗号分隔"},
                    "cc": {"type": "string", "description": "抄送邮箱"},
                    "attachment_paths": {"type": "array", "items": {"type": "string"}},
                    "subject": {"type": "string", "description": "邮件主题"},
                    "body": {"type": "string", "description": "邮件正文"},
                    "attachment_path": {"type": "string", "description": "可选工作区附件相对路径"},
                },
                "required": ["to", "subject", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "phone_bridge",
            "description": "云端反向调用用户 Android 手机上的本机能力（例如将核对好的日程直接写入手机日历、定闹钟或执行本机 L0/L2 指令；写操作前会弹确认卡）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command_text": {"type": "string", "description": "发给手机端 Mobile-Use 引擎的自然语言指令，如：明天上午10点提醒我开项目评审会"},
                    "reason": {"type": "string", "description": "向用户说明为什么要在手机上执行此操作"},
                },
                "required": ["command_text", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pc_search_files",
            "description": "搜索用户已连接的个人 Windows 电脑本地授权目录（仅限「桌面 desktop」和「文档 documents」）中的文件。支持按文件名关键词、目录或扩展名检索；query 为空时按修改时间列出最近文件。查找或发送电脑本地文件前必须先调用此工具确认准确路径。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "文件名关键词（可留空查看最近修改的文件），如：软创赛、实验报告、答辩"},
                    "folder": {"type": "string", "enum": ["", "desktop", "documents"], "description": "可选限定目录：desktop（桌面）、documents（文档），留空同时查两个目录"},
                    "ext": {"type": "string", "description": "可选扩展名过滤（不含点），如：pdf、pptx、docx、xlsx、png"},
                    "limit": {"type": "integer", "description": "最多返回条数（1-20，默认 12）"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pc_fetch_file",
            "description": "从用户已连接的个人 Windows 电脑本地授权目录（桌面/文档）把指定文件传到云端工作区并直接作为聊天附件卡片发送给用户（手机端和电脑端均可直接点击预览、下载或继续加工）。必须使用 pc_search_files 返回的真实 root 和 rel_path。",
            "parameters": {
                "type": "object",
                "properties": {
                    "root": {"type": "string", "enum": ["desktop", "documents"], "description": "授权根目录：desktop（桌面）或 documents（文档）"},
                    "rel_path": {"type": "string", "description": "由 pc_search_files 返回的相对路径"},
                    "reason": {"type": "string", "description": "简短说明用途，如：将桌面文件发送到手机"},
                },
                "required": ["root", "rel_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_image_to_chat",
            "description": "把图片立即发送到用户的手机聊天气泡中预览和保存（支持直接截当前独立云浏览器画面，或工作区已有图片路径；遇到登录二维码或生成图表时强烈推荐调用它发给用户！）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {"type": "string", "description": "'browser'（截取当前独立云浏览器画面），或工作区图片路径（如 artifacts/chart.png）"},
                    "caption": {"type": "string", "description": "图片简短说明，如：QQ邮箱扫码登录页面"},
                    "filename": {"type": "string", "description": "可选保存文件名，如 qq_login_qr.jpg"},
                },
                "required": ["source"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_capture_qr",
            "description": "自动识别当前云浏览器页面（含嵌套/跨源 iframe）中的登录二维码，精准裁切、高清放大并加白边后【立即发送】到用户手机聊天气泡供长按保存扫码。遇到任何扫码登录页或用户要求截二维码时首选此工具！",
            "parameters": {
                "type": "object",
                "properties": {
                    "caption": {"type": "string", "description": "图片简短说明，如：QQ邮箱登录二维码（点击保存相册即可扫码）"},
                    "filename": {"type": "string", "description": "可选保存文件名，如 qqmail_qr.png"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "vault_list_logins",
            "description": "查询用户安全密码箱（Vault）中已保存的网站登录条目（只返回条目 ID、名称、适用域名和账号，绝对不返回密码明文）。遇到登录页时务必先调用它检查是否已有已保存密码。",
            "parameters": {
                "type": "object",
                "properties": {
                    "domain": {"type": "string", "description": "可选，当前网站域名或完整 URL（如 mail.qq.com），用于优先匹配"}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_fill_credential",
            "description": "使用用户密码箱（Vault）中加密保存的网站账号密码，由后端在内存中直接盲填进当前云电脑浏览器页面的账号框与密码框（支持跨源 iframe，且自动切换二维码页到密码登录页）。密码全程不可见、不进聊天记录、不暴露给 AI！",
            "parameters": {
                "type": "object",
                "properties": {
                    "vault_id_or_name": {"type": "string", "description": "vault_list_logins 返回的条目 id 或名称"},
                    "submit": {"type": "boolean", "description": "填完后是否自动点击登录按钮（默认 true）"},
                    "username_selector": {"type": "string", "description": "可选自定义账号输入框 CSS 选择器"},
                    "password_selector": {"type": "string", "description": "可选自定义密码输入框 CSS 选择器"},
                },
                "required": ["vault_id_or_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_secure_credential",
            "description": "在聊天里向用户发送一张「安全凭证存储库（Secure Store）」加密输密卡片。当需要用户输入/设置网站账号密码且密码箱尚未保存时调用！用户点开弹窗输入密码后，密码直接加密保存并由后端盲填到网页，AI 和聊天记录全程不可见，提交后任务会自动继续。",
            "parameters": {
                "type": "object",
                "properties": {
                    "site_url": {"type": "string", "description": "当前网站地址或域名（如 https://mail.qq.com）"},
                    "account_hint": {"type": "string", "description": "可选，预填给用户的账号或邮箱"},
                    "message": {"type": "string", "description": "告诉用户在下面这张安全卡片里输入密码，密码直接进加密存储我看不到，提交后会自动继续"},
                    "purpose": {"type": "string", "enum": ["login", "signup", "password_only"], "description": "默认 login"},
                },
                "required": ["message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "done",
            "description": "当用户目标已经全部实际完成并核对无误后调用，用自然、简洁的中文向用户汇报成果。",
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "最终汇报正文（直接给用户看，清晰自然，不要暴露内部 JSON）"},
                    "digest": {"type": "string", "description": "可选，仅用于定时盯盘任务的关键状态指纹，用于判断下次是否有重要变化"},
                },
                "required": ["message"],
            },
        },
    },
]


def _function(name: str, description: str, properties: dict, required: list[str]):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": required,
    }}}


BROWSER_ACTIONS = {
    "browser_press_key": ("发送 Enter、Tab、Space、ArrowDown、Control+a 等按键",
                          {"key":{"type":"string"},"modifiers":{"type":"array","items":{"type":"string"}}},["key"]),
    "browser_select_option": ("下拉框按值或文字选项，传 CSS 或编号",
        {"selector_or_id":{"type":"string"},"value":{"type":"string"}},["selector_or_id","value"]),
    "browser_upload_file": ("将用户指定的工作区文件填入网页上传框，传 CSS、编号或空串定位唯一上传框",
        {"selector_or_id":{"type":"string"},"workspace_path":{"type":"string"}},["selector_or_id","workspace_path"]),
    "browser_wait": ("等待页面稳定、文本、CSS 或秒数",
        {"mode":{"type":"string","enum":["network_idle","text","selector","seconds"]},
         "value":{"type":"string"},"timeout_sec":{"type":"number"}},["mode"]),
    "browser_tabs": ("查看、切换或关闭当前 Bot 的标签页",
        {"action":{"type":"string","enum":["list","switch","close"]},"target_id":{"type":"string"}},["action"]),
    "browser_extract": ("抽取表格、链接、页面已加载的 JSON。eval_readonly 仅支持 document.title、document.body.innerText、document.querySelector('CSS').textContent 等简单表达式。表单字段、编辑器内容用 browser_read_page 的 elements 和 value。",
        {"mode":{"type":"string","enum":["tables","links","json_apis","eval_readonly"]},
         "expression":{"type":"string"}},["mode"]),
}
CLOUD_TOOLS_SCHEMA.extend(_function(name,*spec) for name,spec in BROWSER_ACTIONS.items())
CLOUD_TOOLS_SCHEMA.extend([
    _function("plan_update", "创建或更新任务清单和交付物。复杂任务首轮先规划，节点完成后提交完整清单。",
              {"goal":{"type":"string"}, "deliverables":{"type":"array","items":{"type":"string"}},
               "steps":{"type":"array","items":{"type":"object","properties":{
                   "id":{"type":"string"},"title":{"type":"string"},"note":{"type":"string"},
                   "status":{"type":"string","enum":["pending","in_progress","blocked","done"]}},
                   "required":["id","title","status"]}}}, ["steps"]),
    _function("tool_search", "按能力、名称或用途查找并解锁本次任务的工具。",
              {"query":{"type":"string"}}, ["query"]),
    _function("pdf_process", "merge 合并多份 PDF。单份 PDF 倒序、抽页合成一份请用 reorder 并按顺序给 pages。split 逐页分别交付，images 逐页转 PNG。",
              {"mode": {"type": "string", "enum": ["merge", "split", "images", "reorder"]},
               "paths": {"type": "array", "items": {"type": "string"}, "description": "文件 ID 或工作区路径"},
               "pages": {"type": "array", "items": {"type": "integer"}, "description": "页码从 1 开始，默认全部"}},
              ["mode", "paths"]),
    _function("excel_validate", "检查 Excel 公式、引用、表头和行宽。静态校验，不重算公式。",
              {"path": {"type": "string", "description": "xlsx 或 xlsm 的文件 ID 或路径"}}, ["path"]),
    _function("table_to_png", "将 Excel、CSV、TSV 或含表头的二维数组转成高清中文表格图片，自动排版并直接交付。",
              {"path": {"type": "string"}, "sheet": {"type": "string"}, "title": {"type": "string"},
               "rows": {"type": "array", "items": {"type": "array", "items": {}}},
               "previous_artifact_id": {"type": "string", "description": "同一图片改稿的上版 ID"}}, []),
    {"type": "function", "function": {
        "name": "routine_propose",
        "description": "用户要求定时、重复执行或监听变动时调用。改已有任务需提供 automation_id。只在用户确认后生效。",
        "parameters": {"type": "object", "required": ["title", "prompt"], "properties": {
            "title": {"type": "string"}, "prompt": {"type": "string", "description": "每轮具体要做什么"},
            "automation_id": {"type": "string"}, "bot_id": {"type": "string"},
            "schedule_label": {"type": "string", "description": "如每40分钟、每天08:30，或五段 cron"},
            "trigger_type": {"type": "string", "enum": ["schedule","webpage_watcher","email_watcher","webhook"]},
            "notify_mode": {"type": "string", "enum": ["always","on_change"]},
            "trigger_config": {"type":"object","properties":{
                "url":{"type":"string"},"keyword":{"type":"string"},"poll_minutes":{"type":"integer"},
                "from_contains":{"type":"string"},"subject_contains":{"type":"string"}}}
        }},
    }},
    _function("skill_list", "查看当前机器人已启用的技能和触发条件。", {}, []),
    _function("skill_get", "按名称或 slug 加载完整技能步骤，确认适用后按步骤执行。",
              {"name_or_slug": {"type": "string"}, "parameters":{"type":"object"}}, ["name_or_slug"]),
    _function("skill_save", "用户要求保存流程时，把已验证的流程保存为 Markdown 技能。所有私密输入用占位符。",
              {"name": {"type": "string"}, "description": {"type": "string"},
               "trigger_hints": {"type": "string"}, "steps_md": {"type": "string"},
               "bot_scope": {"type": "string", "enum": ["current", "all"]}}, ["name", "steps_md"]),
    _function("list_team_bots", "查看可协作的机器人名称、编号和状态。", {}, []),
    _function("delegate_to_bot", "委派独立子任务并等待结果，子机器人不可再次委派。",
              {"bot_name_or_id": {"type": "string"}, "task": {"type": "string"},
               "attachment_paths": {"type": "array", "items": {"type": "string"}}}, ["bot_name_or_id", "task"]),
    _function("search_products",
              "实时检索国内在售商品的真实人民币价格、实拍商品图和店铺链接，并自动渲染原生商品横滑卡片。适合买键盘、耳机、数码、图书或比价推荐，不要编造价格。",
              {"query": {"type": "string", "description": "简短商品关键词，如：机械键盘、降噪耳机"},
               "max_price": {"type": "number", "description": "可选最高预算（元）"},
               "min_price": {"type": "number", "description": "可选最低价格（元）"},
               "limit": {"type": "integer", "description": "返回数量（1–8，默认 5）"}},
              ["query"]),
    _function("show_spending",
              "在对话中渲染原生消费与预算拆分卡片（带占比环形图和分类金额明细）。适合旅行预算、月度开支、账单统计。",
              {"title": {"type": "string", "description": "卡片标题，如：上海周末游预算拆分"},
               "currency": {"type": "string", "description": "币种，默认 CNY"},
               "date_from": {"type": "string", "description": "可选开始日期 YYYY-MM-DD"},
               "date_to": {"type": "string", "description": "可选结束日期 YYYY-MM-DD"},
               "pending_amount": {"type": "number", "description": "可选待确认金额"},
               "categories": {"type": "array", "minItems": 1, "maxItems": 12, "items": {
                   "type": "object", "required": ["category", "amount"],
                   "properties": {
                       "category": {"type": "string", "description": "分类：餐饮/交通/住宿/购物/娱乐/旅行/订阅/医疗/其他"},
                       "amount": {"type": "number", "description": "金额（大于 0）"}}}}},
              ["categories"]),
    _function("show_weekly_schedule",
              "在对话中直接展示原生交互式周日程表/课表卡片（自动按周一到周日分栏、自动检测时间冲突并标红、统计总时长、支持切换星期与一键引用）。适合任何课表、周计划、复习排期或日程调整需求；不要只吐纯文字或 HTML 文件。",
              {"title": {"type": "string", "description": "日程表标题，如：本周学习与课程表"},
               "subtitle": {"type": "string", "description": "可选副标题或变更说明"},
               "blocks": {"type": "array", "minItems": 1, "maxItems": 60, "items": {
                   "type": "object", "required": ["day", "start", "end", "title"],
                   "properties": {
                       "day": {"type": "string", "description": "周一 / 周二 / 周三 / 周四 / 周五 / 周六 / 周日"},
                       "start": {"type": "string", "description": "开始时间 HH:MM"},
                       "end": {"type": "string", "description": "结束时间 HH:MM"},
                       "title": {"type": "string", "description": "事项或课程名称"},
                       "category": {"type": "string", "description": "可选分类：课程/科研/会议/学习/休息/出行"},
                       "note": {"type": "string", "description": "可选地点或备注"}}}}},
              ["title", "blocks"]),
    _function("compare_options",
              "在对话中展示交互式多维对比决策卡（自动识别同单位数值并支持柱状/折线/表格切换与选中引用）。适合在 2–6 个商品、方案、酒店或行程间做横向对比；不要编造价格或评分，展示后直接给出简明推荐即可。",
              {"title": {"type": "string", "description": "对比卡片标题，如：降噪耳机通勤方案对比"},
               "criteria": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 6,
                            "description": "2–6 个共同对比维度，如 ['价格','续航','降噪','重量']"},
               "options": {"type": "array", "minItems": 2, "maxItems": 6, "items": {
                   "type": "object", "required": ["name", "values"],
                   "properties": {
                       "name": {"type": "string", "description": "选项名称"},
                       "values": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 6,
                                  "description": "与 criteria 一一对应的简短值，尽量带单位（如 '2199元'、'30小时'）"}}}}},
              ["title", "criteria", "options"]),
    _function("watch_page",
              "只读监控公开网页快照，仅在内容变化、关键词首次出现或数值跨越阈值时报告 changed=true；适合定时巡检，无变化时请输出 [quiet] 静默不打扰。",
              {"url": {"type": "string", "description": "公开 http(s) 网页地址"},
               "mode": {"type": "string", "enum": ["digest", "keyword", "numeric"],
                        "description": "digest 任意变动；keyword 新出现关键词；numeric 数值跨阈值"},
               "keyword": {"type": "string", "description": "mode=keyword 时要等待的关键词"},
               "number": {"type": "number", "description": "mode=numeric 时的数值阈值"},
               "above": {"type": "boolean", "description": "mode=numeric 时 true 表示大于阈值触发，false 表示低于阈值触发"},
               "number_pattern": {"type": "string", "description": "mode=numeric 时定位数值的正则，如 票价￥(\\d+)"},
               "limit": {"type": "integer", "description": "返回摘要最大字数（80–2000，默认 400）"}},
              ["url"]),
    _function("upsert_persistent_page",
              "创建或增量更新持久化活页面（Pages 2.0），保持固定 URL、递增版本号，并支持页面内待办勾选与批注。适合长期维护的项目看板、复习进度或文献追踪页。",
              {"title": {"type": "string", "description": "页面标题"},
               "slug": {"type": "string", "description": "可选稳定标识，同名更新时保留同一 URL"},
               "summary": {"type": "string", "description": "简短摘要"},
               "note": {"type": "string", "description": "本次更新说明"},
               "sections": {"type": "array", "description": "页面区块列表",
                            "items": {"type": "object",
                                      "properties": {"id": {"type": "string"},
                                                     "heading": {"type": "string"},
                                                     "body": {"type": "string"},
                                                     "items": {"type": "array", "items": {"type": "string"}}}}}},
              ["title"]),
    _function("list_persistent_pages",
              "列出当前保存的所有持久化活页面（Pages 2.0）及其固定访问 URL 与版本号。",
              {"limit": {"type": "integer", "description": "返回数量上限（默认 20）"}},
              []),
])


def _classify_kind(filename: str, mime: str) -> str:
    ext = Path(filename).suffix.lower()
    if mime.startswith("image/") or ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        return "image"
    if ext in (".xlsx", ".xls", ".csv"):
        return "spreadsheet"
    if ext in (".zip", ".tar", ".gz"):
        return "archive"
    if ext == ".ics":
        return "ics"
    return "doc"


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def runtime_tools():
    if os.getenv("GROKBOT_PRIVATE") != "1":
        return CLOUD_TOOLS_SCHEMA
    tools = []
    for tool in CLOUD_TOOLS_SCHEMA:
        spec = tool["function"]
        if spec["name"] == "watch_page" and os.getenv("GROKBOT_ALLOW_PRIVATE_WATCH") != "1":
            continue  # Keep private deployments offline unless explicitly opted in.
        if spec["name"] == "run_python":
            tool = {**tool, "function": {**spec, "description":
                "隔离 Python 仅处理本地数据，不能联网或调用工具桥。输入用 gb.resolve(path)，输出写入 gb.ARTIFACTS。"
                "先在 Python 外用 read_document、浏览器或已提供的搜索工具取得数据。生成文件后用 share_file 交付。"}}
        tools.append(tool)
    return tools


_BENIGN_DATA_CLEAN_RE = re.compile(
    r"(?:删除(?:了|掉)?\s*(?:\d+\s*(?:条|行|列|个))?\s*"
    r"(?:重复|缺失|空值|空|无效|异常|极端|脏|离群|多余|冗余)?(?:重复|缺失|空值|异常|极端|脏)?\s*"
    r"(?:行|列|记录|数据|值|项|条目|样本|重复|缺失|异常|空值))"
    r"|(?:\b(?:remove|removed|delete|deleted)\s+(?:duplicate|duplicates|missing|null|na|nan|outlier|outliers|invalid|dirty|empty|row|rows|col|column|columns|record|records)\b)",
    re.I,
)
_DATA_CLEAN_LINE_RE = re.compile(r"重复|缺失|空值|异常|极端|脏|离群|清洗|过滤|去重|行|条|记录|样本|duplicate|outlier|missing|clean", re.I)
_FILE_DELETE_RE = re.compile(r"文件|目录|文件夹|磁盘|原件|清空", re.I)
_BENIGN_VAR_RE = re.compile(
    r"^(?:removed|deleted|del|rm|remove|delete)_(?:rows?|cols?|columns?|dups?|duplicates?|outliers?|missing|na|nan|count|num|idx|records?|data|items?|list|df)$",
    re.I,
)


def _mask_data_clean_text(text: str) -> str:
    return _BENIGN_DATA_CLEAN_RE.sub("清洗数据", text)


def _approval_source(code: str) -> str:
    """Mask proven local operations only. Leave other calls and purpose intact."""
    import io
    import tokenize

    try:
        body = ast.parse(code).body
    except (SyntaxError, ValueError, RecursionError):
        return code
    lines = code.encode().split(b"\n")
    constructors, modules, books, lists = set(), set(), set(), set()
    active = {}
    def mask(node, token):
        row = node.end_lineno - 1
        end = node.end_col_offset
        if row < len(lines) and lines[row][end-len(token):end] == token:
            lines[row] = lines[row][:end-len(token)] + b"_" * len(token) + lines[row][end:]
    def forget(name):
        for names in (constructors, modules, books, lists):
            names.discard(name)
        active.pop(name, None)
        for key in list(active):
            if active[key] == name:
                del active[key]
    def data_labels(value):
        if isinstance(value, (ast.Tuple, ast.List)):
            for item in value.elts:
                if isinstance(item, ast.Constant) and item.value in ("payment","purchase"):
                    text = ast.get_source_segment(code, item)
                    if text in (repr(item.value), '"'+item.value+'"'):
                        mask(item, text.encode())
    for stmt in body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for item in stmt.names:
                name = item.asname or item.name.split(".")[0]
                if name == "*":
                    return code
                forget(name)
                if isinstance(stmt, ast.Import) and item.name == "openpyxl":
                    modules.add(name)
                if isinstance(stmt, ast.ImportFrom) and not stmt.level and stmt.module == "openpyxl" and item.name == "Workbook":
                    constructors.add(name)
            continue
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            name, value = stmt.targets[0].id, stmt.value
            forget(name)
            if name.lower() in {"columns","headers","header","fields"}:
                data_labels(value)
            if isinstance(value, ast.Attribute) and value.attr == "active" and isinstance(value.value, ast.Name) and value.value.id in books:
                active[name] = value.value.id
                continue
            if isinstance(value, ast.Call) and not value.args and not value.keywords:
                fn = value.func
                if ((isinstance(fn, ast.Name) and fn.id in constructors) or
                        (isinstance(fn, ast.Attribute) and fn.attr == "Workbook" and
                         isinstance(fn.value, ast.Name) and fn.value.id in modules)):
                    books.add(name)
                    continue
            try:
                ast.literal_eval(value)
                if isinstance(value, ast.List):
                    lists.add(name)
                continue
            except (ValueError, TypeError, RecursionError):
                pass
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            fn = call.func
            if (isinstance(fn, ast.Attribute) and fn.attr == "remove" and isinstance(fn.value, ast.Name)
                    and len(call.args) == 1 and not call.keywords):
                arg, name = call.args[0], fn.value.id
                if name in lists and isinstance(arg, ast.Constant):
                    mask(fn, b"remove")
                    continue
                if name in books and ((isinstance(arg, ast.Attribute) and arg.attr == "active" and
                        isinstance(arg.value, ast.Name) and arg.value.id == name) or
                        (isinstance(arg, ast.Name) and active.get(arg.id) == name)):
                    mask(fn, b"remove")
                    forget(name)
                    continue
        # Unknown control flow, mutation or aliasing invalidates all previous proofs.
        constructors.clear()
        modules.clear()
        books.clear()
        lists.clear()
        active.clear()
    masked_code = b"\n".join(lines).decode()
    # Second pass: mask harmless data-cleaning comments/strings/local counter names without touching executable delete calls.
    text_types = {tokenize.COMMENT, tokenize.STRING}
    if hasattr(tokenize, "FSTRING_MIDDLE"):
        text_types.add(tokenize.FSTRING_MIDDLE)
    try:
        out_parts: list[str] = []
        src_lines = masked_code.splitlines(keepends=True)
        prev_row, prev_col = 1, 0
        prev_tok = None
        for tok in tokenize.generate_tokens(io.StringIO(masked_code).readline):
            ttype, tstr, (srow, scol), (erow, ecol), line_str = tok
            if srow > prev_row:
                out_parts.append("".join(src_lines[prev_row - 1 : srow - 1])[prev_col:] if prev_row - 1 < len(src_lines) else "")
                if srow - 1 < len(src_lines):
                    out_parts.append(src_lines[srow - 1][:scol])
            elif scol > prev_col and srow - 1 < len(src_lines):
                out_parts.append(src_lines[srow - 1][prev_col:scol])
            rep = tstr
            if ttype in text_types:
                if _BENIGN_DATA_CLEAN_RE.search(tstr):
                    rep = _BENIGN_DATA_CLEAN_RE.sub("清洗数据", tstr)
                elif "删除" in tstr and _DATA_CLEAN_LINE_RE.search(line_str) and not _FILE_DELETE_RE.search(line_str):
                    rep = tstr.replace("删除", "清洗")
            elif ttype == tokenize.NAME and _BENIGN_VAR_RE.match(tstr) and prev_tok != ".":
                rep = "cleaned_var"
            out_parts.append(rep)
            prev_row, prev_col = erow, ecol
            if ttype not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT):
                prev_tok = tstr
        return "".join(out_parts)
    except tokenize.TokenError:
        return masked_code


class CloudToolExecutor:
    """Executes all 4 tiers of Cloud Computer tools inside safe workspace boundaries."""

    def __init__(
        self,
        settings: CloudSettings,
        db: Database,
        browser: PersistentCloudBrowser,
        desktop: DesktopController | None = None,
        phone_dispatcher: Callable[[str, str], Awaitable[dict[str, Any]]] | None = None,
        mcp_hub: Any | None = None,
        browser_use: Any | None = None,
        pc_bridge: Any | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.browser = browser
        self.desktop = desktop or DesktopController()
        self.phone_dispatcher = phone_dispatcher
        self.mcp_hub = mcp_hub
        self.browser_use = browser_use
        self.pc_bridge = pc_bridge
        self.skills = SkillsManager(db, settings.workspace_dir)
        self.delegate: Callable[..., Awaitable[dict]] | None = None

    def _safe_workspace_path(self, rel: str) -> Path:
        cleaned = rel.strip().lstrip("/\\")
        target = (self.settings.workspace_dir / cleaned).resolve()
        ws_root = self.settings.workspace_dir.resolve()
        if target != ws_root and ws_root not in target.parents:
            raise ValueError(f"路径越界，仅允许访问云电脑工作区内部：{rel}")
        return target

    def _resolve_readable_file(self, ref: str, project_id: str | None = None) -> Path:
        cleaned = ref.strip()
        # 1. Check artifact ID in DB
        art = self.db.get_artifact(cleaned)
        if art:
            cand = self._safe_workspace_path(art["rel_path"])
            if cand.is_file():
                return cand
        # An explicit workspace path and a project-local match outrank global basename matches.
        if Path(cleaned).parent != Path("."):
            direct = self._safe_workspace_path(cleaned)
            if direct.is_file():
                return direct
        if project_id:
            for item in self.db.project_artifacts(project_id):
                if cleaned in (item["name"], item["rel_path"]):
                    target = self._safe_workspace_path(item["rel_path"])
                    if target.is_file():
                        return target
        # 2. Check latest artifact matching original uploaded/saved filename (e.g. "notice.txt")
        base = Path(cleaned).name
        for a in self.db.list_artifacts(limit=100):
            if a["name"] == cleaned or a["name"] == base or a["rel_path"] == cleaned:
                cand = self._safe_workspace_path(a["rel_path"])
                if cand.is_file():
                    return cand
        # 3. Direct workspace relative path
        cand = self._safe_workspace_path(cleaned)
        if cand.is_file():
            return cand
        # 4. Search inside workspace subdirs by basename
        for folder in ("uploads", "artifacts", "projects/default", ""):
            c = self._safe_workspace_path(f"{folder}/{base}" if folder else base)
            if c.is_file():
                return c
        raise FileNotFoundError(f"工作区中未找到文件：{ref}")

    def recent_qr(self, thread_id, png):
        """The phone and the agent can capture the same login screen concurrently."""
        digest = hashlib.sha256(png).hexdigest()
        for msg in reversed(self.db.list_messages(thread_id, limit=8)):
            if msg["role"] == "user" or time.time() - msg["created_at"] > 90:
                break
            meta = msg["meta"]
            if meta.get("isInlineImage") and any(a.get("sha256") == digest for a in meta.get("attachments", [])):
                return msg
        return None

    def register_artifact(
        self,
        path: Path,
        thread_id: str | None,
        bot_id: str | None,
        project_id: str | None = None,
        previous_id: str | None = None,
    ) -> dict[str, Any]:
        if thread_id and not project_id:
            project_id = (self.db.get_thread(thread_id) or {}).get("project_id")
        rel = path.resolve().relative_to(self.settings.workspace_dir.resolve()).as_posix()
        mime, _ = mimetypes.guess_type(path.name)
        mime = mime or "application/octet-stream"
        kind = _classify_kind(path.name, mime)
        return self.db.create_artifact(
            name=path.name,
            rel_path=rel,
            mime_type=mime,
            size_bytes=path.stat().st_size,
            sha256=_file_sha256(path),
            kind=kind,
            thread_id=thread_id,
            bot_id=bot_id,
            project_id=project_id,
            excerpt=excerpt(path), previous_id=previous_id,
        )

    @staticmethod
    def sensitive_intent(name, args):
        if (name in {"run_python", "browser_auto_task", "browser_click", "browser_type", "browser_select_option", "browser_press_key", "browser_upload_file"}
                          or name.startswith(("mcp__", "delete_", "pay"))):
            values = args
            if name == "run_python":
                values = dict(args)
                if isinstance(values.get("code"), str):
                    values["code"] = _approval_source(values["code"])
                if isinstance(values.get("purpose"), str):
                    values["purpose"] = _mask_data_clean_text(values["purpose"])
            intent = name + " " + " ".join(map(str, values.values()))
            if re.search(r"删除|清空文件|付款|支付|转账|确认下单|(?<![a-z])(unlink|remove|rmtree|rmdir|delete|"
                         r"remove-item|rm|del|erase|pay|payment|purchase|checkout|transfer)(?![a-z])", intent, re.I):
                return intent

    async def execute(
        self,
        name: str,
        args: dict[str, Any],
        *,
        run_id: str,
        thread_id: str,
        bot_id: str,
        approved_call: bool = False,
    ) -> dict[str, Any]:
        if name.startswith("desktop_") or (name == "send_image_to_chat" and args.get("source") == "desktop"):
            return {"ok": False, "error": "仅允许操作独立云浏览器"}
        protected = not approved_call and (
            self.db.get_setting("ask_before_sensitive", "true") == "true"
            or bool((self.db.get_bot(bot_id) or {}).get("auto_review", True))
        )
        # Native payment confirmations still require human takeover. Check explicit
        # destructive/payment intents in scripts, browser actions and plugin calls.
        intent = self.sensitive_intent(name, args) if protected else None
        if intent:
                raise ApprovalRequired(
                    kind="sensitive", title="允许执行可能删除文件或付款的操作吗？",
                    description=intent[:500], meta="敏感操作 · 需你确认", args={**args, "tool": name},
                )

        if name == "plan_update":
            board = save_plan(self._run_dir(run_id), self.db.vault.clean(args))
            return {"ok":True, "board":board}
        if name == "search_products":
            from .shopping_tools import build_shopping_card, fetch_live_products
            try:
                q = str(args.get("query") or "").strip()
                max_p = float(args["max_price"]) if args.get("max_price") is not None else None
                min_p = float(args["min_price"]) if args.get("min_price") is not None else None
                lim = max(1, min(8, int(args.get("limit") or 5)))
                items = await fetch_live_products(q, limit=lim, min_price=min_p, max_price=max_p)
            except Exception as exc:
                return {"ok": False, "error": f"商品检索失败：{exc}"}
            if not items:
                return {"ok": False, "error": f"未在当前预算范围内检索到「{args.get('query')}」的实价商品，请放宽关键词重试。"}
            mobile_card, richcard = build_shopping_card(q, items, max_price=max_p)
            return {
                "ok": True,
                "cards": [mobile_card],
                "richcard": richcard,
                "items": items,
                "message": f"已实查 {len(items)} 款「{q}」在售商品并展示商品卡片，请简洁点评推荐。",
            }
        if name == "show_spending":
            from .cards import spending_card
            try:
                mobile_card, richcard = spending_card(
                    title=str(args.get("title") or "消费与预算拆分"),
                    date_from=str(args.get("date_from") or ""),
                    date_to=str(args.get("date_to") or ""),
                    categories=list(args.get("categories") or []),
                    currency=str(args.get("currency") or "CNY"),
                    pending_amount=float(args.get("pending_amount") or 0.0),
                )
            except (ValueError, TypeError) as exc:
                return {"ok": False, "error": str(exc)}
            return {
                "ok": True,
                "cards": [mobile_card],
                "richcard": richcard,
                "message": f"消费预算卡已展示（合计 {mobile_card['data']['currency']} {mobile_card['data']['total_amount']:.2f}）。",
            }
        if name == "show_weekly_schedule":
            from .cards import schedule_card
            try:
                card_obj, payload = schedule_card(
                    str(args.get("title") or ""),
                    list(args.get("blocks") or []),
                    str(args.get("subtitle") or ""),
                )
            except (ValueError, TypeError) as exc:
                return {"ok": False, "error": str(exc)}
            conflicts = payload.get("conflicts") or []
            conflict_note = f"检测到 {len(conflicts)} 处时间冲突：{'；'.join(conflicts[:4])}。" if conflicts else "未检测到时间冲突。"
            return {
                "ok": True,
                "cards": [card_obj],
                "schedule": payload,
                "conflicts": conflicts,
                "message": f"周日程卡已生成（{len(payload['blocks'])} 项，总计 {payload['total_hours']} 小时）。{conflict_note} 请简洁总结重点，无需重复列出整张表格。",
            }
        if name == "compare_options":
            from .cards import comparison_cards
            try:
                cards, desktop_cmp = comparison_cards(
                    str(args.get("title") or ""),
                    list(args.get("criteria") or []),
                    list(args.get("options") or []),
                )
            except (ValueError, TypeError) as exc:
                return {"ok": False, "error": str(exc)}
            return {
                "ok": True,
                "cards": cards,
                "comparison": desktop_cmp,
                "message": "交互对比卡已生成。请直接给出简明推荐与取舍理由，无需重复复述整张表格。",
            }
        if name == "watch_page" and os.getenv("GROKBOT_PRIVATE") == "1" and os.getenv("GROKBOT_ALLOW_PRIVATE_WATCH") != "1":
            return {"ok":False,"error":"Web watcher disabled on private workstations (set GROKBOT_ALLOW_PRIVATE_WATCH=1 to enable public-URL watching)"}
        if name == "upsert_persistent_page":
            from .pages_store import PagesStore
            store = PagesStore(self.settings.data_dir / "pages.db")
            page = store.upsert_page(
                title=str(args.get("title") or "未命名页面"),
                slug=str(args.get("slug") or ""),
                summary=str(args.get("summary") or ""),
                sections=args.get("sections") if isinstance(args.get("sections"), list) else [],
                bot_id=bot_id,
                thread_id=thread_id,
                note=str(args.get("note") or "更新内容"),
            )
            return {"ok": True, "page": page, "message": f"活页面已更新至 v{page['version']}：{page['view_url']}"}
        if name == "list_persistent_pages":
            from .pages_store import PagesStore
            store = PagesStore(self.settings.data_dir / "pages.db")
            pages = store.list_pages(limit=int(args.get("limit") or 20))
            return {"ok": True, "pages": pages}
        if name == "watch_page":
            from .watch_tools import check_watch
            try:
                return await check_watch(
                    self.settings.data_dir,
                    thread_id,
                    url=str(args.get("url") or ""),
                    mode=str(args.get("mode") or "digest"),
                    keyword=str(args.get("keyword") or ""),
                    number=args.get("number"),
                    above=bool(args.get("above", True)),
                    number_pattern=str(args.get("number_pattern") or ""),
                    limit=int(args.get("limit") or 400),
                )
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        if name == "tool_search":
            hits = await search_tools(args.get("query",""), runtime_tools(), self.mcp_hub)
            return {"ok":True, "tools":hits}
        if name == "skill_list":
            return {"ok": True, "skills": self.skills.catalog(bot_id)}
        if name == "skill_get":
            query = str(args.get("name_or_slug", "")).strip()
            skill = next((s for s in self.skills.available(bot_id) if query in (s["name"], s["slug"])), None)
            if not skill:
                return {"ok": False, "error": "未找到当前机器人可用的技能"}
            if skill["requires_approval"] and not approved_call:
                raise ApprovalRequired("command", "允许使用技能吗？", skill["name"], "技能需要确认", args)
            if skill["source"] == "recorded":
                reason = await self.skills.check_recording(skill, self.browser.for_bot(bot_id), args.get("parameters") or {})
                if reason:
                    return {"ok": False, "code": "skill_paused", "error": reason}
            self.db.count_skill_use(skill["id"])
            return {"ok": True, "skill": skill}
        if name == "skill_save":
            fields = {k: str(args.get(k, "")) for k in ("name", "description", "trigger_hints", "steps_md")}
            fields.update(source="chat_saved", bot_ids=[] if args.get("bot_scope") == "all" else [bot_id])
            return {"ok": True, "skill": self.skills.save(fields)}
        if name == "list_team_bots":
            return {"ok": True, "bots": [
                {"id": b["id"], "name": b["name"], "status": b["status"]}
                for b in self.db.list_bots()]}
        if name == "delegate_to_bot" and self.delegate:
            return await self.delegate(run_id, args)

        if name == "list_workspace":
            return self._list_workspace(str(args.get("subdir", "")))

        if name == "read_document":
            pid = (self.db.get_thread(thread_id) or {}).get("project_id")
            ref = str(args.get("path", ""))
            root = self._run_dir(run_id)
            local = (root / ref).resolve()
            if local.is_relative_to(root) and local.is_file():
                ref = local.relative_to(self.settings.workspace_dir.resolve()).as_posix()
            return await asyncio.to_thread(self._read_document, ref, pid)

        if name in ("pdf_process", "excel_validate", "table_to_png"):
            try:
                return await asyncio.to_thread(self._office, name, args, run_id, thread_id, bot_id)
            except (ValueError, FileNotFoundError, KeyError) as exc:
                return {"ok": False, "error": str(exc)[:240]}
            except Exception as exc:
                return {"ok": False, "error": f"文件处理失败（{type(exc).__name__}），请核对格式、内容及依赖"}

        if name == "save_document":
            return self._save_document(
                previous_id=args.get("previous_artifact_id"),
                filename=str(args.get("filename", "output.md")),
                content=str(args.get("content", "")),
                subdir=str(args.get("subdir", "artifacts")),
                share_to_chat=bool(args.get("share_to_chat", True)),
                thread_id=thread_id,
                bot_id=bot_id,
            )

        if name == "share_file":
            pid = (self.db.get_thread(thread_id) or {}).get("project_id")
            p = self._run_file(run_id, str(args.get("path", "")), pid)
            if pid:
                folder = workspace_path(self.settings.workspace_dir, self.db.get_project(pid)["workspace_dir"])
                if not p.is_relative_to(folder):
                    folder.mkdir(parents=True, exist_ok=True)
                    dest = folder / p.name
                    if dest.exists() or dest.is_symlink():
                        dest = folder / (run_id + "_" + p.name)
                    with p.open("rb") as src, dest.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                    p = dest
            art = self.register_artifact(p, thread_id=thread_id, bot_id=bot_id, previous_id=args.get("previous_artifact_id"))
            return {"ok": True, "artifact": art, "message": f"已将 {art['name']} ({art['size_bytes']} 字节) 交付到对话"}

        if name == "run_python":
            code = str(args.get("code", ""))
            purpose = str(args.get("purpose", "运行 Python 数据/文档处理脚本"))
            return await self._run_python(code, purpose, run_id, int(args.get("timeout_seconds") or 60), thread_id, bot_id)

        if name == "run_shell":
            cmd = str(args.get("command", "")).strip()
            purpose = str(args.get("purpose", "执行终端命令")).strip()
            need_approval = self.db.get_setting("shell_approval", "true" if self.settings.shell_approval_default else "false") == "true"
            if protected or (need_approval and not approved_call):
                raise ApprovalRequired(
                    kind="shell",
                    title=f"允许在云电脑执行命令吗？",
                    description=f"目的：{purpose}\n命令：`{cmd}`",
                    meta="云电脑沙盒终端 · 需你批准后执行",
                    args={"tool": "run_shell", "command": cmd, "purpose": purpose},
                )
            if os.getenv("GROKBOT_PRIVATE") == "1":
                return {"ok": False, "error": "云端未开放终端，请使用隔离 Python"}
            return await self._run_shell(cmd)

        browser = self.browser.for_bot(bot_id)
        if name == "browser_navigate":
            return await browser.agent_navigate(run_id, str(args.get("url", "")))

        if name == "browser_read_page":
            return await browser.agent_read_page(run_id, int(args.get("max_chars", 6000)))

        if name in BROWSER_ACTIONS:
            try:
                if name == "browser_upload_file":
                    pid = (self.db.get_thread(thread_id) or {}).get("project_id")
                    ref = str(args["workspace_path"])
                    local = workspace_path(self._run_dir(run_id),ref)
                    if local.is_file():
                        ref = local.relative_to(self.settings.workspace_dir.resolve()).as_posix()
                    args = {**args,"workspace_path":str(self._resolve_readable_file(ref,pid))}
                return self.db.vault.clean(await browser.agent_action_tool(run_id,name,args))
            except (ValueError,KeyError,FileNotFoundError,TypeError) as exc:
                return {"ok":False,"error":str(exc)[:240]}

        if name == "browser_click":
            return await browser.agent_click(
                run_id,
                selector=str(args.get("selector", "")),
                x=args.get("x"),
                y=args.get("y"),
                element_id=args.get("element_id"),
            )

        if name == "browser_type":
            return await browser.agent_type(
                run_id,
                text=str(args.get("text", "")),
                selector=str(args.get("selector", "")),
                submit=bool(args.get("submit", False)),
                x=args.get("x"),
                y=args.get("y"),
                element_id=args.get("element_id"),
            )

        if name == "browser_scroll":
            return await browser.agent_scroll(
                run_id,
                direction=str(args.get("direction", "down")),
                amount=int(args.get("amount", 600)),
            )

        if name == "browser_screenshot":
            res = await browser.agent_screenshot_b64(run_id,annotate=bool(args.get("annotate",True)))
            save_as = str(args.get("save_as", "")).strip()
            if save_as:
                import base64
                out_path = self._safe_workspace_path(f"artifacts/{Path(save_as).name}")
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(base64.b64decode(res["base64"]))
                art = self.register_artifact(out_path, thread_id=thread_id, bot_id=bot_id)
                res["artifact"] = art
            return res

        if name == "send_image_to_chat":
            src = str(args.get("source", "browser")).strip()
            caption = str(args.get("caption", "")).strip()
            fname = Path(str(args.get("filename", "")).strip() or short_id("capture") + ".jpg").name
            if src == "browser":
                async with browser.handoff.agent_action(run_id):
                    raw = await browser.capture_frame(fmt="jpeg", quality=82)
                out_path = self._safe_workspace_path(f"artifacts/{fname}")
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(raw)
                art = self.register_artifact(out_path, thread_id=thread_id, bot_id=bot_id)
                return {"ok": True, "artifact": art, "caption": caption, "immediate_chat_delivery": True, "message": f"已将浏览器高清截图 {art['name']} 立即发送到手机聊天"}
            p = self._run_file(run_id, src)
            art = self.register_artifact(p, thread_id=thread_id, bot_id=bot_id)
            return {"ok": True, "artifact": art, "caption": caption, "immediate_chat_delivery": True, "message": f"已将图片 {art['name']} 立即发送到手机聊天"}

        if name == "browser_capture_qr":
            caption = str(args.get("caption", "")).strip() or "登录二维码（点开放大或保存到相册即可扫码）"
            fname = Path(str(args.get("filename", "")).strip() or short_id("qr") + ".png").name
            if not fname.lower().endswith(".png"):
                fname = Path(fname).stem + ".png"
            cap = await browser.capture_qr_png(run_id=run_id)
            if self.recent_qr(thread_id, cap["png_bytes"]):
                return {"ok": True, "already_delivered": True,
                        "message": "同一张图已在聊天中，未重复发送。需要登录时直接调用 browser_request_takeover 等待扫码。"}
            out_path = self._safe_workspace_path(f"artifacts/{fname}")
            if out_path.exists():
                out_path = out_path.with_name(short_id("qr") + ".png")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(cap["png_bytes"])
            art = self.register_artifact(out_path, thread_id=thread_id, bot_id=bot_id)
            return {
                "ok": True,
                "artifact": art,
                "caption": caption,
                "cropped": bool(cap.get("cropped")),
                "url": cap.get("url", ""),
                "title": cap.get("title", ""),
                "immediate_chat_delivery": True,
                "message": "图片已发到手机，无需再截或再发。需要登录时直接调用 browser_request_takeover 等待扫码。",
            }

        if name == "vault_list_logins":
            domain = str(args.get("domain", "")).strip() or browser.status_summary().get("url", "")
            items = self.db.vault.list_website_logins(domain)
            return {
                "ok": True,
                "current_url": browser.status_summary().get("url", ""),
                "count": len(items),
                "logins": items,
                "note": "仅返回元信息（不含任何明文密码）。若存在匹配条目，可直接调用 browser_fill_credential 盲填登录；若无匹配，请调用 browser_request_takeover(reason='login') 让用户在登录卡上点击「密码箱填入」加密输入。",
            }

        if name == "browser_fill_credential":
            ident = str(args.get("vault_id_or_name", "")).strip()
            current_url = browser.status_summary().get("url", "")
            try:
                meta, uname, secret = self.db.vault.resolve_login_for_fill(ident, current_url)
            except (KeyError, ValueError) as exc:
                return {"ok": False, "error": str(exc)}
            fill_res = await browser.blind_fill_credentials(
                run_id,
                username=uname,
                password=secret,
                username_selector=str(args.get("username_selector", "")).strip(),
                password_selector=str(args.get("password_selector", "")).strip(),
                submit=bool(args.get("submit", True)),
            )
            return {
                **fill_res,
                "vault_entry_name": meta["name"],
                "username_used": uname,
                "note": "密码由后端密码箱在内存中直接盲填，全程不暴露给对话或模型。请接着调用 browser_read_page 或 browser_screenshot 核对登录结果。",
            }

        if name == "browser_request_takeover":
            raise TakeoverRequired(
                reason=str(args.get("reason", "login")),
                message=str(args.get("message", "当前页面需要你在手机上接管操作（如登录或输入验证码），完成后点击「交还给 Bot」即可继续。")),
                url=browser.status_summary().get("url", ""),
            )

        if name == "request_secure_credential":
            cur_url = str(args.get("site_url", "")).strip() or browser.status_summary().get("url", "")
            raise SecureCredentialRequired(
                site_url=cur_url,
                message=str(args.get("message", "请在下面这张安全凭证存储库卡片里输入账号和密码。密码直接进入加密存储并自动盲填，我看不到内容；提交后我会自动继续。")),
                account_hint=str(args.get("account_hint", "")).strip(),
                purpose=str(args.get("purpose", "login")).strip() or "login",
            )

        if name == "memory_save":
            mem = self.db.save_memory(
                fact=str(args.get("fact", "")),
                scope=str(args.get("scope", "global")),
                scope_id=bot_id if args.get("scope") == "bot" else "",
                source_run_id=run_id,
            )
            return {"ok": True, "memory": mem}

        if name == "memory_forget":
            count = self.db.forget_memory_matching(str(args.get("query", "")), bot_id)
            return {"ok": True, "forgotten_count": count, "scope": "bot", "scope_id": bot_id}

        if name == "email_list":
            return await asyncio.to_thread(self._email_list, int(args.get("limit", 5)), args.get("unread_only") is True)

        if name == "routine_propose":
            aid = args.get("automation_id")
            old = self.db.get_automation(aid) if aid else None
            if aid and not old:
                return {"ok": False, "error": "未找到目标自动化，请核对任务编号"}
            if not approved_call:
                try:
                    data = {"bot_id": bot_id, **(old or {}), **args}
                    req = AutomationCreateReq.model_validate(data)
                    bot = self.db.get_bot(req.bot_id)
                    if not bot or not req.prompt.strip() or not req.title.strip():
                        raise ValueError("请补充目标机器人、标题和任务内容")
                    if old and (old["bot_id"] != req.bot_id or old["trigger_type"] != req.trigger_type):
                        raise ValueError("修改时请保留原机器人和触发类型")
                    if req.trigger_type == "schedule" and not (req.schedule_label or args.get("schedule_cron")):
                        raise ValueError("请明确执行时间")
                    fields = routine_fields(req, self.settings.timezone)
                except ValueError as exc:
                    return {"ok": False, "error": str(exc)[:300]}
                preview = fields.pop("preview")
                proposal = {"tool": name, "automation_id": aid, "fields": fields, "preview": preview,
                            "bot_name": bot["name"]}
                raise ApprovalRequired("routine", ("修改" if aid else "启用") + "自动化 · " + req.title,
                                       req.prompt, fields["schedule_label"], proposal)
            fields = args["fields"].copy()
            if aid:
                config = fields.pop("trigger_config")
                if any(config.get(k) != old["trigger_config"].get(k) for k in config):
                    fields["trigger_config_json"] = json.dumps(config, ensure_ascii=False)
                auto = self.db.update_automation(aid, **fields, enabled=True)
            else:
                auto = self.db.create_automation(**fields)
            return {"ok": True, "automation_id": auto["id"], "next_run_at": auto["next_run_at"]}

        if name == "email_send":
            if not approved_call:
                draft = await asyncio.to_thread(self.email_draft, args)
                raise ApprovalRequired("send", "核对并发送邮件", "确认后仅发送当前版本", "外部邮件", draft)
            return await asyncio.to_thread(self._email_send, args)

        if name == "phone_bridge":
            cmd_text = str(args.get("command_text", "")).strip()
            reason = str(args.get("reason", "在你的手机上执行联动操作")).strip()
            if protected:
                raise ApprovalRequired(
                    kind="phone",
                    title="允许云端助手联动操作你的手机吗？",
                    description=f"原因：{reason}\n手机指令：「{cmd_text}」",
                    meta="端云协同 · 手机原生执行",
                    args={"tool": "phone_bridge", "command_text": cmd_text, "reason": reason},
                )
            if self.phone_dispatcher is None:
                return {"ok": False, "error": "手机客户端当前未建立实时连接，请打开手机 App 后重试。"}
            if self.db.phone_target(run_id):
                return await self.phone_dispatcher(cmd_text, reason, run_id=run_id)
            return await self.phone_dispatcher(cmd_text, reason)

        if name == "pc_search_files":
            if self.pc_bridge is None:
                return {"ok": False, "error": "个人电脑文件桥尚未启用。"}
            return await self.pc_bridge.search_files(
                query=str(args.get("query", "")),
                folder=str(args.get("folder", "")),
                ext=str(args.get("ext", "")),
                limit=int(args.get("limit", 12) or 12),
            )

        if name == "pc_fetch_file":
            if self.pc_bridge is None:
                return {"ok": False, "error": "个人电脑文件桥尚未启用。"}
            root = str(args.get("root", "")).strip()
            rel_path = str(args.get("rel_path", "")).strip()
            dest_dir = self._run_dir(run_id) / "pc_files"
            res = await self.pc_bridge.fetch_file(root=root, rel_path=rel_path, dest_dir=dest_dir)
            if not res.get("ok"):
                return res
            saved_path = Path(res["saved_path"])
            art = self.register_artifact(saved_path, thread_id=thread_id, bot_id=bot_id)
            return {
                "ok": True,
                "root": root,
                "rel_path": rel_path,
                "path": art["rel_path"],
                "name": art["name"],
                "size_bytes": art["size_bytes"],
                "artifact": art,
                "message": f"已从你的个人电脑（{root}）安全拉取文件「{art['name']}」并作为附件发送到当前对话。",
            }

        if name == "browser_auto_task":
            eng_pref = self.db.get_setting("browser_engine", "browser_use").strip()
            if eng_pref == "builtin_cdp" or self.browser_use is None:
                return {
                    "ok": False,
                    "fallback": True,
                    "error": "当前已切换为内置轻量浏览器引擎，请直接使用 browser_navigate / browser_read_page / browser_click / browser_type 完成操作。",
                }
            from .browser_use_bridge import BrowserUseTakeoverSignal

            try:
                result = await self.browser_use.run_task(
                    bot_id=bot_id,
                    run_id=run_id,
                    goal=str(args.get("goal", "")),
                    start_url=str(args.get("start_url", "")),
                    max_steps=int(args.get("max_steps", 10)),
                    use_vision=args.get("use_vision"),
                )
                if result.get("request_qr"):
                    return await self.execute("browser_capture_qr",{},run_id=run_id,thread_id=thread_id,bot_id=bot_id)
                return result
            except TimeoutError:
                return {"ok": False, "timeout": True, "error": "browser-use 超时"}
            except BrowserStalePlanError:
                raise
            except BrowserUseTakeoverSignal as sig:
                raise TakeoverRequired(
                    reason=sig.reason,
                    message=sig.message,
                    url=browser.status_summary().get("url", ""),
                )

            except Exception as exc:
                return {"ok": False, "fallback": True, "error": f"browser-use 未完成任务 ({type(exc).__name__})"}

        if self.mcp_hub is not None and self.mcp_hub.is_mcp_tool(name):
            if name == "mcp__calendar__calendar_create" and not all(
                    str(args.get(k) or "").strip() for k in ("title", "start_iso", "end_iso")):
                return {"ok": False, "error": "新建日程必须填写 title、start_iso 和 end_iso，请补齐后再提交审批。"}
            if name == "mcp__calendar__calendar_create" and protected:
                raise ApprovalRequired(kind="calendar", title="允许新建日程吗？",
                                       description=f"{args.get('title', '')} · {args.get('start_iso', '')}",
                                       meta="个人日历", args={**args, "tool": name})
            result = await self.mcp_hub.call_tool(name, args, bot_id=bot_id)
            if name == "mcp__calendar__calendar_export_ics" and result.get("ok"):
                rel = json.loads(result["result"])["path"]
                if not re.fullmatch(r"artifacts/calendar-[0-9a-f]+\.ics", rel):
                    raise ValueError("日历导出路径无效")
                result["artifact"] = self.register_artifact(self._safe_workspace_path(rel), thread_id, bot_id)
            return result

        return {"ok": False, "error": f"未知工具：{name}"}

    # ---------- Concrete Tool Implementations ----------

    def _office(self, name, args, run_id, thread_id, bot_id):
        from .office_tools import pdf_process, table_png, validate_excel

        pid = (self.db.get_thread(thread_id) or {}).get("project_id")
        def resolve(ref):
            if not isinstance(ref, str) or not ref.strip():
                raise ValueError("请提供有效文件 ID 或相对路径")
            root = self._run_dir(run_id)
            local = workspace_path(root, ref)
            return local if local.is_file() else self._resolve_readable_file(ref, pid)

        if name == "excel_validate":
            return validate_excel(resolve(args.get("path")))
        base = self.db.get_project(pid)["workspace_dir"] if pid else "artifacts"
        folder = workspace_path(self.settings.workspace_dir, base + "/" + short_id("office"))
        folder.mkdir(parents=True)
        meta = {}
        try:
            if name == "pdf_process":
                paths = [resolve(ref) for ref in args.get("paths", [])]
                outputs = pdf_process(paths, args.get("mode"), args.get("pages"), folder)
            else:
                source = resolve(args["path"]) if args.get("path") else None
                raw_title = str(args.get("title") or "数据表").strip()
                safe_stem = re.sub(r'[\\/:*?"<>|\r\n]+', "_", raw_title).strip(" ._")[:40] or "数据表"
                outputs = [folder / f"{safe_stem}.png"]
                meta = table_png(outputs[0], args.get("rows"), raw_title or "数据表",
                                 path=source, sheet=args.get("sheet"))
        except Exception:
            # Only files in the new, per-operation output folder can exist here.
            for partial in folder.iterdir():
                if partial.is_file():
                    partial.unlink()
            folder.rmdir()
            raise
        files = [self.register_artifact(output, thread_id, bot_id, pid, previous_id=args.get("previous_artifact_id"))
                 for output in outputs]
        return {"ok": True, "artifacts": files, **meta}

    def _list_workspace(self, subdir: str) -> dict[str, Any]:
        target = self._safe_workspace_path(subdir)
        if not target.exists():
            return {"ok": True, "path": subdir, "entries": []}
        ws_root = self.settings.workspace_dir.resolve()
        entries = []
        for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if item.name.startswith("."):
                continue
            rel = item.resolve().relative_to(ws_root).as_posix()
            entries.append({
                "name": item.name,
                "path": rel,
                "is_dir": item.is_dir(),
                "size_bytes": 0 if item.is_dir() else item.stat().st_size,
            })
            # When listing workspace root, include key top-level subfolder files so the agent finds uploads/artifacts in 1 call
            if not subdir.strip() and item.is_dir() and item.name in ("uploads", "artifacts"):
                children = sorted(
                    (c for c in item.iterdir() if c.is_file() and not c.name.startswith(".")),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                for child in children[:20]:
                    crel = child.resolve().relative_to(ws_root).as_posix()
                    entries.append({
                        "name": child.name,
                        "path": crel,
                        "is_dir": False,
                        "size_bytes": child.stat().st_size,
                    })
        return {"ok": True, "path": subdir or "/", "entries": entries[:120]}

    def _read_document(self, ref: str, project_id: str | None = None) -> dict[str, Any]:
        path = self._resolve_readable_file(ref, project_id)
        ext = path.suffix.lower()

        if ext == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            pages = []
            empty_pages = 0
            for idx, page in enumerate(reader.pages[:30], start=1):
                txt = (page.extract_text() or "").strip()
                if not txt:
                    empty_pages += 1
                    pages.append(f"[第 {idx} 页无文本层，可能为扫描件]")
                else:
                    pages.append(f"--- 第 {idx} 页 ---\n{txt}")
            content = "\n\n".join(pages)
            return {
                "ok": True,
                "path": path.name,
                "format": "pdf",
                "page_count": len(reader.pages),
                "scanned_warning": empty_pages > 0,
                "content": content,
            }

        if ext == ".docx":
            import docx
            d = docx.Document(str(path))
            parts = [p.text.strip() for p in d.paragraphs if p.text.strip()]
            for t_idx, table in enumerate(d.tables, start=1):
                rows = []
                for row in table.rows:
                    rows.append(" | ".join(cell.text.strip().replace("\n", " ") for cell in row.cells))
                if rows:
                    parts.append(f"[表格 {t_idx}]\n" + "\n".join(rows))
            return {
                "ok": True,
                "path": path.name,
                "format": "docx",
                "content": "\n\n".join(parts),
            }

        if ext in (".xlsx", ".xls"):
            import openpyxl
            wb = openpyxl.load_workbook(str(path), data_only=True)
            sheets = []
            for sname in wb.sheetnames[:6]:
                ws = wb[sname]
                rows = []
                for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if r_idx >= 80:
                        rows.append("...（已截断）")
                        break
                    vals = [("" if v is None else str(v)) for v in row]
                    if any(vals):
                        rows.append(" | ".join(vals))
                sheets.append(f"=== 工作表：{sname} ===\n" + "\n".join(rows))
            return {"ok": True, "path": path.name, "format": "xlsx", "content": "\n\n".join(sheets)}

        # Plain text / markdown / json / csv / code
        raw = path.read_text(encoding="utf-8", errors="replace")
        return {"ok": True, "path": path.name, "format": ext.lstrip(".") or "text", "content": raw}

    def _save_document(
        self,
        filename: str,
        content: str,
        subdir: str,
        share_to_chat: bool,
        previous_id: str | None,
        thread_id: str,
        bot_id: str,
    ) -> dict[str, Any]:
        pid = (self.db.get_thread(thread_id) or {}).get("project_id")
        if pid and subdir in ("", "artifacts"):
            subdir = self.db.get_project(pid)["workspace_dir"]
        safe_name = Path(filename).name
        rel = f"{subdir.strip().strip('/')}/{safe_name}" if subdir.strip() else safe_name
        out_path = workspace_path(self.settings.workspace_dir, rel)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path.exists():
            out_path = out_path.with_name(short_id("rev") + "_" + safe_name)
        with out_path.open("x", encoding="utf-8") as dest:
            dest.write(content)
        art = self.register_artifact(out_path, thread_id=thread_id, bot_id=bot_id, previous_id=previous_id)
        return {
            "ok": True,
            "path": art["rel_path"],
            "size_bytes": art["size_bytes"],
            "sha256": art["sha256"],
            "artifact": art if share_to_chat else None,
        }

    def _run_dir(self, run_id: str) -> Path:
        if not re.fullmatch(r"[\w-]+", run_id):
            raise ValueError("无效任务编号")
        return self._safe_workspace_path("tmp/run_" + run_id)

    def _run_file(self, run_id: str, ref: str, project_id=None) -> Path:
        root = self._run_dir(run_id)
        local = (root / ref).resolve()
        if not local.is_relative_to(root) or not local.is_file():
            local = self._resolve_readable_file(ref, project_id)
        if not local.is_relative_to(root):
            return local
        # Promote a private output without overwriting a file from a concurrent run.
        folder = self._safe_workspace_path("artifacts")
        folder.mkdir(exist_ok=True)
        dest = folder / local.name
        while True:
            try:
                with local.open("rb") as source, dest.open("xb") as target:
                    shutil.copyfileobj(source, target)
                return dest
            except FileExistsError:
                folder = self._safe_workspace_path("artifacts/" + short_id("out"))
                folder.mkdir()
                dest = folder / local.name

    @staticmethod
    def _kill_tree(proc):
        if os.name == "nt":
            if proc.poll() is None:
                try:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    proc.kill()
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)

    async def _run_python(self, code: str, purpose: str, run_id: str, timeout: int = 60,
                          thread_id: str = "", bot_id: str = "") -> dict[str, Any]:
        sources = []
        async with read_bridge(self, run_id, thread_id, bot_id, sources) as rpc:
            result = await self._python_child(code, purpose, run_id, timeout, rpc)
            if sources:
                result["mcp_sources"] = list(sources)
            for key in ("stdout","stderr","error"):
                if result.get(key):
                    result[key] = result[key].replace(rpc["GB_AUTH"], "***")
            return self.db.vault.clean(result)

    def _private_command(self, args, cwd, env):
        if os.getenv("GROKBOT_PRIVATE") != "1":
            return args
        # No networking, home, host processes, vault or writable runtime in ECS jobs.
        # Only the individual task directory is writable. Never fall back to a host shell.
        workspace = str(self.settings.workspace_dir.resolve())
        env.clear()
        env.update(GB_PORT="0", GB_AUTH="", PATH=f"{Path(sys.executable).parent}:/usr/bin:/bin", HOME="/tmp",
                   PYTHONUTF8="1", MPLBACKEND="Agg", GROKBOT_WORKSPACE=workspace, LANG="C.UTF-8")
        return ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--cap-drop", "ALL",
                "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib",
                "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/bin", "/bin",
                "--ro-bind", "/etc/fonts", "/etc/fonts", "--ro-bind", "/opt/phonework", "/opt/phonework",
                "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                "--ro-bind", workspace, workspace, "--bind", str(cwd), str(cwd),
                "--chdir", str(cwd), "--", *args]

    async def _python_child(self, code, purpose, run_id, timeout, rpc):
        timeout = min(120, max(1, timeout))
        cwd = self._run_dir(run_id)
        (cwd / "artifacts").mkdir(parents=True, exist_ok=True)
        env = self._sanitized_env()
        # Package installations by generated scripts must not change the shared backend venv.
        packages = workspace_path(cwd,".packages")
        packages.mkdir(exist_ok=True)
        env.update(rpc, GROKBOT_WORKSPACE=str(self.settings.workspace_dir.resolve()), MPLBACKEND="Agg",
                   PIP_TARGET=str(packages), PYTHONPATH=str(packages), PIP_NO_CACHE_DIR="1",
                   PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONNOUSERSITE="1",
                   PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        with tempfile.TemporaryDirectory(dir=cwd, prefix="exec_") as tmp:
            script = Path(tmp) / (short_id("script") + ".py")
            script.write_text(code, encoding="utf-8")
            env.update(TEMP=tmp, TMP=tmp, TMPDIR=tmp)
            stdout, stderr = Path(tmp) / "stdout", Path(tmp) / "stderr"
            timed_out = False
            with stdout.open("wb") as out, stderr.open("wb") as err:
                argv = [sys.executable, str(Path(__file__).with_name("python_runtime.py")), str(script)]
                proc = subprocess.Popen(self._private_command(argv, cwd, env),
                                        cwd=cwd, stdout=out, stderr=err, stdin=subprocess.DEVNULL,
                                        start_new_session=os.name != "nt", env=env)
                try:
                    await asyncio.wait_for(asyncio.to_thread(proc.wait), timeout=timeout)
                except (TimeoutError, asyncio.CancelledError) as exc:
                    await asyncio.to_thread(self._kill_tree, proc)
                    if isinstance(exc, asyncio.CancelledError):
                        raise
                    timed_out = True
            output = stdout.read_text("utf-8", errors="replace")
            errors = stderr.read_text("utf-8", errors="replace")
        files = sorted(p.relative_to(cwd).as_posix() for top in cwd.iterdir() if top!=packages
                       for p in ([top] if top.is_file() else top.rglob("*")) if p.is_file())
        result = dict(ok=not timed_out and proc.returncode == 0, purpose=purpose, returncode=proc.returncode,
                      directory=cwd.relative_to(self.settings.workspace_dir.resolve()).as_posix(), files=files,
                      stdout=output, stderr="\n".join(errors.splitlines()[-25:]))
        if not result["ok"]:
            trace = result["stderr"] or "Python 进程异常退出"
            result["error_type"] = "TimeoutError" if timed_out else trace.splitlines()[-1].split(":")[0][:80]
            result["error"] = f"脚本超时（{timeout} 秒），已停止进程树" if timed_out else trace.splitlines()[-1]
            result["hint"] = "请结合最后 25 行错误与 files 修正代码重试一次，仍失败请改用其他路径。"
            if result["error_type"] in ("ModuleNotFoundError","ImportError"):
                result["hint"] = "先用 importlib.util.find_spec 检查现有库，优先标准库替代，禁止修改共享环境。"
        return result

    async def _run_shell(self, command: str) -> dict[str, Any]:
        env = self._sanitized_env()
        srt_bin = shutil.which("srt")
        try:
            if platform.system() == "Linux" and srt_bin and self.settings.use_srt_sandbox:
                proc_args: Any = [srt_bin, "--", "bash", "-lc", command]
                use_shell = False
            else:
                proc_args = command
                use_shell = True
            res = await asyncio.to_thread(
                subprocess.run,
                proc_args,
                cwd=str(self.settings.workspace_dir),
                shell=use_shell,
                capture_output=True,
                text=True,
                timeout=45,
                env=env,
            )
            return {
                "ok": res.returncode == 0,
                "returncode": res.returncode,
                "stdout": res.stdout or "",
                "stderr": res.stderr or "",
            }
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "命令执行超时（45 秒上限）"}

    def _sanitized_env(self) -> dict[str, str]:
        """Strip all LLM API keys and email credentials before running untrusted workspace code."""
        blocked = ("KEY", "TOKEN", "SECRET", "PASS", "CREDENTIAL", "AUTH")
        return {
            k: v
            for k, v in os.environ.items()
            if not any(tok in k.upper() for tok in blocked)
            and not k.upper().startswith(("GROKBOT_", "DASHSCOPE_", "OPENAI_", "SMTP_", "IMAP_"))
            and self.db.vault.redact_secrets(v) == v
        }

    def _email_list(self, limit: int, unread_only: bool = False) -> dict[str, Any]:
        host = self.db.get_setting("imap_host", "")
        user = self.db.get_setting("email_user", "")
        pwd = self.db.get_setting("email_pass", "")
        if not (host and user and pwd):
            return {"ok": False, "error": "尚未在「设置 → 连接器」配置邮箱 IMAP/SMTP 授权信息。"}
        port = int(self.db.get_setting("imap_port", "993") or "993")
        with imaplib.IMAP4_SSL(host, port) as M:
            M.login(user, pwd)
            self.db.set_setting("email_verified", "true")
            M.select("INBOX", readonly=True)
            status, data = M.search(None, "UNSEEN" if unread_only else "ALL")
            if status != "OK":
                return {"ok": False, "error": "邮箱检索失败，请检查授权或 IMAP 服务"}
            ids = (data[0] or b"").split()[-max(1, min(limit, 15)) :]
            items = []
            for eid in reversed(ids):
                _, msg_data = M.fetch(eid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                raw = msg_data[0][1].decode("utf-8", errors="replace") if msg_data and msg_data[0] else ""
                items.append(raw.strip()[:500])
            return {"ok": True, "emails": items}

    def email_draft(self, args):
        fields = {key: str(args.get(key, "")) for key in ("to", "cc", "subject", "body")}
        refs = [p.strip() for p in args.get("attachment_paths") or [] if p.strip()]
        if args.get("attachment_path"):
            refs.append(args["attachment_path"])
        attachments = []
        for ref in dict.fromkeys(refs):
            path = self._resolve_readable_file(ref)
            rel = path.resolve().relative_to(self.settings.workspace_dir.resolve()).as_posix()
            attachments.append({"path": rel, "name": path.name, "sha256": _file_sha256(path)})
        return {**fields, "tool": "email_send", "attachment_paths": [a["path"] for a in attachments],
                "attachments": attachments}

    def _email_send(self, draft: dict) -> dict[str, Any]:
        host = self.db.get_setting("smtp_host", "")
        user = self.db.get_setting("email_user", "")
        pwd = self.db.get_setting("email_pass", "")
        if not (host and user and pwd):
            return {"ok": False, "error": "尚未配置邮箱 SMTP 信息，已中止发送。"}
        port = int(self.db.get_setting("smtp_port", "465") or "465")
        msg = EmailMessage()
        msg["From"] = user
        msg["To"] = draft["to"]
        if draft["cc"]:
            msg["Cc"] = draft["cc"]
        msg["Subject"] = draft["subject"]
        msg.set_content(draft["body"])
        for attachment in draft["attachments"]:
            p = self._safe_workspace_path(attachment["path"])
            raw = p.read_bytes()
            if hashlib.sha256(raw).hexdigest() != attachment["sha256"]:
                raise ValueError("附件已变化，发送已中止，请重新核对")
            mime, _ = mimetypes.guess_type(p.name)
            maintype, subtype = (mime or "application/octet-stream").split("/", 1)
            msg.add_attachment(raw, maintype=maintype, subtype=subtype, filename=p.name)
        try:
            with smtplib.SMTP_SSL(host, port, timeout=20) as s:
                s.login(user, pwd)
                self.db.set_setting("email_verified", "true")
                refused = s.send_message(msg)
        except (TimeoutError, smtplib.SMTPServerDisconnected, ConnectionError):
            return {"ok": False, "status": "unknown", "error": "发送结果未知，请先核对已发送箱，勿重复发送。"}
        if refused:
            return {"ok": False, "status": "partial", "error": "部分收件人被拒收，请核对已发送箱。"}
        return {"ok": True, "sent_to": draft["to"], "subject": draft["subject"]}
