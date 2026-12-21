"""FastAPI Server for Phone Bot Persistent Cloud Computer (REST + SSE + WebSockets)."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import mimetypes
import os
import secrets
import shutil
import weakref
from fastapi import Request
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .routines import AutomationCreateReq, routine_fields

from .browser_handoff import PersistentCloudBrowser
from .browser_use_bridge import BrowserUseBridge
from .config import CloudSettings
from .storage import cleanup, storage_summary
from .voice_service import synthesize_speech, transcribe_audio, voice_turn, turn_result
from .workspace import excerpt, preview, tree, workspace_path
from .db import ProtocolConflict, ApprovalConflict, Database, short_id
from .desktop_control import DesktopController
from .dsh_bridge import DshBridge
from .mcp_hub import McpHub
from .maintenance import exclusive
from .pc_bridge import MAX_TRANSFER_BYTES, PcBridgeHub, safe_dest_filename
from .planner import CloudModelPlanner
from .runner import CloudRunManager, EventBus, PhoneBridgeHub
from .scheduler import AutomationScheduler
from .schedule_parser import parse_schedule
from .tunnel_manager import RemoteTunnelManager


def _email_status(db: Database) -> str:
    if not all(db.get_setting(key, "").strip() for key in ("email_user", "email_pass")):
        return "unconfigured"
    return "verified" if db.get_setting("email_verified", "") == "true" else "configured"


class AppContainer:
    def __init__(self, settings: CloudSettings) -> None:
        self.settings = settings
        self.db = Database(settings.db_path)
        self.vault = self.db.vault
        self.vault.remember(settings.default_api_key)
        self.vault.remember(settings.api_token)
        self.browser = PersistentCloudBrowser(
            profile_dir=settings.browser_profile_dir,
            headless=settings.browser_headless,
            executable_path=settings.browser_executable,
        )
        self.desktop = DesktopController()
        self.event_bus = EventBus(self.db)
        self.phone_bridge = PhoneBridgeHub(self.db)
        self.pc_bridge = PcBridgeHub(settings.workspace_dir)
        self.planner = CloudModelPlanner(settings, self.db)
        self.mcp_hub = McpHub(settings.data_dir / "mcp_servers.json", settings.workspace_dir, self.vault, settings.timezone)
        self.browser_use = BrowserUseBridge(self.browser, self.planner)
        self.dsh_bridge = DshBridge(settings, self.planner, self.mcp_hub)
        self.tunnel = RemoteTunnelManager(settings.data_dir, settings.port, settings.api_token)
        self.vault.remember(self.tunnel.ensure_token())
        self.runner = CloudRunManager(
            settings=settings,
            db=self.db,
            browser=self.browser,
            desktop=self.desktop,
            planner=self.planner,
            event_bus=self.event_bus,
            phone_bridge=self.phone_bridge,
            mcp_hub=self.mcp_hub,
            browser_use=self.browser_use,
            dsh_bridge=self.dsh_bridge,
            pc_bridge=self.pc_bridge,
        )
        self.scheduler = AutomationScheduler(self.db, self.runner)


# ---------- Pydantic Request Models ----------

class ProfileReq(BaseModel):
    profile_name: str | None = None
    profile_avatar_text: str | None = None
    profile_subtitle: str | None = None


class Appearance(BaseModel):
    model_config = {"extra": "forbid"}
    version: Literal[1] = 1
    family: Literal["ocean", "openbot"]
    avatar_id: Literal["mini","ray","star","shell","tako","jelly","dolphin","turtle","puffer","seahorse",
                       "seal","crab","whale-shark","clownfish","squid","penguin","bunny","cat","cloud","ghost","rocket"]
    body_color: str = Field(pattern=r"^#[a-fA-F0-9]{6}$")
    eye_color: str = Field(pattern=r"^#[a-fA-F0-9]{6}$")
    auto_eyes: bool = True
    expression: Literal["plain","happy","calm"] = "plain"
    energy: float = Field(default=0.8, ge=0, le=1)
    follow: bool = False

    def model_post_init(self, context):
        if (self.family == "openbot") != (self.avatar_id in {"bunny","cat","cloud","ghost","rocket"}):
            raise ValueError("avatar_family")


class BotOptions(BaseModel):
    appearance: Appearance | None = None
    memory: list[str] | None = None
    connected_apps: list[str] | None = None
    default_project_id: str | None = None
    auto_review: bool = True
    model_override: str = ""


class BotCreateReq(BotOptions):
    name: str
    shape: str = "circle"
    color: str = "#111111"
    eye_tilt: float = 0.0
    system_prompt: str = ""


class BotUpdateReq(BotOptions):
    expected_revision: int | None = Field(default=None, ge=0)
    name: str | None = None
    shape: str | None = None
    color: str | None = None
    eye_tilt: float | None = None
    system_prompt: str | None = None


class ThreadPatchReq(BaseModel):
    title: str | None = None
    pinned: bool | None = None
    archived: bool | None = None


class ThreadCreateReq(BaseModel):
    title: str = "新对话"
    bot_id: str = "bot-guide"


class VaultRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    category: Literal["generic", "api_key", "mcp_secret", "email", "website"] | None = None
    host_or_scope: str | None = Field(None, max_length=256)
    username: str | None = Field(None, max_length=256)
    secret: str | None = Field(None, max_length=8192)
    notes: str | None = Field(None, max_length=1000)


class VaultBlindFillReq(BaseModel):
    bot_id: str = "bot-guide"
    thread_id: str = ""
    message_id: str = ""
    vault_id: str = ""
    name: str = Field("", max_length=100)
    host_or_scope: str = Field("", max_length=256)
    username: str = Field("", max_length=256)
    password: str = Field("", max_length=8192)
    save_to_vault: bool = True
    submit: bool = True
    resume_takeover: bool = True


class CaptureQrReq(BaseModel):
    bot_id: str = "bot-guide"
    thread_id: str = ""
    caption: str = "登录二维码（点开放大或保存到相册即可扫码）"


class SkillAction(BaseModel):
    version: int
    bot_id: str
    parameters: dict[str, str] = Field(default_factory=dict)


class SkillPatch(BaseModel):
    version: int | None = None
    parameters_hint: str | None = None
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, max_length=1000)
    trigger_hints: str | None = Field(None, max_length=1000)
    steps_md: str | None = Field(None, max_length=50000)
    enabled: bool | None = None
    requires_approval: bool | None = None
    bot_ids: list[str] | None = None


class SkillCreate(SkillPatch):
    name: str = Field(min_length=1, max_length=80)
    steps_md: str = Field(min_length=1, max_length=50000)


class RecordingReq(BaseModel):
    thread_id: str | None = None
    name: str = Field(min_length=1, max_length=80)
    trace: list[dict[str, Any]] = Field(min_length=1, max_length=200)
    bot_ids: list[str] = Field(default_factory=list)


class SpeechReq(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    voice: str = Field("", max_length=100)


class VoiceTurnReq(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    thread_id: str
    bot_id: str


class MessageSendReq(BaseModel):
    intent: Literal["", "steer"] = ""
    expected_run_id: str | None = None
    text: str
    client_message_id: str | None = Field(default=None, min_length=1, max_length=128)
    attachments: list[str] = []


class EmailEditReq(BaseModel):
    revision: int
    to: str | None = None
    cc: str | None = None
    subject: str | None = None
    body: str | None = None
    attachment_paths: list[str] | None = None


class ApprovalResolveReq(BaseModel):
    revision: int | None = None
    decision: Literal["approved", "rejected"]
    note: str = ""


class ProjectPatchReq(BaseModel):
    name: str | None = Field(None, min_length=1)
    description: str | None = None
    color: str | None = None
    pinned_memory_md: str | None = None
    bot_ids: list[str] | None = None


class ArtifactPatchReq(BaseModel):
    name: str | None = Field(None, min_length=1)
    project_id: str | None = None


class RegisterReq(BaseModel):
    rel_path: str
    project_id: str | None = None


class ProjectThreadReq(BaseModel):
    bot_id: str | None = None
    title: str = "新对话"


class ProjectCreateReq(BaseModel):
    bot_ids: list[str] | None = None
    pinned_memory_md: str = ""
    name: str
    description: str = ""
    color: str = "#007AFF"


class ScheduleReq(BaseModel):
    schedule_label: str = ""
    schedule_cron: str = ""


class AutomationPatchReq(BaseModel):
    fast_mail: bool | None = None
    enabled: bool | None = None
    title: str | None = None
    schedule_cron: str | None = None
    schedule_label: str | None = None
    prompt: str | None = None
    notify_mode: Literal["always", "on_change"] | None = None


class MemoryCreateReq(BaseModel):
    fact: str
    scope: str = "global"
    scope_id: str = ""


class ConfigUpdateReq(BaseModel):
    ask_before_sensitive: bool | None = None
    notify_important_only: bool | None = None
    briefing_quiet: bool | None = None
    base_url: str | None = None
    model: str | None = None
    vision_model: str | None = None
    api_key: str | None = None
    shell_approval: bool | None = None
    browser_engine: str | None = None
    agent_engine: str | None = None
    imap_host: str | None = None
    imap_port: int | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    email_user: str | None = None
    email_pass: str | None = None


class McpServerUpsertReq(BaseModel):
    id: str | None = None
    name: str
    description: str = ""
    category: str = "扩展工具"
    transport: str = "stdio"  # "stdio" | "streamable-http"
    command: str = ""
    args: list[str] = []
    url: str = ""
    headers: dict[str, str] = {}
    env: dict[str, str] = {}
    enabled: bool = True


class McpToggleReq(BaseModel):
    enabled: bool


def create_app(settings: CloudSettings | None = None) -> FastAPI:
    private = os.getenv("GROKBOT_PRIVATE") == "1"
    cfg = settings or CloudSettings.from_env()
    with exclusive(cfg.data_dir):
        marker = Path(__file__).resolve().parents[1] / "snapshot-before-start"
        if private and settings is None and marker.is_file() and not os.environ.get("PYTEST_CURRENT_TEST"):
            from .maintenance import release_snapshot
            release_snapshot(cfg.data_dir, cfg.workspace_dir, marker.read_text().strip())
        container = AppContainer(cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        with exclusive(cfg.data_dir):
            async with running():
                yield

    @asynccontextmanager
    async def running():
        container.db.mark_interrupted_runs_on_startup()
        with contextlib.suppress(OSError, ValueError):
            await asyncio.to_thread(skills.sync)
        await asyncio.to_thread(container.db.reindex_all)
        if not private and not os.environ.get("PYTEST_CURRENT_TEST"):
            status = await asyncio.to_thread(container.tunnel.status)
            print("Pair (LAN, 5 min):", status["lan_pairing_code"], flush=True)
        container.scheduler.start()
        warmup_task = asyncio.create_task(container.mcp_hub.warmup_enabled())
        tunnel_boot_task: asyncio.Task[Any] | None = None
        if not private and os.environ.get("GROKBOT_AUTO_TUNNEL", "").lower() in ("1", "true", "yes"):
            async def _auto_tunnel():
                res = await container.tunnel.start_cloudflare_tunnel(wait_timeout=30.0)
                if res.get("ok"):
                    print("\n" + "=" * 62)
                    print("  [5G 远程穿透已就绪] 出门用 5G 也能安全直连这台电脑！")
                    print(f"  公网 HTTPS : {res.get('public_url')}")
                    print(f"  一键配对码 : {res.get('pairing_code')}")
                    print("  (在手机 App 设置页粘贴「一键配对码」即可自动填入并连接)")
                    print("=" * 62 + "\n", flush=True)
                else:
                    print(f"\n[5G 远程穿透启动失败] {res.get('error')}\n", flush=True)

            tunnel_boot_task = asyncio.create_task(_auto_tunnel())
        try:
            yield
        finally:
            if tunnel_boot_task is not None:
                tunnel_boot_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await tunnel_boot_task
            await container.tunnel.stop()
            warmup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await warmup_task
            await container.scheduler.stop()
            await container.runner.playbooks.close()
            await container.browser.shutdown()
            container.db.close()

    app = FastAPI(title="Phone Bot Persistent Cloud Computer", version="1.0.0", lifespan=lifespan)
    app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["https://localhost", "http://localhost", "capacitor://localhost"] if private else ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(ProtocolConflict)
    async def conflict(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": str(exc)}, status_code=409)

    def binding(token):
        return hashlib.sha256(token.encode()).hexdigest()[:32]

    sockets = weakref.WeakKeyDictionary()

    def valid(supplied):
        return bool(supplied) and (secrets.compare_digest(supplied.encode(), container.tunnel.active_token.encode())
                                   or bool(container.db.device_for(supplied)))

    def check_auth(request: Request) -> str:
        auth = request.headers.get("authorization", "")
        supplied = auth[7:].strip() if auth.lower().startswith("bearer ") else request.query_params.get("token", "")
        if not valid(supplied):
            raise HTTPException(401, "Invalid API token")
        return supplied

    @app.post("/api/pair")
    async def pair(payload: dict):
        device = str(payload.get("device_id") or "").strip()
        if not 0 < len(device) <= 128 or not container.tunnel.redeem(str(payload.get("code"))):
            raise HTTPException(401, "配对码无效或已过期，请重新获取")
        token = secrets.token_urlsafe(32)
        container.db.register_device(token, device)
        return {"token": token}

    @app.get("/api/devices")
    async def devices(current: str = Depends(check_auth)):
        return {"current": binding(current), "devices": container.db.devices()}

    @app.delete("/api/devices/{key}")
    async def revoke(key: str, current: str = Depends(check_auth)):
        if key == binding(current) or not container.db.revoke_device(key):
            raise HTTPException(409, "invalid_device")
        await disconnect_revoked()
        return {"ok": True}

    @app.post("/api/devices/reset")
    async def reset_devices(current: str = Depends(check_auth)):
        container.tunnel.reset_codes()
        container.db.reset_devices(current)
        await disconnect_revoked()
        return {"ok": True}

    async def disconnect_revoked():
        for socket, credential in list(sockets.items()):
            if not valid(credential):
                container.phone_bridge.unregister(socket)
                container.pc_bridge.unregister(socket)
                with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                    await socket.close(code=4401)

    @app.get("/api/attention", dependencies=[Depends(check_auth)])
    def attention():
        return container.db.attention()

    @app.post("/api/notifications/{nid}/read", dependencies=[Depends(check_auth)])
    def mark_read(nid: str):
        container.db.read_notification(nid)
        return {"ok": True}

    # ---------- Health & Bootstrap ----------

    @app.get("/api/diagnostics", dependencies=[Depends(check_auth)])
    async def diagnostics():
        from .diagnostics import run_checks
        return await run_checks(container)

    @app.get("/api/motion/{name}")
    def motion(name: str):
        path = Path(__file__).resolve().parents[2] / "desktop" / "motion" / name
        if name not in {"open-bot.js", "spec.js", "player.js"} or not path.is_file():
            raise HTTPException(404)
        data = path.read_bytes().replace(b"canvas.clientWidth * devicePixelRatio",
                                         b"canvas.clientWidth * Math.min(2,devicePixelRatio)")
        return Response(data, media_type="application/javascript", headers={"Cache-Control": "private,max-age=86400"})

    @app.get("/api/health", dependencies=[Depends(check_auth)])
    async def health():
        llm = container.planner.current_config()
        dsh = container.dsh_bridge.status()
        servers = container.mcp_hub.list_servers()
        enabled_mcp = [s for s in servers if s["enabled"]]
        return {
            "ok": True,
            "service": "grokbot-cloud-computer",
            "snapshot_verified": bool(private and marker.is_file() and
                (cfg.data_dir.parent / "backups" / marker.read_text().strip() / "verified.json").is_file()),
            "has_api_key": bool(llm["api_key"]),
            "model": llm["model"],
            "vision_model": llm["vision_model"],
            "browser_engine": container.db.get_setting("browser_engine", "browser_use"),
            "browser_use_available": container.browser_use.is_available(),
            **container.runner.engine_config(dsh),
            "dsh": dsh,
            "tunnel": container.tunnel.status(pairing=False),
            "mcp_enabled_count": len(enabled_mcp),
            "mcp_tools_count": sum(s["tool_count"] for s in enabled_mcp),
            "browser": container.browser.status_summary(),
            "phone_connected": container.phone_bridge.connected_count > 0,
            "pc_connected": container.pc_bridge.connected_count > 0,
            "workspace": str(cfg.workspace_dir),
        }

    def bot_details(bot):
        memories = [m for m in container.db.list_memories("bot", bot["id"]) if m["scope"] == "bot"]
        return {**bot, "auto_review": bool(bot["auto_review"]), "memories": memories,
                "memory": [m["fact"] for m in memories], "connected_apps": json.loads(bot["connected_apps_json"])}

    @app.get("/api/profile", dependencies=[Depends(check_auth)])
    def get_profile():
        name = container.db.get_setting("profile_name") or "个人工作站"
        subtitle = container.db.get_setting("profile_subtitle", "Phone Bot")
        return {"profile_name": name,
                "profile_avatar_text": container.db.get_setting("profile_avatar_text") or name[:2],
                "profile_subtitle": "Phone Bot" if (subtitle or "").casefold() == "grok bot" else subtitle}

    @app.put("/api/profile", dependencies=[Depends(check_auth)])
    def put_profile(req: ProfileReq):
        for key, value in req.model_dump(exclude_none=True).items():
            container.db.set_setting(key, value.strip())
        return get_profile()

    @app.get("/api/system/storage", dependencies=[Depends(check_auth)])
    def get_storage():
        return storage_summary(cfg)

    @app.post("/api/system/cleanup", dependencies=[Depends(check_auth)])
    def cleanup_storage():
        return cleanup(cfg, container.db)

    def policies():
        return {
            "ask_before_sensitive": container.db.get_setting("ask_before_sensitive", "true") == "true",
            "notify_important_only": container.db.get_setting("notify_important_only", "true") == "true",
            "briefing_quiet": container.db.get_setting("briefing_quiet", "false") == "true",
        }

    @app.get("/api/bootstrap", dependencies=[Depends(check_auth)])
    async def bootstrap(view: str = "full"):
        if view == "summary":
            result = container.db.summary()
            for run in result["active_runs"]:
                ctx = container.runner.active_run_for_thread(run["thread_id"])
                run["partial"] = ctx.partial[-1000:] if ctx else ""
            ids = {t["bot_id"]: t["id"] for t in result["threads"] if t["kind"] == "bot"}
            keys = ("id", "name", "shape", "color", "eye_tilt", "status", "status_text", "updated_at", "is_primary", "appearance", "appearance_revision")
            bots = [{**{k: b.get(k) for k in keys}, "thread_id": ids.get(b["id"])}
                    for b in container.db.list_bots()]
            return {**result, "workstation_id": container.db.get_setting("workstation_id"), "bots": bots, "profile": get_profile()}
        storage = await asyncio.to_thread(get_storage)
        seq = container.db.last_event_seq()
        active_runs = container.db.active_runs()
        for run in active_runs:
            ctx = container.runner.active_run_for_thread(run["thread_id"])
            run["partial"] = ctx.partial if ctx else ""
        bots = [bot_details(b) for b in container.db.list_bots()]
        messages_by_bot: dict[str, list[dict[str, Any]]] = {}
        for b in bots:
            th = container.db.ensure_bot_thread(b["id"])
            b["thread_id"] = th["id"]
            messages_by_bot[b["id"]] = container.db.list_messages(th["id"], limit=80)

        quick_threads = container.db.list_threads(kind="quick")
        project_threads = container.db.list_threads(kind="project")
        for qt in quick_threads + project_threads:
            qt["messages"] = container.db.list_messages(qt["id"], limit=60)

        llm = container.planner.current_config()
        return {
            "bots": bots,
            "workstation_id": container.db.get_setting("workstation_id"),
            "storage": storage,
            "profile": get_profile(),
            "messages_by_bot": messages_by_bot,
            "quick_threads": quick_threads,
            "project_threads": project_threads,
            "active_runs": active_runs,
            "last_seq": seq,
            "projects": container.db.list_projects(),
            "artifacts": container.db.list_artifacts(limit=100),
            "automations": container.db.list_automations(),
            "memories": container.db.list_memories(),
            "pending_approvals": container.db.list_pending_approvals(),
            "computer": container.browser.status_summary(),
            "mcp_servers": container.mcp_hub.list_servers(),
            "config": {
                "base_url": llm["base_url"],
                "model": llm["model"],
                "vision_model": llm["vision_model"],
                "has_api_key": bool(llm["api_key"]),
                **policies(),
                "shell_approval": container.db.get_setting("shell_approval", str(cfg.shell_approval_default).lower()) == "true",
                "browser_engine": container.db.get_setting("browser_engine", "browser_use"),
                "browser_use_available": container.browser_use.is_available(),
                **container.runner.engine_config(),
                "email_status": _email_status(container.db),
                "email_configured": _email_status(container.db) != "unconfigured",
            },
        }

    # ---------- Config ----------

    @app.get("/api/config", dependencies=[Depends(check_auth)])
    async def get_config():
        llm = container.planner.current_config()
        return {
            "base_url": llm["base_url"],
            "model": llm["model"],
            "vision_model": llm["vision_model"],
            "has_api_key": bool(llm["api_key"]),
            **policies(),
            "shell_approval": container.db.get_setting("shell_approval", str(cfg.shell_approval_default).lower()) == "true",
            "browser_engine": container.db.get_setting("browser_engine", "browser_use"),
            "browser_use_available": container.browser_use.is_available(),
            **container.runner.engine_config(),
            "tunnel": container.tunnel.status(pairing=False),
            "imap_host": container.db.get_setting("imap_host", ""),
            "smtp_host": container.db.get_setting("smtp_host", ""),
            "email_user": container.db.get_setting("email_user", ""),
            "email_status": _email_status(container.db),
            "email_configured": _email_status(container.db) != "unconfigured",
        }

    @app.put("/api/config", dependencies=[Depends(check_auth)])
    async def update_config(req: ConfigUpdateReq):
        if req.base_url is not None and req.base_url.strip():
            container.db.set_setting("llm_base_url", req.base_url.strip())
        if req.model is not None and req.model.strip():
            container.db.set_setting("llm_model", req.model.strip())
        if req.vision_model is not None and req.vision_model.strip():
            container.db.set_setting("llm_vision_model", req.vision_model.strip())
        if req.api_key is not None and req.api_key.strip():
            container.db.set_setting("llm_api_key", req.api_key.strip())
        for key in policies():
            value = getattr(req, key)
            if value is not None:
                container.db.set_setting(key, str(value).lower())
        if req.shell_approval is not None:
            container.db.set_setting("shell_approval", "true" if req.shell_approval else "false")
        if req.browser_engine is not None and req.browser_engine in ("browser_use", "builtin_cdp"):
            container.db.set_setting("browser_engine", req.browser_engine)
        if req.agent_engine is not None and req.agent_engine in ("native_mcp", "dsh"):
            container.db.set_setting("agent_engine", req.agent_engine)
        if any(getattr(req, key) is not None and str(getattr(req, key)).strip() != container.db.get_setting(key, "")
               for key in ("email_user", "imap_host", "smtp_host", "imap_port", "smtp_port")) or (req.email_pass or "").strip():
            container.db.set_setting("email_verified", "false")
        if req.imap_host is not None:
            container.db.set_setting("imap_host", req.imap_host.strip())
        if req.imap_port is not None:
            container.db.set_setting("imap_port", str(req.imap_port))
        if req.smtp_host is not None:
            container.db.set_setting("smtp_host", req.smtp_host.strip())
        if req.smtp_port is not None:
            container.db.set_setting("smtp_port", str(req.smtp_port))
        if req.email_user is not None:
            if req.email_user.strip() != container.db.get_setting("email_user", ""):
                container.db.set_setting("email_pass", "")
            container.db.set_setting("email_user", req.email_user.strip())
        if req.email_pass is not None and req.email_pass.strip():
            container.db.set_setting("email_pass", req.email_pass.strip())
        return await get_config()

    # ---------- Bots & Threads ----------

    @app.get("/api/bots", dependencies=[Depends(check_auth)])
    async def list_bots():
        return {"bots": [bot_details(b) for b in container.db.list_bots()]}

    @app.post("/api/bots", dependencies=[Depends(check_auth)])
    async def create_bot(req: BotCreateReq):
        # Legacy desktop replays creation without a client nonce. Do not silently
        # attach subsequent messages to an unrelated partner with the same name.
        if any(
            b["name"].strip() == req.name.strip() and b["shape"] == req.shape
            and b["color"].lower() == req.color.lower()
            and b["system_prompt"].strip() == req.system_prompt.strip()
            and (not req.appearance or req.appearance.model_dump() == b["appearance"])
            for b in container.db.list_bots()
        ):
            raise HTTPException(409, "相同配置的伙伴已存在，请打开已有伙伴或更改名称")
        bot = container.db.create_bot(**req.model_dump())
        bot["thread_id"] = f"thread-{bot['id']}"
        return {"bot": bot_details(bot)}

    @app.patch("/api/bots/{bot_id}", dependencies=[Depends(check_auth)])
    async def patch_bot(bot_id: str, req: BotUpdateReq):
        bot = container.db.update_bot(bot_id, **req.model_dump(exclude_unset=True))
        if not bot:
            raise HTTPException(status_code=404, detail="Bot not found")
        container.event_bus.publish("*", "bot.updated", {"bot_id": bot_id, "revision": bot["appearance_revision"]})
        return {"bot": bot_details(bot)}

    @app.delete("/api/bots/{bot_id}", dependencies=[Depends(check_auth)])
    async def delete_bot(bot_id: str):
        if any(run["bot_id"] == bot_id for run in container.db.active_runs()):
            raise HTTPException(409, "请先停止该机器人的任务")
        ok = container.db.delete_bot(bot_id)
        if not ok:
            raise HTTPException(status_code=400, detail="Cannot delete primary or unknown bot")
        return {"ok": True}

    @app.post("/api/threads", dependencies=[Depends(check_auth)])
    async def create_thread(req: ThreadCreateReq):
        if not container.db.get_bot(req.bot_id):
            raise HTTPException(404, "Bot not found")
        th = container.db.create_quick_thread(req.title, req.bot_id)
        container.event_bus.publish(th["id"], "thread.updated", {"thread": th})
        return {"thread": th}

    @app.get("/api/search", dependencies=[Depends(check_auth)])
    def search(q: str = Query(max_length=256), limit: int = Query(30, ge=1, le=100)):
        return container.db.search_all(q, limit)

    @app.get("/api/usage", dependencies=[Depends(check_auth)])
    def usage(days: int = Query(30, ge=1, le=3650)):
        return container.db.get_usage_summary(days)

    @app.patch("/api/threads/{thread_id}", dependencies=[Depends(check_auth)])
    async def patch_thread(thread_id: str, req: ThreadPatchReq):
        thread = container.db.update_thread(thread_id, **req.model_dump())
        if not thread:
            raise HTTPException(404, "Thread not found")
        container.event_bus.publish(thread_id, "thread.updated", {"thread": thread})
        return {"thread": thread}

    @app.delete("/api/threads/{thread_id}", dependencies=[Depends(check_auth)])
    async def delete_thread(thread_id: str):
        if container.runner.active_run_for_thread(thread_id):
            raise HTTPException(409, "请先停止当前任务")
        if not container.db.delete_thread(thread_id):
            raise HTTPException(404, "Thread not found")
        container.event_bus.publish(thread_id, "thread.deleted", {})
        return {"ok": True}

    @app.post("/api/threads/{thread_id}/clear", dependencies=[Depends(check_auth)])
    async def clear_thread(thread_id: str, confirm: bool = False):
        if not confirm:
            raise HTTPException(400, "请明确确认清空对话")
        if not container.db.get_thread(thread_id):
            raise HTTPException(404, "Thread not found")
        if container.runner.active_run_for_thread(thread_id) or any(
            run["thread_id"] == thread_id for run in container.db.active_runs()
        ):
            raise HTTPException(409, "请先停止当前任务")
        container.db.clear_thread_messages(thread_id)
        return {"ok": True}

    @app.get("/api/threads/{thread_id}/messages", dependencies=[Depends(check_auth)])
    async def get_thread_messages(thread_id: str, full: bool = False, limit: int = Query(40, ge=1, le=120),
                                  before_ts: float | None = None, before_id: str | None = None,
                                  around_id: str | None = None, after_id: str | None = None):
        if full:
            return {"messages": container.db.list_messages(thread_id, limit=-1)}
        if before_ts is not None and not before_id or sum(map(bool, (before_id, around_id, after_id))) > 1:
            raise HTTPException(400, "消息游标参数无效")
        try:
            return container.db.page(thread_id, limit, before_ts, before_id or after_id, around_id, bool(after_id))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/threads/{thread_id}/receipts/{nonce}", dependencies=[Depends(check_auth)])
    async def receipt(thread_id: str, nonce: str):
        return container.db.receipt(thread_id, nonce)

    @app.post("/api/threads/{thread_id}/messages")
    async def send_message(thread_id: str, req: MessageSendReq, current: str = Depends(check_auth)):
        source = binding(current)
        target = source if container.db.device_for(current) else ""
        return await submit(thread_id, req, source, target)

    async def submit(thread_id, req, source, target):
        th = container.db.get_thread(thread_id)
        if not th:
            if thread_id.startswith("thread-") and container.db.get_bot(thread_id[7:]):
                bot_id = thread_id[len("thread-") :]
                th = container.db.ensure_bot_thread(bot_id)
            else:
                raise HTTPException(status_code=404, detail="Thread not found")
        for aid in req.attachments:
            art = container.db.get_artifact(aid)
            if not art or (art["thread_id"] and art["thread_id"] != thread_id
                           and not (art["project_id"] and art["project_id"] == th["project_id"])):
                raise HTTPException(404, "unknown_attachment")
        res = await container.runner.submit_user_message(
            source=source, target=target, intent=req.intent, expected_run_id=req.expected_run_id,
            thread_id=th["id"],
            bot_id=th["bot_id"],
            text=req.text,
            attachments=req.attachments,
            client_message_id=req.client_message_id,
        )
        return res

    @app.post("/api/runs/{run_id}/cancel", dependencies=[Depends(check_auth)])
    async def cancel_run(run_id: str):
        ok = await container.runner.cancel_run(run_id)
        return {"ok": ok, "run_id": run_id}

    @app.get("/api/vault", dependencies=[Depends(check_auth)])
    def vault_list():
        return {"entries": container.vault.entries()}

    @app.get("/api/vault/matches", dependencies=[Depends(check_auth)])
    def vault_matches(url: str = Query(default=""), bot_id: str = Query(default="bot-guide")):
        target_url = url.strip() or container.browser.for_bot(bot_id).status_summary().get("url", "")
        return {"url": target_url, "entries": container.vault.list_website_logins(target_url)}

    @app.post("/api/vault/blind-fill", dependencies=[Depends(check_auth)])
    async def vault_blind_fill(req: VaultBlindFillReq):
        browser = container.browser.for_bot(req.bot_id)
        current_url = browser.status_summary().get("url", "")
        saved_entry = None
        if req.vault_id.strip():
            try:
                saved_entry, username, password = container.vault.resolve_login_for_fill(req.vault_id.strip(), current_url)
            except KeyError as exc:
                raise HTTPException(404, str(exc))
            except ValueError as exc:
                raise HTTPException(400, str(exc))
        else:
            username = req.username.strip()
            password = req.password
            if not password and not username:
                raise HTTPException(400, "请输入账号或密码")
            if password:
                container.vault.remember(password)
            if req.save_to_vault and password:
                try:
                    saved_entry = container.vault.save_website_login(
                        name=req.name.strip(),
                        host_or_scope=req.host_or_scope.strip() or current_url,
                        username=username,
                        password=password,
                    )
                except ValueError as exc:
                    raise HTTPException(400, str(exc))

        fill_res = await browser.blind_fill_credentials(
            "vault-inline",
            username=username,
            password=password,
            submit=req.submit,
            bypass_agent_lock=True,
        )
        resumed = False
        tid = req.thread_id.strip() or f"thread-{req.bot_id}"
        if (fill_res.get("ok") or saved_entry) and req.resume_takeover:
            resumed = container.runner.notify_vault_filled(
                tid,
                page={"url": fill_res.get("url", ""), "title": fill_res.get("title", "")},
                saved_entry=saved_entry,
            )
        if req.message_id.strip() and (fill_res.get("ok") or saved_entry):
            container.db.update_message(
                req.message_id.strip(),
                meta={
                    "secureStoreCard": {
                        "id": req.message_id.strip(),
                        "site_url": req.host_or_scope.strip() or current_url,
                        "domain": (saved_entry or {}).get("host_or_scope") or req.host_or_scope.strip() or current_url,
                        "account_hint": username,
                        "status": "saved",
                        "bot_id": req.bot_id,
                        "thread_id": tid,
                        "saved_entry_id": (saved_entry or {}).get("id", ""),
                    }
                },
            )
        return {
            "ok": bool(fill_res.get("ok") or saved_entry),
            "filled_username": bool(fill_res.get("filled_username")),
            "filled_password": bool(fill_res.get("filled_password")),
            "submitted": bool(fill_res.get("submitted")),
            "switched_to_password_tab": bool(fill_res.get("switched_to_password_tab")),
            "resumed": resumed,
            "url": fill_res.get("url", ""),
            "title": fill_res.get("title", ""),
            "saved_entry": saved_entry,
            "error": "" if fill_res.get("ok") else (
                f"密码已安全加密保存，但{fill_res.get('error', '当前页面暂未找到密码框')}（Bot 将自动继续尝试填入）"
                if saved_entry else fill_res.get("error", "")
            ),
        }

    @app.post("/api/computer/capture-qr", dependencies=[Depends(check_auth)])
    async def computer_capture_qr(req: CaptureQrReq):
        browser = container.browser.for_bot(req.bot_id)
        cap = await browser.capture_qr_png(bypass_agent_lock=True)
        tid = req.thread_id.strip() or f"thread-{req.bot_id}"
        previous = container.runner.tools.recent_qr(tid, cap["png_bytes"])
        if previous:
            return {"ok": True, "artifact": previous["meta"]["attachments"][0], "already_delivered": True,
                    "cropped": bool(cap.get("cropped")), "note": "同一张图已在聊天中", "message": previous}
        fname = short_id("qr") + ".png"
        out_path = container.runner.tools._safe_workspace_path(f"artifacts/{fname}")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(cap["png_bytes"])
        art = container.runner.tools.register_artifact(out_path, thread_id=tid, bot_id=req.bot_id)
        msg = container.db.add_message(
            thread_id=tid,
            bot_id=req.bot_id,
            role="bot",
            content=req.caption.strip() or cap.get("note", "登录二维码"),
            meta={"attachments": [art], "isInlineImage": True},
        )
        container.event_bus.publish(tid, "message.created", {"message": msg})
        return {"ok": True, "artifact": art, "cropped": bool(cap.get("cropped")), "note": cap.get("note", ""), "message": msg}

    def save_vault_entry(req, entry_id=None):
        try:
            return {"entry": container.vault.save(req.model_dump(exclude_none=True), entry_id)}
        except KeyError:
            raise HTTPException(404, "凭证不存在")
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.post("/api/vault", dependencies=[Depends(check_auth)])
    def vault_create(req: VaultRequest):
        return save_vault_entry(req)

    @app.patch("/api/vault/{entry_id}", dependencies=[Depends(check_auth)])
    def vault_edit(entry_id: str, req: VaultRequest):
        return save_vault_entry(req, entry_id)

    @app.delete("/api/vault/{entry_id}", dependencies=[Depends(check_auth)])
    def vault_delete(entry_id: str):
        try:
            container.vault.delete(entry_id)
            return {"ok": True}
        except KeyError:
            raise HTTPException(404, "凭证不存在")

    skills = container.runner.tools.skills

    @app.get("/api/skills", dependencies=[Depends(check_auth)])
    def list_skills(bot_id: str | None = None):
        return {"skills": skills.available(bot_id) if bot_id else skills.sync()}

    @app.post("/api/skills", dependencies=[Depends(check_auth)])
    def create_skill(req: SkillCreate):
        try:
            return {"skill": skills.save(req.model_dump(exclude_none=True))}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.patch("/api/skills/{skill_id}", dependencies=[Depends(check_auth)])
    def patch_skill(skill_id: str, req: SkillPatch):
        try:
            return {"skill": skills.save(req.model_dump(exclude_none=True), skill_id)}
        except KeyError as exc:
            raise HTTPException(404, "技能不存在") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.delete("/api/skills/{skill_id}", dependencies=[Depends(check_auth)])
    def delete_skill(skill_id: str):
        try:
            skills.delete(skill_id)
        except KeyError as exc:
            raise HTTPException(404, "技能不存在") from exc
        return {"ok": True}

    @app.post("/api/skills/from-recording", dependencies=[Depends(check_auth)])
    async def recording_skill(req: RecordingReq):
        try:
            bot_id = req.bot_ids[0] if req.bot_ids else "bot-guide"
            tid = req.thread_id or "thread-" + bot_id
            if (container.db.get_thread(tid) or {}).get("bot_id") != bot_id:
                raise HTTPException(400, "会话与机器人不匹配")
            skill = await skills.from_recording(container.runner.planner, req.name, req.trace, req.bot_ids)
            msg = container.db.add_message(tid, bot_id, "bot", "已保存示教草稿 · " + skill["name"],
                {"skillDraft": {k: skill[k] for k in ("id","name","version","parameters_hint")}})
            container.event_bus.publish(tid, "message.created", {"message": msg})
            return {"skill": skill}
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, "示教格式或名称无效，请检查是否重名") from exc

    @app.post("/api/skills/{skill_id}/{action}", dependencies=[Depends(check_auth)])
    async def skill_action(skill_id: str, action: Literal["trial", "activate"], req: SkillAction):
        row = next((s for s in skills.sync() if s["id"] == skill_id), None)
        if (not row or row["status"] != "draft" or row["version"] != req.version or
                not container.db.get_bot(req.bot_id) or (row["bot_ids"] and req.bot_id not in row["bot_ids"])):
            raise HTTPException(409, "请刷新技能版本并核对目标机器人")
        try:
            reason = await skills.check_recording(row, container.browser.for_bot(req.bot_id), req.parameters)
            result = "paused" if reason else ("activate" if action == "activate" else "passed")
            updated = container.db.skill_result(skill_id, req.version, result)
            return {"skill": updated, "reason": reason}
        except ApprovalConflict as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/voice/stt", dependencies=[Depends(check_auth)])
    async def stt(file: UploadFile = File(...)):
        data = await file.read(12 * 1024 * 1024 + 1)
        if len(data) > 12 * 1024 * 1024:
            raise HTTPException(413, "音频超过 12 MB")
        try:
            async with asyncio.timeout(3.5):
                text = await transcribe_audio(container.planner.current_config(), file.filename or "", data)
                if text:
                    return {"ok": True, "text": text}
        except Exception:
            pass
        return {"ok": False, "text": "", "fallback": "device", "error": "云端未能识别，请使用设备听写"}

    @app.post("/api/voice/tts", dependencies=[Depends(check_auth)])
    async def tts(req: SpeechReq):
        try:
            async with asyncio.timeout(5.5):
                data = await synthesize_speech(container.planner.current_config(), req.text, req.voice)
            return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
        except Exception as exc:
            raise HTTPException(503, "暂时无法合成语音，请使用设备朗读") from exc

    @app.post("/api/voice/turn", dependencies=[Depends(check_auth)])
    async def speak_turn(req: VoiceTurnReq):
        return await voice_turn(container.runner, req.thread_id, req.bot_id, req.text)

    @app.get("/api/voice/turn/{run_id}", dependencies=[Depends(check_auth)])
    async def voice_status(run_id: str):
        return turn_result(container.runner, run_id)

    # ---------- SSE Streams (with after_seq catchup!) ----------

    @app.get("/api/threads/{thread_id}/stream", dependencies=[Depends(check_auth)])
    async def stream_thread(
        thread_id: str,
        after_seq: int = Query(default=0),
        credential: str = Depends(check_auth),
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    ):
        start_seq = after_seq
        if last_event_id and last_event_id.isdigit():
            start_seq = max(start_seq, int(last_event_id))

        async def gen():
            async for ev in container.event_bus.subscribe(after_seq=start_seq, thread_id=thread_id):
                if not valid(credential):
                    return
                yield f"id: {ev['seq']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/events/stream", dependencies=[Depends(check_auth)])
    async def stream_all_events(after_seq: int = Query(default=0), credential: str = Depends(check_auth)):
        async def gen():
            async for ev in container.event_bus.subscribe(after_seq=after_seq, thread_id=None):
                if not valid(credential):
                    return
                yield f"id: {ev['seq']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ---------- Approvals ----------

    async def change_email(card, revision, fields):
        if not card or not isinstance(card["args"], dict) or card["args"].get("tool") != "email_send":
            raise HTTPException(404, "未找到邮件草稿")
        try:
            args = await asyncio.to_thread(container.runner.tools.email_draft, {**card["args"], **fields})
            updated = container.db.revise_email(card["id"], revision, args)
        except ApprovalConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(409, "附件无法读取，请重新选择") from exc
        if updated["revision"] != card["revision"]:
            container.event_bus.publish(card["thread_id"], "approval.updated", {"approval": updated}, card["run_id"])
        return updated

    @app.patch("/api/approvals/{approval_id}/draft", dependencies=[Depends(check_auth)])
    async def edit_draft(approval_id: str, req: EmailEditReq):
        card = container.db.get_approval(approval_id)
        return {"approval": await change_email(card, req.revision, req.model_dump(exclude_none=True, exclude={"revision"}))}

    @app.post("/api/approvals/{approval_id}/resolve", dependencies=[Depends(check_auth)])
    async def resolve_approval(approval_id: str, req: ApprovalResolveReq):
        try:
            card = container.db.get_approval(approval_id)
            if (card and card["kind"] == "send" and card["status"] == "pending"
                    and req.decision == "approved" and (card["expires_at"] or 0) > time.time()):
                updated = await change_email(card, req.revision, {})
                if updated["revision"] != req.revision:
                    raise ApprovalConflict("附件已变化，请核对新版草稿")
                if not updated["args"]["to"].strip():
                    raise HTTPException(422, "请填写收件人")
            appr = await container.runner.resolve_approval(approval_id, req.decision, req.note, req.revision)
        except ApprovalConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        if appr and appr["status"] == "expired":
            raise HTTPException(409, "任务已中断或审批已过期，请重新发起")
        if not appr:
            raise HTTPException(status_code=404, detail="Approval not found")
        return {"ok": True, "approval": appr}

    # ---------- File Uploads & Artifacts ----------

    def project_or_404(pid: str):
        project = container.db.get_project(pid)
        if not project:
            raise HTTPException(404, "项目不存在")
        return project

    def checked_path(rel: str):
        try:
            return workspace_path(cfg.workspace_dir, rel)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, "无效的工作区路径") from exc

    def file_or_404(aid: str):
        art = container.db.get_artifact(aid)
        if not art:
            raise HTTPException(404, "文件记录不存在")
        path = checked_path(art["rel_path"])
        if not path.is_file():
            raise HTTPException(404, "文件不存在")
        return art, path

    @app.get("/api/workspace/tree", dependencies=[Depends(check_auth)])
    def workspace_tree(subdir: str = ""):
        checked_path(subdir)
        return {"files": tree(cfg.workspace_dir, subdir, container.db.artifact_paths())}

    @app.post("/api/workspace/register", dependencies=[Depends(check_auth)])
    def register_file(req: RegisterReq):
        path = checked_path(req.rel_path)
        if not path.is_file():
            raise HTTPException(404, "工作区文件不存在")
        if req.project_id:
            project_or_404(req.project_id)
        if path.relative_to(cfg.workspace_dir.resolve()).as_posix() in container.db.artifact_paths():
            raise HTTPException(409, "文件已登记")
        return {"artifact": container.runner.tools.register_artifact(path, None, None, req.project_id)}

    @app.post("/api/uploads")
    async def upload_file(
        current: str = Depends(check_auth),
        upload_id: str | None = Query(default=None, min_length=1, max_length=160),
        file: UploadFile = File(...),
        thread_id: str | None = Query(default=None),
        bot_id: str | None = Query(default=None),
        project_id: str | None = Query(default=None),
    ):
        thread = container.db.get_thread(thread_id) if thread_id else None
        linked = (thread or {}).get("project_id")
        if linked and project_id and linked != project_id:
            raise HTTPException(400, "会话与项目不匹配")
        project_id = project_id or linked
        folder = project_or_404(project_id)["workspace_dir"] if project_id else "uploads"
        raw_name = Path(file.filename or "upload.bin").name
        unique_name = f"{secrets.token_hex(16)}_{raw_name}"
        dst = checked_path(f"{folder}/{unique_name}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        maximum = int(os.environ.get("GROKBOT_UPLOAD_MAX_MB", "100")) * 1024**2
        reserve = 16 * 1024**2
        if (file.size or 0) > maximum:
            raise HTTPException(413, "文件超过上传上限")
        if shutil.disk_usage(dst.parent).free < (file.size or 0) + reserve:
            raise HTTPException(507, "工作区磁盘空间不足")
        tmp = dst.with_name(dst.name + ".part")
        digest, size = hashlib.sha256(), 0
        try:
            with tmp.open("xb") as out:
                while chunk := await file.read(1024**2):
                    size += len(chunk)
                    if size > maximum:
                        raise HTTPException(413, "文件超过上传上限")
                    if shutil.disk_usage(dst.parent).free < len(chunk) + reserve:
                        raise HTTPException(507, "工作区磁盘空间不足")
                    digest.update(chunk)
                    await asyncio.to_thread(out.write, chunk)
            tmp.replace(dst)
        except OSError as exc:
            raise HTTPException(507, "工作区无法写入") from exc
        finally:
            tmp.unlink(missing_ok=True)
        mime = file.content_type or mimetypes.guess_type(raw_name)[0] or "application/octet-stream"
        sha = digest.hexdigest()
        rel = dst.relative_to(cfg.workspace_dir.resolve()).as_posix()
        ext = dst.suffix.lower()
        kind = "image" if mime.startswith("image/") else ("spreadsheet" if ext in (".xlsx", ".xls", ".csv") else "doc")
        fingerprint = hashlib.sha256(json.dumps([sha, raw_name, thread_id, bot_id, project_id, mime]).encode()).hexdigest()
        try:
            art = container.db.create_artifact(
                upload=(binding(current), upload_id, fingerprint) if upload_id else None,
                name=raw_name,
                project_id=project_id,
                excerpt=await asyncio.to_thread(excerpt, dst),
                rel_path=rel, mime_type=mime, size_bytes=size, sha256=sha,
                kind=kind, thread_id=thread_id, bot_id=bot_id,
            )
        except BaseException:
            dst.unlink(missing_ok=True)
            raise
        if art["rel_path"] != rel:
            dst.unlink(missing_ok=True)
        return art

    @app.get("/api/uploads/{artifact_id}", dependencies=[Depends(check_auth)])
    async def download_artifact(artifact_id: str):
        art, path = file_or_404(artifact_id)
        disp = "inline" if str(art["mime_type"]).startswith("image/") else "attachment"
        return FileResponse(path, media_type=art["mime_type"], filename=art["name"], content_disposition_type=disp)

    @app.get("/api/artifacts/{artifact_id}/versions", dependencies=[Depends(check_auth)])
    def versions(artifact_id: str):
        return {"artifacts": container.db.artifact_versions(artifact_id)}

    @app.get("/api/artifacts/{artifact_id}/preview", dependencies=[Depends(check_auth)])
    def file_preview(artifact_id: str):
        art, path = file_or_404(artifact_id)
        try:
            result = preview(path)
        except Exception as exc:
            raise HTTPException(422, "文件无法解析，请下载原文件") from exc
        if not art["excerpt"]:
            container.db.update_artifact(artifact_id, excerpt=result["text"][:400])
        return result

    @app.patch("/api/artifacts/{artifact_id}", dependencies=[Depends(check_auth)])
    def patch_artifact(artifact_id: str, req: ArtifactPatchReq):
        file_or_404(artifact_id)
        if req.project_id is not None:
            project_or_404(req.project_id)
        fields = req.model_dump(exclude_unset=True)
        if "name" in fields and (not req.name or req.name != Path(req.name).name or not req.name.strip()):
            raise HTTPException(422, "文件名无效")
        return {"artifact": container.db.update_artifact(artifact_id, **fields)}

    @app.delete("/api/artifacts/{artifact_id}", dependencies=[Depends(check_auth)])
    def delete_artifact(artifact_id: str, delete_file: bool = False):
        art = container.db.get_artifact(artifact_id)
        if not art:
            raise HTTPException(404, "文件记录不存在")
        path = checked_path(art["rel_path"]) if delete_file else None
        try:
            return {"ok": container.db.delete_artifact(artifact_id, path)}
        except (OSError, ValueError) as exc:
            raise HTTPException(409, "文件仍被引用或占用") from exc

    @app.get("/api/artifacts", dependencies=[Depends(check_auth)])
    async def list_artifacts():
        return {"artifacts": container.db.list_artifacts(limit=120)}

    # ---------- Projects, Automations, Memories ----------

    @app.get("/api/projects", dependencies=[Depends(check_auth)])
    async def list_projects():
        return {"projects": container.db.list_projects()}

    def check_bots(ids):
        if ids and any(not container.db.get_bot(bid) for bid in ids):
            raise HTTPException(422, "关联机器人不存在")

    @app.post("/api/projects", dependencies=[Depends(check_auth)])
    async def create_project(req: ProjectCreateReq):
        check_bots(req.bot_ids)
        checked_path("projects")
        proj = container.db.create_project(**req.model_dump())
        checked_path(proj["workspace_dir"]).mkdir(parents=True, exist_ok=True)
        return {"project": proj}

    @app.get("/api/projects/{project_id}", dependencies=[Depends(check_auth)])
    def project_detail(project_id: str):
        project = project_or_404(project_id)
        checked_path(project["workspace_dir"])
        return {
            "project": project,
            "bots": [bot_details(b) for b in container.db.list_bots() if b["id"] in project["bot_ids"]],
            "artifacts": container.db.project_artifacts(project_id),
            "files": tree(cfg.workspace_dir, project["workspace_dir"], container.db.artifact_paths(), True),
            "threads": [t for t in container.db.list_threads("project") if t["project_id"] == project_id],
        }

    @app.patch("/api/projects/{project_id}", dependencies=[Depends(check_auth)])
    async def patch_project(project_id: str, req: ProjectPatchReq):
        project_or_404(project_id)
        check_bots(req.bot_ids)
        return {"project": container.db.update_project(project_id, **req.model_dump(exclude_none=True))}

    @app.delete("/api/projects/{project_id}", dependencies=[Depends(check_auth)])
    async def delete_project(project_id: str):
        project_or_404(project_id)
        container.db.delete_project(project_id)
        return {"ok": True}

    @app.post("/api/projects/{project_id}/threads", dependencies=[Depends(check_auth)])
    async def project_thread(project_id: str, req: ProjectThreadReq):
        project = project_or_404(project_id)
        ids = project["bot_ids"]
        bot_id = req.bot_id or next(iter(ids), None)
        if not bot_id or bot_id not in ids or not container.db.get_bot(bot_id):
            raise HTTPException(422, "请先关联机器人")
        thread = container.db.create_project_thread(project_id, bot_id, req.title)
        container.event_bus.publish(thread["id"], "thread.updated", {"thread": thread})
        return {"thread": thread}

    @app.get("/api/automations", dependencies=[Depends(check_auth)])
    async def list_automations():
        return {"automations": container.db.list_automations()}

    def schedule_fields(label: str):
        try:
            return parse_schedule(label, cfg.timezone)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/automations/parse-schedule", dependencies=[Depends(check_auth)])
    async def preview_schedule(req: ScheduleReq):
        return schedule_fields(req.schedule_label or req.schedule_cron)

    @app.post("/api/automations", dependencies=[Depends(check_auth)])
    async def create_automation(req: AutomationCreateReq):
        if not container.db.get_bot(req.bot_id):
            raise HTTPException(404, "机器人不存在")
        try:
            fields = routine_fields(req, cfg.timezone)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        fields.pop("preview", None)
        auto = container.db.create_automation(**fields)
        container.scheduler.publish(auto["id"])
        return {"automation": auto}

    @app.patch("/api/automations/{auto_id}", dependencies=[Depends(check_auth)])
    async def patch_automation(auto_id: str, req: AutomationPatchReq):
        auto = container.db.get_automation(auto_id)
        if not auto:
            raise HTTPException(404, "任务不存在")
        fields = req.model_dump(exclude_none=True)
        if auto["trigger_type"] == "schedule" and ("schedule_label" in fields or "schedule_cron" in fields):
            fields.update(schedule_fields(req.schedule_label or req.schedule_cron or ""))
        if "fast_mail" in fields:
            if auto["trigger_type"] != "email_watcher":
                raise HTTPException(422, "只有邮件关注支持 30 秒检查")
            config = {**auto["trigger_config"], "fast_mail": fields.pop("fast_mail")}
            fields["trigger_config_json"] = json.dumps(config, ensure_ascii=False)
            auto = {**auto, "trigger_config": config}
        if "enabled" in fields or "trigger_config_json" in fields:
            fields["next_run_at"] = container.scheduler.next_time({**auto, **fields})
        auto = container.db.update_automation(auto_id, **fields)
        container.scheduler.publish(auto_id)
        return {"automation": auto}

    @app.post("/api/automations/{auto_id}/mail-review/{validity}/{uid}", dependencies=[Depends(check_auth)])
    async def review_mail(auto_id: str, validity: int, uid: int):
        from .scheduler import read_mail
        auto = container.db.get_automation(auto_id)
        if not auto or auto["trigger_type"] != "email_watcher":
            raise HTTPException(404, "邮件任务不存在")
        thread = container.db.ensure_bot_thread(auto["bot_id"])
        if not container.db.submission_run(thread["id"], f"auto:{auto_id}:mail:{validity}:{uid}"):
            raise HTTPException(404, "没有对应的历史邮件提醒")
        try:
            context = await asyncio.to_thread(read_mail, container.db, {}, (validity, uid))
        except Exception:
            raise HTTPException(502, "只读补查失败，请检查邮箱状态")
        if not context:
            raise HTTPException(404, "原邮件已不可用")
        try:
            return await container.scheduler.trigger_now(auto_id, context, f"review:{validity}:{uid}")
        except BlockingIOError:
            raise HTTPException(409, "请等待当前任务结束")

    @app.get("/api/automations/{auto_id}/runs", dependencies=[Depends(check_auth)])
    async def history(auto_id: str):
        return {"runs": container.db.automation_runs(auto_id)}

    async def trigger(auto_id: str, context: str = "", delivery_key: str = ""):
        try:
            res = await container.scheduler.trigger_now(auto_id, context, delivery_key)
        except BlockingIOError as exc:
            raise HTTPException(409, str(exc)) from exc
        if not res:
            raise HTTPException(404, "任务不存在")
        return {"ok": True, "run_id": res["run_id"]}

    @app.post("/api/hooks/{hook_token}")
    async def webhook(hook_token: str, payload: dict[str, Any],
                      delivery_id: str | None = Header(None, alias="X-Delivery-ID")):
        auto = container.db.get_webhook(hook_token)
        if not auto:
            raise HTTPException(404, "Hook not found")
        context = json.dumps(payload, ensure_ascii=False)
        if len(context) > 64000:
            raise HTTPException(413, "Webhook 数据过大")
        delivery = delivery_id or payload.get("delivery_id") or json.dumps(payload, sort_keys=True)
        return await trigger(auto["id"], context, "webhook:" + hashlib.sha256(str(delivery).encode()).hexdigest())

    @app.post("/api/automations/{auto_id}/run", dependencies=[Depends(check_auth)])
    async def run_automation_now(auto_id: str):
        return await trigger(auto_id)

    @app.delete("/api/automations/{auto_id}", dependencies=[Depends(check_auth)])
    async def delete_automation(auto_id: str):
        if not container.db.delete_automation(auto_id):
            raise HTTPException(404, "任务不存在")
        container.scheduler.publish(auto_id)
        return {"ok": True}

    @app.get("/api/memories", dependencies=[Depends(check_auth)])
    async def list_memories():
        return {"memories": container.db.list_memories()}

    @app.post("/api/memories", dependencies=[Depends(check_auth)])
    async def create_memory(req: MemoryCreateReq):
        return {"memory": container.db.save_memory(req.fact, req.scope, req.scope_id)}

    @app.delete("/api/memories/{memory_id}", dependencies=[Depends(check_auth)])
    async def delete_memory(memory_id: str):
        container.db.forget_memory(memory_id)
        return {"ok": True}

    # ---------- Pages 2.0 (Persistent Live Pages) ----------

    def _pages_store():
        from .pages_store import PagesStore
        return PagesStore(container.settings.data_dir / "pages.db")

    @app.get("/api/pages", dependencies=[Depends(check_auth)])
    async def list_pages(bot_id: str = "", limit: int = 50):
        return {"pages": _pages_store().list_pages(bot_id=bot_id, limit=limit)}

    @app.post("/api/pages", dependencies=[Depends(check_auth)])
    async def upsert_page(payload: dict[str, Any]):
        page = _pages_store().upsert_page(
            title=str(payload.get("title") or "未命名页面"),
            slug=str(payload.get("slug") or ""),
            page_id=str(payload.get("page_id") or ""),
            summary=str(payload.get("summary") or ""),
            sections=payload.get("sections") if isinstance(payload.get("sections"), list) else [],
            bot_id=str(payload.get("bot_id") or ""),
            thread_id=str(payload.get("thread_id") or ""),
            metadata=payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {},
            note=str(payload.get("note") or "API 更新"),
        )
        return {"page": page}

    @app.get("/api/pages/{page_id}", dependencies=[Depends(check_auth)])
    async def get_page(page_id: str):
        store = _pages_store()
        page = store.get_page(page_id)
        if not page:
            raise HTTPException(404, "页面不存在")
        page["revisions"] = store.list_revisions(page["id"])
        return {"page": page}

    # A browser's follow-up fetches do not inherit the WebView's bearer header.
    # Restrict each short-lived session to one page and recheck device revocation.
    page_sessions: dict[str, tuple[str, str, float]] = {}

    async def page_auth(request: Request, page_id: str):
        session = page_sessions.get(request.cookies.get("pw_page", ""))
        if session and session[0] == page_id and session[2] > time.monotonic() and valid(session[1]):
            if request.method == "GET" or request.headers.get("x-page-action") == "1":
                return None
        return check_auth(request)

    @app.get("/api/pages/{page_id}/view")
    async def view_page(page_id: str, token=Depends(page_auth)):
        from fastapi.responses import HTMLResponse
        store = _pages_store()
        page = store.get_page(page_id)
        if not page:
            raise HTTPException(404, "页面不存在")
        response = HTMLResponse(store.render_page_html(page), headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "SAMEORIGIN",
        })
        if token and all(c.isalnum() or c in "_-" for c in page_id) and page_id.isascii():
            now = time.monotonic()
            for key in [key for key, value in page_sessions.items() if value[2] <= now]:
                del page_sessions[key]
            if len(page_sessions) >= 128:
                page_sessions.pop(next(iter(page_sessions)))
            key = secrets.token_urlsafe(32)
            page_sessions[key] = (page_id, token, now + 900)
            response.set_cookie("pw_page", key, path=f"/api/pages/{page_id}/",
                                max_age=900, secure=True, httponly=True, samesite="strict")
        return response

    @app.post("/api/pages/{page_id}/comment", dependencies=[Depends(page_auth)])
    async def comment_page(page_id: str, payload: dict[str, Any]):
        try:
            cmt = _pages_store().add_comment(
                page_id,
                str(payload.get("body") or ""),
                section_id=str(payload.get("section_id") or ""),
                author=str(payload.get("author") or "user"),
            )
            return {"comment": cmt}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/pages/{page_id}/action", dependencies=[Depends(page_auth)])
    async def action_page(page_id: str, payload: dict[str, Any]):
        try:
            page = _pages_store().apply_action(
                page_id,
                str(payload.get("action") or ""),
                section_id=str(payload.get("section_id") or ""),
                item_id=str(payload.get("item_id") or ""),
                text=str(payload.get("text") or ""),
            )
            return {"page": page}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/pages/{page_id}/schedule", dependencies=[Depends(check_auth)])
    async def schedule_page(page_id: str, payload: dict[str, Any]):
        try:
            page = _pages_store().set_schedule(page_id, str(payload.get("schedule_cron") or payload.get("cron") or ""))
            return {"page": page}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc

    # ---------- Bot Template Market ----------

    @app.get("/api/templates", dependencies=[Depends(check_auth)])
    async def list_bot_templates(category: str = "", featured: bool = False, q: str = ""):
        from . import templates_catalog
        return {
            "templates": templates_catalog.list_templates(category=category, featured_only=featured, q=q),
            "categories": templates_catalog.categories(),
        }

    @app.get("/api/templates/export/{bot_id}", dependencies=[Depends(check_auth)])
    async def export_bot_template(bot_id: str):
        from . import templates_catalog
        bot = container.db.get_bot(bot_id)
        if not bot:
            raise HTTPException(404, "伙伴不存在")
        return {"template": templates_catalog.export_bot_template(bot, container.db.list_skills())}

    @app.get("/api/templates/{slug}", dependencies=[Depends(check_auth)])
    async def get_bot_template(slug: str):
        from . import templates_catalog
        tpl = templates_catalog.get_template(slug)
        if not tpl:
            raise HTTPException(404, "模板不存在")
        return {"template": tpl}

    @app.post("/api/templates/{slug}/import", dependencies=[Depends(check_auth)])
    async def import_bot_template(slug: str, payload: dict[str, Any] | None = None):
        from . import templates_catalog
        tpl = templates_catalog.get_template(slug)
        if not tpl:
            raise HTTPException(404, "模板不存在")
        overrides = payload or {}
        app_cfg = {**(tpl.get("appearance") or {}), **(overrides.get("appearance") or {})}
        bot = container.db.create_bot(
            name=str(overrides.get("name") or tpl["name"])[:40],
            shape=str(app_cfg.get("shape") or "circle"),
            color=str(app_cfg.get("color") or "#111111"),
            eye_tilt=float(app_cfg.get("eye_tilt") or 0.0),
            system_prompt=str(overrides.get("system_prompt") or tpl.get("system_prompt") or ""),
            connected_apps=list(tpl.get("required_connectors") or []),
            appearance=app_cfg,
        )
        installed_skills = []
        for sk in tpl.get("skills") or []:
            installed_skills.append(
                container.db.save_skill(
                    slug=f"{sk['slug']}-{bot['id'][-4:]}",
                    name=sk["name"],
                    description=sk.get("description", ""),
                    trigger_hints=sk.get("trigger_hints", ""),
                    steps_md=sk.get("steps_md", ""),
                    bot_ids=[bot["id"]],
                    source="template",
                )
            )
        return {"bot": bot, "skills": installed_skills, "template": tpl}

    # ---------- Standard MCP Server Hub ----------

    @app.get("/api/mcp/servers", dependencies=[Depends(check_auth)])
    async def list_mcp_servers():
        return {"servers": container.mcp_hub.list_servers()}

    @app.post("/api/mcp/servers", dependencies=[Depends(check_auth)])
    async def upsert_mcp_server(req: McpServerUpsertReq):
        saved = container.mcp_hub.upsert_server(req.model_dump())
        if saved.get("enabled"):
            probe = await container.mcp_hub.refresh_server(saved["id"], timeout_sec=25.0)
            return {"ok": probe["ok"], "server": probe["server"], "error": probe.get("error", "")}
        return {"ok": True, "server": saved}

    @app.patch("/api/mcp/servers/{server_id}/toggle", dependencies=[Depends(check_auth)])
    async def toggle_mcp_server(server_id: str, req: McpToggleReq):
        entry = container.mcp_hub.get_server(server_id)
        if not entry:
            raise HTTPException(status_code=404, detail="MCP server not found")
        saved = container.mcp_hub.upsert_server({"id": server_id, "enabled": req.enabled})
        if req.enabled:
            probe = await container.mcp_hub.refresh_server(server_id, timeout_sec=25.0)
            return {"ok": probe["ok"], "server": probe["server"], "error": probe.get("error", "")}
        return {"ok": True, "server": saved}

    @app.post("/api/mcp/servers/{server_id}/test", dependencies=[Depends(check_auth)])
    async def test_mcp_server(server_id: str):
        if not container.mcp_hub.get_server(server_id):
            raise HTTPException(status_code=404, detail="MCP server not found")
        return await container.mcp_hub.refresh_server(server_id, timeout_sec=30.0)

    @app.delete("/api/mcp/servers/{server_id}", dependencies=[Depends(check_auth)])
    async def delete_mcp_server(server_id: str):
        ok = container.mcp_hub.delete_server(server_id)
        if not ok:
            raise HTTPException(status_code=404, detail="MCP server not found")
        return {"ok": True}

    # ---------- Stage 3: DeepSeek Harness (DSH) Kernel & Stage 4: 5G Remote Tunnel ----------

    @app.get("/api/dsh/status", dependencies=[Depends(check_auth)])
    async def dsh_status():
        return container.dsh_bridge.status()

    @app.post("/api/dsh/install", dependencies=[Depends(check_auth)])
    async def dsh_install():
        return await container.dsh_bridge.install_local(timeout_sec=180.0)

    @app.get("/api/tunnel/status", dependencies=[Depends(check_auth)])
    async def tunnel_status(current: str = Depends(check_auth)):
        if private:
            origin = os.environ.get("GROKBOT_ORIGIN", "")
            if current != container.tunnel.active_token or not origin.startswith("https://"):
                raise HTTPException(403, "请通过管理通道签发")
            return {"pairing_code": container.tunnel.issue(origin)}
        return container.tunnel.status()

    @app.post("/api/tunnel/start", dependencies=[Depends(check_auth)])
    async def tunnel_start():
        if private:
            raise HTTPException(403, "private_only")
        return await container.tunnel.start_cloudflare_tunnel(wait_timeout=30.0)

    @app.post("/api/tunnel/stop", dependencies=[Depends(check_auth)])
    async def tunnel_stop():
        await container.tunnel.stop()
        return {"ok": True, **container.tunnel.status()}

    # ---------- Live Computer Screen & Exclusive Takeover WebSocket ----------

    @app.get("/api/models", dependencies=[Depends(check_auth)])
    async def list_models():
        models = await container.planner.list_available_models()
        cfg = container.planner.current_config()
        return {"models": models, "current_model": cfg["model"], "current_vision_model": cfg["vision_model"]}

    @app.get("/api/computer/status", dependencies=[Depends(check_auth)])
    async def computer_status():
        return {**container.browser.status_summary(), "desktop": container.desktop.status()}

    @app.websocket("/api/control")
    async def control_websocket(
        websocket: WebSocket,
        target: str = Query(default="browser"),
        thread_id: str | None = Query(default=None),
        takeover: bool = Query(default=False),
        bot_id: str | None = Query(default=None),
        token: str | None = Query(default=None),
    ):
        credential = token or websocket.headers.get("authorization", "").removeprefix("Bearer ")
        if not valid(credential):
            await websocket.close(code=4401)
            return

        sockets[websocket] = credential
        await serve_control(websocket, thread_id, bot_id, takeover, target, lambda: valid(credential))

    async def serve_control(websocket, thread_id, bot_id, takeover, target, authorized, desktop=None):
        from .zivora_compat import desktop_input
        await websocket.accept()
        thread = container.db.get_thread(thread_id) if thread_id else None
        selected = bot_id or (thread and thread["bot_id"]) or "bot-guide"
        if (thread_id and not thread) or not container.db.get_bot(selected) or (thread and thread["bot_id"] != selected):
            await websocket.close(code=4404)
            return
        browser = container.browser.for_bot(selected)
        owner_id = short_id("ctl")
        claimed = False
        cur_target = "desktop" if not private and target == "desktop" else "browser"
        quality_mode = "smooth"  # "smooth" (1280px, q=62) | "hd" (1600px, q=82)
        last_input_at = time.monotonic()
        last_frame_hash = ""
        frame_id = None
        frame_version = None
        force_frame_event = asyncio.Event()
        force_frame_event.set()

        async def push_frames():
            nonlocal last_frame_hash, frame_id, frame_version
            next_capture = 0.0
            while True:
                try:
                    # Coalesce control bursts without dropping the final forced frame.
                    await asyncio.sleep(max(0, next_capture - time.monotonic()))
                    next_capture = time.monotonic() + 0.20
                    max_w = 1600 if quality_mode == "hd" else 1180
                    jpeg_q = 80 if quality_mode == "hd" else 60
                    forced = force_frame_event.is_set()
                    force_frame_event.clear()

                    if cur_target == "desktop":
                        raw, fhash, w, h = await container.desktop.capture_frame(max_width=max_w, quality=jpeg_q)
                        if forced or fhash != last_frame_hash:
                            last_frame_hash = fhash
                            meta = {
                                "type": "frame_meta",
                                "target": "desktop",
                                "running": True,
                                "claimed": claimed,
                                "url": f"desktop://{container.desktop.status()['os'].lower()}",
                                "title": f"整台电脑桌面 ({w}×{h})",
                                "viewport": {"width": w, "height": h},
                                "cursor": container.desktop.status()["cursor"],
                            }
                            await websocket.send_json(meta)
                            await websocket.send_bytes(raw)
                    else:
                        raw = await browser.capture_frame(fmt="jpeg", quality=jpeg_q)
                        fhash = hashlib.sha256(raw).hexdigest()
                        if forced or fhash != last_frame_hash:
                            last_frame_hash = fhash
                            meta = browser.status_summary()
                            if not authorized():
                                return
                            meta.pop("cdp_url",None)
                            if desktop:
                                frame_id, frame_version = short_id("frame"), browser.handoff.version
                                await websocket.send_json({"type":"frame","frame_id":frame_id,
                                    "coord_width":browser.VIEWPORT_W,"coord_height":browser.VIEWPORT_H,
                                    "title":meta["title"],"url":meta["url"].split("?")[0].split("#")[0],
                                    "claimed":claimed,"state_version":frame_version})
                            else:
                                await websocket.send_json({"type": "frame_meta", "target": "browser", **meta, "claimed": claimed})
                            await websocket.send_bytes(raw)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    with contextlib.suppress(Exception):
                        await websocket.send_json({"type": "error", "error": str(exc)})

                # Adaptive ToDesk-style FPS: fast burst during active touch/mouse, low FPS when idle!
                since_input = time.monotonic() - last_input_at
                interval = 0.25 if since_input < 2.5 else (0.65 if claimed else 1.5)
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(force_frame_event.wait(), timeout=interval)

        if takeover:
            claimed = await browser.handoff.claim_human(owner_id)
            if not claimed:
                await websocket.send_json({"type": "closed", "reason": "云电脑正在被另一个设备接管"})
                await websocket.close()
                return

        recording_trace: list[dict] | None = None
        frame_task = asyncio.create_task(push_frames())
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(websocket.receive_json(), 1) if desktop else await websocket.receive_json()
                except asyncio.TimeoutError:
                    if authorized():
                        continue
                    await websocket.close(code=4401)
                    break
                if not authorized():
                    await websocket.close(code=4401)
                    break
                mtype = msg.get("type")
                if desktop:
                    if mtype not in {"ping","input","done","release"}:
                        await websocket.send_json({"type":"error","message":"不支持此操作"})
                        continue
                    if mtype == "input":
                        try:
                            if not claimed or not frame_id or msg.get("frame_id") != frame_id or frame_version != browser.handoff.version:
                                raise ValueError("请重新查看画面并接管")
                            msg = desktop_input(msg, browser.VIEWPORT_W, browser.VIEWPORT_H)
                        except (TypeError, ValueError) as exc:
                            await websocket.send_json({"type":"error","message":str(exc)})
                            continue
                    elif mtype == "done":
                        msg = {"thread_id":thread_id,"run_id":desktop[0]}

                if mtype == "ping":
                    await websocket.send_json({"type": "pong", "ts": msg.get("ts")})

                elif mtype == "record_start":
                    if cur_target != "browser" or not claimed:
                        await websocket.send_json({"type": "error", "error": "仅限接管中的独立浏览器示教"})
                    else:
                        recording_trace = []
                        await websocket.send_json({"type": "record_started"})

                elif mtype == "record_stop":
                    await websocket.send_json({"type": "record_stopped", "trace": recording_trace or []})
                    recording_trace = None

                elif mtype == "switch_target":
                    recording_trace = None
                    nxt = "desktop" if not private and msg.get("target") == "desktop" else "browser"
                    if nxt != cur_target:
                        cur_target = nxt
                        last_frame_hash = ""
                        last_input_at = time.monotonic()
                        force_frame_event.set()
                    await websocket.send_json({"type": "target_switched", "target": cur_target})

                elif mtype == "set_quality":
                    quality_mode = "hd" if msg.get("quality") == "hd" else "smooth"
                    last_frame_hash = ""
                    force_frame_event.set()

                elif mtype == "claim":
                    if not claimed:
                        claimed = await browser.handoff.claim_human(owner_id)
                        if not claimed:
                            await websocket.send_json({"type": "error", "error": "云电脑正在被另一个客户端接管"})
                        else:
                            last_input_at = time.monotonic()
                            force_frame_event.set()
                            await websocket.send_json({"type": "claimed", "state_version": browser.handoff.version})

                elif mtype in ("release", "done", "handback"):
                    recording_trace = None
                    explicit = claimed and mtype != "release"
                    if claimed:
                        browser.handoff.release_human(owner_id)
                        claimed = False
                    error = None
                    if explicit and (not desktop or desktop[1]):
                        if thread_id and msg.get("thread_id") == thread_id:
                            error = await container.runner.verify_handback(thread_id, msg.get("run_id"))
                        elif msg.get("run_id"):
                            error = "交还的对话不匹配"
                    if desktop:
                        handed = explicit and desktop[1] and not error
                        await websocket.send_json({"type":"handed_back" if handed else "error" if error else "released",
                                                   "message":error or ""})
                        break
                    await websocket.send_json({"type": "released", "done": explicit and not error,
                                               "error": error, "state_version": browser.handoff.version})

                elif mtype == "input":
                    if not claimed:
                        await websocket.send_json({"type": "error", "error": "请先接管电脑"})
                        continue
                    last_input_at = time.monotonic()
                    if cur_target == "desktop":
                        res = await container.desktop.inject_input(msg)
                    else:
                        action = None
                        if recording_trace is not None:
                            action = await browser.record_action(msg, len(recording_trace) + 1)
                        res = await browser.human_input(msg)
                        if action and res.get("ok") and recording_trace is not None:
                            recording_trace.append(action)
                            if len(recording_trace) >= 200:
                                await websocket.send_json({"type": "record_stopped", "trace": recording_trace})
                                recording_trace = None
                    await websocket.send_json({"type": "input_ack", **({"ok":bool(res.get("ok"))} if desktop else res)})
                    force_frame_event.set()
        except WebSocketDisconnect:
            pass
        finally:
            frame_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await frame_task
            if claimed:
                browser.handoff.release_human(owner_id)

    # ---------- Bidirectional Android Phone Bridge WebSocket ----------

    @app.websocket("/api/phone-bridge")
    async def phone_bridge_ws(websocket: WebSocket, token: str | None = Query(default=None)):
        credential = token or websocket.headers.get("authorization", "").removeprefix("Bearer ")
        if not valid(credential):
            await websocket.close(code=4401)
            return
        sockets[websocket] = credential
        await websocket.accept()
        try:
            hello = await asyncio.wait_for(websocket.receive_json(), 10)
            if (not isinstance(hello, dict) or hello.get("type") != "hello"
                    or hello.get("platform") not in ("android", "web")
                    or not isinstance(hello.get("accessibility_enabled"), bool)
                    or not all(isinstance(hello.get(k), str) and 0 < len(hello[k].strip()) <= 128
                               for k in ("device_id", "app_version"))):
                await websocket.close(code=4400)
                return
            if not valid(credential) or container.db.device_for(credential) not in (None, hello["device_id"]):
                await websocket.close(code=4401)
                return
            hello["binding"] = binding(credential) if container.db.device_for(credential) else "legacy:" + hello["device_id"]
            container.phone_bridge.register(websocket, hello)
            if hello["platform"] == "android":
                await container.phone_bridge.replay(websocket)
            while True:
                msg = await websocket.receive_json()
                if msg.get("type") == "notification_ack" and hello["platform"] == "android":
                    container.db.ack_notification(str(msg.get("id")), hello["device_id"])
                elif msg.get("type") == "phone_tool_response":
                    container.phone_bridge.resolve_phone_response(websocket, str(msg.get("command_id", "")),
                                                                   msg.get("result"))
                elif msg.get("type") == "capabilities" and isinstance(msg.get("accessibility_enabled"), bool):
                    hello["accessibility_enabled"] = msg["accessibility_enabled"]
        except (WebSocketDisconnect, TimeoutError, ValueError):
            pass
        finally:
            container.phone_bridge.unregister(websocket)

    # ---------- Reverse Windows PC Local File Bridge (Desktop & Documents) ----------

    @app.get("/api/pc-bridge/status", dependencies=[Depends(check_auth)])
    async def pc_bridge_status():
        return container.pc_bridge.status()

    @app.post("/api/pc-bridge/push/{transfer_id}")
    async def pc_bridge_push(
        transfer_id: str,
        file: UploadFile = File(...),
        current: str = Depends(check_auth),
    ):
        caller_binding = binding(current) if container.db.device_for(current) else "legacy:pc"
        tr = container.pc_bridge.validate_transfer(transfer_id, caller_binding)
        if not tr:
            raise HTTPException(404, "无效或已过期的文件传输任务")
        dest_dir: Path = tr["dest_dir"]
        dest_dir.mkdir(parents=True, exist_ok=True)
        fname = safe_dest_filename(file.filename or tr.get("expected_name") or "pc_file")
        dest = (dest_dir / fname).resolve()
        if dest_dir.resolve() not in dest.parents:
            raise HTTPException(400, "非法文件名")
        total = 0
        try:
            with dest.open("wb") as out:
                while True:
                    chunk = await file.read(131072)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_TRANSFER_BYTES:
                        raise HTTPException(413, "文件超过 35MB 大小限制")
                    out.write(chunk)
            if total == 0:
                raise HTTPException(400, "文件为空")
        except HTTPException as exc:
            dest.unlink(missing_ok=True)
            container.pc_bridge.fail_transfer(transfer_id, str(exc.detail))
            raise
        except Exception:
            dest.unlink(missing_ok=True)
            container.pc_bridge.fail_transfer(transfer_id, "云端接收文件失败")
            raise HTTPException(500, "云端接收文件失败")
        container.pc_bridge.complete_transfer(transfer_id, dest, total)
        return {"ok": True, "name": dest.name, "size_bytes": total}

    @app.websocket("/api/pc-bridge")
    async def pc_bridge_ws(websocket: WebSocket, token: str | None = Query(default=None)):
        credential = token or websocket.headers.get("authorization", "").removeprefix("Bearer ")
        if not valid(credential):
            await websocket.close(code=4401)
            return
        sockets[websocket] = credential
        await websocket.accept()
        try:
            hello = await asyncio.wait_for(websocket.receive_json(), 10)
            if (not isinstance(hello, dict) or hello.get("type") != "hello"
                    or hello.get("platform") != "windows"
                    or not isinstance(hello.get("pc_id"), str) or not (0 < len(hello["pc_id"].strip()) <= 128)):
                await websocket.close(code=4400)
                return
            if not valid(credential):
                await websocket.close(code=4401)
                return
            hello["binding"] = binding(credential) if container.db.device_for(credential) else "legacy:pc"
            container.pc_bridge.register(websocket, hello)
            await websocket.send_json({"type": "hello_ack", "ok": True, "roots": ["desktop", "documents"]})
            while True:
                msg = await websocket.receive_json()
                mtype = msg.get("type")
                if mtype == "ping":
                    await websocket.send_json({"type": "pong", "ts": msg.get("ts")})
                elif mtype in ("pc_search_result", "pc_fetch_result"):
                    container.pc_bridge.resolve_response(websocket, str(msg.get("command_id", "")), msg.get("result"))
        except (WebSocketDisconnect, TimeoutError, ValueError):
            pass
        finally:
            container.pc_bridge.unregister(websocket)

    # Optional same-origin static frontend serving (when dist/ exists)
    if os.getenv("GROKBOT_DESKTOP") == "1":
        from .zivora_compat import mount
        mount(app, container, check_auth=check_auth, binding=binding, submit=submit, upload=upload_file,
              download=download_artifact, control=serve_control, create_thread=create_thread, create_bot=create_bot,
              patch_bot=patch_bot, resolve=resolve_approval, skills=list_skills, servers=list_mcp_servers,
              models=dict(create=BotCreateReq,edit=BotUpdateReq,thread=ThreadCreateReq,
                          message=MessageSendReq,approval=ApprovalResolveReq))

    if cfg.web_dist_dir and cfg.web_dist_dir.is_dir():
        assets_dir = cfg.web_dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        async def spa_fallback(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            cand = (cfg.web_dist_dir / full_path).resolve()
            if full_path and cfg.web_dist_dir.resolve() in cand.parents and cand.is_file():
                return FileResponse(cand)
            return FileResponse(cfg.web_dist_dir / "index.html")

    return app


app = create_app()
