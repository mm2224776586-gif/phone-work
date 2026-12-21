"""Private desktop projection. One process owns pair codes, sessions and the station."""
import asyncio
import hashlib
import json
import os
import secrets
import time
from collections import deque

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

BASE = "/zivora-api"
COOKIE = "pw_desktop"


def project(row, fields):
    return {key: row[key] for key in fields.split() if key in row}


def artifact(row):
    refs = json.loads(row.get("source_refs_json") or "[]")
    return {**project(row, "id name kind size_bytes thread_id project_id created_at version series_id"),
            "revision": row.get("version") or 1, "mime": row.get("mime_type"), "size": row.get("size_bytes"), "digest": row.get("sha256"),
            "parent_id": refs[0] if refs else None}


def message(row):
    meta = row.get("meta") or {}
    return {"id": row["id"], "status":"completed", "text": row["content"], "created_at": row["created_at"],
            "role": "user" if row["role"] == "user" else "assistant",
            "files": [artifact(f) for f in meta.get("attachments", []) if isinstance(f, dict) and f.get("id")]}


def _email_list(raw) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return [x.strip() for x in str(raw or "").replace(";", ",").split(",") if x.strip()]


def project_messages(row):
    meta = row.get("meta") or {}
    items = []
    for idx, cmp in enumerate(meta.get("comparisons") or []):
        if isinstance(cmp, dict) and cmp.get("options"):
            items.append({
                "id": f"{row['id']}:cmp:{idx}",
                "kind": "openmuse.comparison",
                "data": cmp,
                "status": "completed",
                "text": str(cmp.get("title") or ""),
                "created_at": row["created_at"],
                "role": "assistant",
                "files": [],
            })
    for idx, sch in enumerate(meta.get("schedules") or []):
        if isinstance(sch, dict) and sch.get("blocks"):
            items.append({
                "id": f"{row['id']}:sch:{idx}",
                "kind": "openmuse.schedule_card",
                "data": sch,
                "status": "completed",
                "text": str(sch.get("title") or "本周日程表"),
                "created_at": row["created_at"],
                "role": "assistant",
                "files": [],
            })
    for idx, rc in enumerate(meta.get("richcards") or []):
        if isinstance(rc, dict) and rc.get("content") and rc.get("cards"):
            items.append({
                "id": f"{row['id']}:rc:{idx}",
                "kind": "openmuse.richcard",
                "data": rc,
                "status": "completed",
                "text": str(rc.get("content") or ""),
                "created_at": row["created_at"],
                "role": "assistant",
                "files": [],
            })
    # Project email approvals/drafts into Phone Bot native `openmuse.email_draft` cards
    appr = meta.get("approvalCard")
    if isinstance(appr, dict) and isinstance(appr.get("args"), dict) and appr["args"].get("tool") == "email_send":
        args = appr["args"]
        status_map = {"pending": "editable", "approved": "sent", "rejected": "discarded", "expired": "discarded"}
        status = status_map.get(str(appr.get("status") or "pending"), "editable")
        draft = {
            "from": str(args.get("from") or args.get("sender") or os.getenv("GROKBOT_SMTP_FROM", "me@phonework.local")),
            "to": _email_list(args.get("to")),
            "cc": _email_list(args.get("cc")),
            "bcc": _email_list(args.get("bcc")),
            "subject": str(args.get("subject") or ""),
            "body": str(args.get("body") or ""),
        }
        items.append({
            "id": f"{row['id']}:mail",
            "kind": "openmuse.email_draft",
            "data": {
                "draft": draft,
                "groupId": str(appr.get("id") or row["id"]),
                "status": status,
                "route": {"platform": "email", "providerIdentifier": "smtp"},
                "verified": {"platform": "email", "sendingAddress": draft["from"]},
            },
            "status": "completed",
            "text": f"邮件草稿 · {draft['subject']}",
            "created_at": row["created_at"],
            "role": "assistant",
            "files": [],
        })
    items.append(message(row))
    return items


def desktop_input(msg, width, height):
    action = msg.get("action")
    if action in ("left_click", "right_click", "mouse_move"):
        x, y = msg.get("x"), msg.get("y")
        if type(x) is int and type(y) is int and 0 <= x < width and 0 <= y < height:
            return {"action": {"left_click":"click", "right_click":"rightclick", "mouse_move":"move"}[action],
                    "nx": x / width, "ny": y / height}
    if action == "left_click_drag":
        sx, sy, x, y = msg.get("startX"), msg.get("startY"), msg.get("x"), msg.get("y")
        if (type(sx) is int and type(sy) is int and type(x) is int and type(y) is int
                and 0 <= sx < width and 0 <= sy < height and 0 <= x < width and 0 <= y < height):
            out = {
                "action": "drag",
                "nx1": sx / width, "ny1": sy / height,
                "nx2": x / width, "ny2": y / height,
            }
            raw_pts = msg.get("points")
            if isinstance(raw_pts, list) and raw_pts:
                pts = []
                for item in raw_pts[:80]:
                    if (isinstance(item, list) and 2 <= len(item) <= 3
                            and type(item[0]) is int and type(item[1]) is int
                            and 0 <= item[0] < width and 0 <= item[1] < height):
                        dt = item[2] if len(item) == 3 and isinstance(item[2], (int, float)) else 18
                        pts.append([item[0] / width, item[1] / height, max(5, min(120, int(dt)))])
                if pts:
                    out["points"] = pts
            return out
    if action == "scroll":
        vectors = {"up":(0,-1),"down":(0,1),"left":(-1,0),"right":(1,0)}
        direction = msg.get("direction")
        amount = msg.get("amount", 1)
        if direction in vectors and type(amount) is int and amount > 0:
            x,y = vectors[direction]
            return {"action":"scroll","dx":x*min(amount,8)*120,"dy":y*min(amount,8)*120}
    text = msg.get("text")
    if action == "type" and isinstance(text,str) and 0 < len(text) <= 4000:
        return {"action":"type","text":text}
    if action == "key":
        keys = {k.lower():k for k in ("Enter","Backspace","Tab","Escape","Delete","Home","End")}
        keys.update({k.lower():"Arrow"+k for k in ("Up","Down","Left","Right")})
        if text in keys:
            return {"action":"key","key":keys[text]}
    raise ValueError("无效或不支持的输入")


def mount(app, c, *, check_auth, binding, submit, upload, download, control, create_thread, create_bot,
          patch_bot, resolve, skills, servers, models):
    from pydantic import ValidationError
    origin = os.environ["GROKBOT_ORIGIN"].rstrip("/")
    db, runner = c.db, c.runner
    router = APIRouter(prefix=BASE)
    sessions, codes, attempts = db.desktop_sessions(time.time()), {}, {}
    digest = lambda raw: hashlib.sha256(raw.encode()).hexdigest()

    def devices():
        return {d["id"] for d in db.devices()}

    def alive(s):
        return bool(s and s["expires"] > time.time() and s["owner"] in devices()
                    and sessions.get(s["key"]) is s)

    def limit(key, count):
        now = time.monotonic()
        bucket = attempts.setdefault(key, deque())
        while bucket and bucket[0] < now - 120:
            bucket.popleft()
        if len(bucket) >= count:
            raise HTTPException(429, "请稍后重试")
        bucket.append(now)

    @app.post("/api/devices/desktop-code")
    async def issue(current: str = Depends(check_auth)):
        owner = binding(current)
        if owner not in devices():
            raise HTTPException(403, "请从已配对手机签发")
        limit(owner, 5)
        code = f"{secrets.randbelow(1000000):06d}"
        codes.clear()
        codes[digest(code)] = [owner, time.monotonic()+120, 5]
        return {"code":code,"expires_in":120}

    @app.get("/api/devices/desktops")
    async def desktops(current: str = Depends(check_auth)):
        return {"sessions":[{"id":s["id"],"created_at":s["created"]} for s in sessions.values()
                            if s["owner"] == binding(current) and alive(s)]}

    @app.delete("/api/devices/desktops/{sid}")
    async def revoke(sid: str, current: str = Depends(check_auth)):
        for key, s in list(sessions.items()):
            if s["id"] == sid and s["owner"] == binding(current):
                db.drop_desktop(key)
                sessions.pop(key)
                return {"ok":True}
        raise HTTPException(404)

    @router.post("/auth/pair")
    async def pair(req: Request, response: Response, body: dict):
        if req.headers.get("origin") != origin:
            raise HTTPException(403)
        limit(req.client.host, 10)
        entry = codes.pop(digest(str(body.get("code",""))), None)
        if not entry or entry[1] <= time.monotonic() or entry[0] not in devices():
            for pending in codes.values():
                pending[2] -= 1
                if pending[2] == 0:
                    codes.clear()
                    break
            raise HTTPException(401, "配对码无效或过期")
        for key, s in list(sessions.items()):
            if not alive(s):
                db.drop_desktop(key)
                sessions.pop(key)
        raw = secrets.token_urlsafe(32)
        key = digest(raw)
        sessions[key] = dict(key=key, owner=entry[0], expires=time.time()+28800,
                             created=time.time(), id=secrets.token_hex(16))
        db.save_desktop(sessions[key])
        response.set_cookie(COOKIE, raw, secure=True, httponly=True, samesite="lax", path=BASE, max_age=28800)
        response.headers["Cache-Control"] = "no-store"
        return {"ok": True}

    def identify(conn):
        raw = conn.cookies.get(COOKIE, "")
        s = sessions.get(digest(raw))
        if s:
            s["csrf"] = digest("csrf:" + raw)
        return s if alive(s) else None

    async def auth(req: Request, response: Response):
        s = identify(req)
        if not s:
            raise HTTPException(401)
        response.headers["Cache-Control"] = "no-store"
        if req.method != "GET" and (req.headers.get("origin") != origin or
                                     not secrets.compare_digest(req.headers.get("x-csrf-token",""),s["csrf"])):
            raise HTTPException(403)
        return s

    def thread(tid):
        th = db.get_thread(tid)
        if not th or not db.get_bot(th["bot_id"]):
            raise HTTPException(404, "unknown_chat")
        return th

    def parse(name, fields):
        try:
            return models[name].model_validate(fields)
        except ValidationError:
            raise HTTPException(422, "invalid_fields")

    @router.get("/me")
    async def me(s=Depends(auth)):
        return {"user":{"id":db.get_setting("workstation_id"),"name":"个人工作站"},"csrf":s["csrf"],
                "session_id":s["id"],"capabilities":["chat","browser","library"]}

    @router.post("/pc-bridge/token")
    async def issue_pc_bridge_token(body: dict | None = None, s=Depends(auth)):
        name = str((body or {}).get("device_id") or "windows-pc-bridge").strip()[:120] or "windows-pc-bridge"
        token = secrets.token_urlsafe(32)
        db.register_device(token, name)
        return {"ok": True, "token": token, "device_id": name}

    @router.get("/pc-bridge/status")
    async def desktop_pc_bridge_status(s=Depends(auth)):
        return c.pc_bridge.status()

    @router.post("/auth/logout")
    async def logout(response: Response, s=Depends(auth)):
        db.drop_desktop(s["key"])
        sessions.pop(s["key"],None)
        response.delete_cookie(COOKIE,path=BASE,secure=True,httponly=True)
        return {"ok":True}

    fields = "name shape color eye_tilt appearance expected_revision instructions"
    def profile(body):
        values = project(body, fields)
        if "instructions" in values:
            values["system_prompt"] = values.pop("instructions")
        return values
    def bot(row):
        return {**project(row, fields+" id is_primary appearance_revision status updated_at"), "instructions":row.get("system_prompt","")}

    @router.get("/bots")
    async def bots(s=Depends(auth)):
        return {"bots":[bot(b) for b in db.list_bots()]}

    @router.post("/bots")
    async def add_bot(body:dict,s=Depends(auth)):
        return bot((await create_bot(parse("create",profile(body))))["bot"])

    @router.patch("/bots/{bid}")
    async def edit_bot(bid:str,body:dict,s=Depends(auth)):
        if not body or body.keys() - set(fields.split()):
            raise HTTPException(403)
        return bot((await patch_bot(bid,parse("edit",profile(body))))["bot"])

    def state(tid):
        ctx = runner.active_run_for_thread(tid)
        requests = []
        for a in db.list_pending_approvals(tid):
            data = {"title":a["title"], "question":a["title"], "reason":a["description"][:300]}
            if a["kind"] == "send":
                draft = a["args"]
                data["mail"] = {**project(draft, "to cc subject body"),
                                "files":[v["name"] for v in draft.get("attachments", [])]}
                data["question"] = "核对邮件 · " + (draft.get("subject") or "无主题") + " · " + draft.get("to","")
            requests.append({"id":a["id"]+"."+str(a["revision"]), "type":"Approval",
                             "created_at":a["created_at"],"data":data})
        if ctx and ctx.waiting_takeover and ctx.takeover_reason and ctx.takeover_reason != "secure_credential":
            requests.append({"id":ctx.handoff_id,"type":"Takeover","data":{"target":"browser","reason":ctx.takeover_reason}})
        run = db.get_run(ctx.run_id) if ctx else {}
        return {"activity":"waiting" if requests else "running" if ctx else "idle", "requests":requests,
                "run_id":ctx.run_id if ctx else None,"progress":run.get("active_tool",""),
                "engine_used":run.get("engine_used")}

    @router.get("/chats")
    async def chats(s=Depends(auth)):
        return {"chats":[{**t,"activity":state(t["id"])["activity"]} for t in db.summary()["threads"] if not t["archived"]]}

    @router.post("/chats")
    async def add_chat(body:dict,s=Depends(auth)):
        return (await create_thread(parse("thread",body)))["thread"]

    @router.patch("/chats/{tid}")
    async def rename(tid:str,body:dict,s=Depends(auth)):
        thread(tid)
        if set(body) != {"title"} or not isinstance(body["title"],str) or not body["title"].strip():
            raise HTTPException(422)
        updated = db.update_thread(tid,title=body["title"].strip()[:120])
        c.event_bus.publish(tid,"thread.updated",{"thread":updated})
        return updated

    @router.get("/chats/{tid}/status")
    async def status(tid:str,s=Depends(auth)):
        thread(tid)
        return state(tid)

    @router.post("/chats/{tid}/read")
    async def read(tid:str,s=Depends(auth)):
        thread(tid)
        last = db.list_messages(tid,limit=1)
        if last:
            db.set_setting("read:"+s["id"]+":"+tid,last[-1]["id"])
        return {"message_id":last[-1]["id"] if last else None}

    @router.post("/chats/{tid}/messages")
    async def send(tid:str,body:dict,s=Depends(auth)):
        thread(tid)
        req = parse("message",body)
        if not req.client_message_id:
            raise HTTPException(422,"missing_nonce")
        result = await submit(tid,req,s["id"],s["owner"])
        return {"message_id":result["message"]["id"],**project(result,"mode run_id replayed")}

    @router.get("/chats/{tid}/receipts/{nonce}")
    async def receipt(tid:str,nonce:str,s=Depends(auth)):
        thread(tid)
        return db.receipt(tid,nonce)

    @router.post("/chats/{tid}/stop")
    async def stop(tid:str,body:dict,s=Depends(auth)):
        thread(tid)
        ctx = runner.active_run_for_thread(tid)
        if not ctx or ctx.run_id != body.get("run_id") or not await runner.cancel_run(ctx.run_id):
            raise HTTPException(409,"stale_run")
        return {"ok":True}

    @router.post("/chats/{tid}/requests/{rid}")
    async def answer(tid:str,rid:str,body:dict,s=Depends(auth)):
        thread(tid)
        aid,_,revision = rid.rpartition(".")
        card = db.get_approval(aid)
        choice = body.get("value",{})
        approved = choice.get("approved") if isinstance(choice,dict) else None
        if (not card or card["thread_id"] != tid or (card["kind"] == "send" and approved and choice.get("reviewed") != rid) or type(approved) is not bool
                or str(card["revision"]) != revision or card["status"] != "pending"):
            raise HTTPException(409,"stale_request")
        await resolve(aid,parse("approval",dict(decision="approved" if approved else "rejected",revision=int(revision))))
        return {"ok":True}

    @router.post("/uploads")
    async def add_file(upload_id:str,chat_id:str,file:UploadFile=File(...),s=Depends(auth)):
        th = thread(chat_id)
        if not 1 <= len(upload_id) <= 160:
            raise HTTPException(422)
        return artifact(await upload(current=s["id"],upload_id=upload_id,file=file,thread_id=chat_id,
                                     bot_id=th["bot_id"],project_id=None))

    @router.get("/uploads/{aid}")
    async def file(aid:str,s=Depends(auth)):
        item = db.get_artifact(aid)
        if not item or not item.get("thread_id"):
            raise HTTPException(404)
        thread(item["thread_id"])
        response = await download(aid)
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/search")
    async def search(q:str,s=Depends(auth)):
        if not 1 <= len(q.strip()) <= 128:
            raise HTTPException(400)
        allowed = {t["id"] for t in db.list_threads()}
        return {"hits":[project(hit, "id thread_id thread_title snippet")
                        for hit in db.search_all(q)["messages"] if hit["thread_id"] in allowed]}

    @router.get("/chats/{tid}/around/{mid}")
    async def around(tid:str,mid:str,s=Depends(auth)):
        thread(tid)
        try:
            rows = db.page(tid, 9, around_id=mid)["messages"]
        except ValueError:
            raise HTTPException(404)
        return {"messages":[project(row, "id role content") for row in rows]}

    @router.get("/library")
    async def library(chat_id:str|None=None,s=Depends(auth)):
        if chat_id:
            thread(chat_id)
        allowed = {t["id"] for t in db.list_threads()}
        return {"artifacts":[artifact(a) for a in db.list_artifacts(500)
                             if a["thread_id"] in allowed and (not chat_id or a["thread_id"]==chat_id)]}

    @router.get("/skills")
    async def get_skills(s=Depends(auth)):
        return {"skills":[project(i,"id name description") for i in skills()["skills"]]}

    @router.get("/mcp/servers")
    async def mcp(s=Depends(auth)):
        return {"servers":[project(i,"id name enabled") for i in (await servers())["servers"]]}

    @router.get("/activity")
    async def activity(s=Depends(auth)):
        return {"activity":db.summary()["active_runs"],"scheduled":[]}

    # Optional desktop catalogs have no enabled entries in this release.
    @router.get("/connectors")
    async def connectors(s=Depends(auth)):
        return {"connectors":[]}

    @router.get("/plugins")
    async def plugins(s=Depends(auth)):
        return {"plugins":[],"installs":[]}

    @router.get("/routines")
    async def routines(s=Depends(auth)):
        return {"routines":[]}

    @router.get("/memory/week")
    async def week(s=Depends(auth)):
        return {"personal_plans":[]}

    def snapshot(tid):
        seq = db.last_event_seq()
        projected = []
        for m in db.list_messages(tid, limit=200):
            projected.extend(project_messages(m))
        return {"type":"snapshot", "seq":seq, "chatId":tid, **state(tid),
                "messages":projected}

    def stream(s, tid=None):
        def packet(seq, data):
            return f"id: {seq}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        async def events():
            initial = snapshot(tid) if tid else {"type":"hello","seq":db.last_event_seq()}
            yield packet(initial["seq"],initial)
            # subscribe replays durable rows after this watermark before reading the live queue.
            async for ev in c.event_bus.subscribe(initial["seq"], tid):
                if not alive(s):
                    return
                kind, seq = ev["type"], ev["seq"]
                if kind == "ping":
                    yield ": keepalive\n\n"
                elif kind != "message.delta":
                    if not tid:
                        action = "task-stopped" if kind == "run.cancelled" else "chats" if kind.startswith(("thread","bot","message")) else "activity"
                        yield packet(seq,{"type":action,"chat_id":ev["thread_id"]})
                    elif kind.startswith("message.") and ev["payload"].get("message"):
                        for item in project_messages(ev["payload"]["message"]):
                            yield packet(seq, {"type":"message", "message":item})
                    elif kind.startswith(("run.","approval.","takeover.")) or kind == "resync_required":
                        if kind == "run.step":
                            continue
                        if kind == "run.steps.updated":
                            run = runner.active_run_for_thread(tid)
                            if run and run.run_id == ev["run_id"]:
                                step = (ev["payload"].get("steps") or [{}])[-1]
                                yield packet(seq, {"type":"progress", "run_id":run.run_id,
                                                   "progress":str(step.get("label",""))[:160]})
                            continue
                        yield packet(seq,snapshot(tid))
        return StreamingResponse(events(),media_type="text/event-stream",headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})

    @router.get("/events")
    async def events(s=Depends(auth)):
        return stream(s)

    @router.get("/chats/{tid}/stream")
    async def chat_stream(tid:str,s=Depends(auth)):
        thread(tid)
        return stream(s,tid)

    @router.get("/chats/{tid}/last-screen")
    async def last_screen(tid:str,s=Depends(auth)):
        browser = c.browser.for_bot(thread(tid)["bot_id"])
        if not browser.is_running:
            raise HTTPException(404)
        frame = await browser.capture_frame(fmt="jpeg",quality=80)
        if not alive(s):
            raise HTTPException(401)
        return Response(frame,media_type="image/jpeg",headers={"Cache-Control":"no-store","X-Captured-At":str(time.time())})

    @router.post("/control/wake/{tid}")
    async def wake(tid:str,s=Depends(auth)):
        browser = c.browser.for_bot(thread(tid)["bot_id"])
        await browser.ensure_started()
        return {"available":browser.is_running}

    @router.get("/control/status/{tid}")
    async def computer(tid:str,s=Depends(auth)):
        browser = c.browser.for_bot(thread(tid)["bot_id"])
        return {"available":True,"browser":"running" if browser.is_running else "idle",
                "claimed":browser.handoff.human_active}

    @router.websocket("/control")
    async def screen(ws:WebSocket):
        q = ws.query_params
        s = identify(ws)
        tid, mode = q.get("chat_id"), q.get("mode")
        th = db.get_thread(tid) if tid else None
        if (not s or ws.headers.get("origin") != origin or not th or mode not in ("control","watch")
                or q.get("target","browser") != "browser"):
            await ws.close(code=4403)
            return
        browser = c.browser.for_bot(th["bot_id"])
        def waiting():
            ctx = runner.active_run_for_thread(tid)
            return ctx.handoff_id if ctx and ctx.waiting_takeover and ctx.takeover_reason else None

        request_id = q.get("request_id")
        if mode == "control" and request_id != waiting():
            await ws.close(code=4409)
            return
        ctx = runner.active_run_for_thread(tid)
        rid = ctx.run_id if ctx else None
        def valid():
            if not alive(s) or not db.get_thread(tid):
                return False
            active = runner.active_run_for_thread(tid)
            return mode == "watch" or (request_id == waiting() and rid == (active.run_id if active else None))

        await control(ws,tid,th["bot_id"],mode=="control","browser",valid,
                      desktop=(rid,request_id) if mode=="control" else (None,None))

    app.include_router(router)
