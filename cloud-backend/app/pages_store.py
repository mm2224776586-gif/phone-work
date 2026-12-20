"""Pages 2.0: Persistent live HTML pages with version history, section comments, and interactive actions."""
from __future__ import annotations

from contextlib import closing, contextmanager
import html
import json
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


def _slugify(text: str) -> str:
    clean = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", (text or "").strip().lower()).strip("-")
    return (clean[:48] or f"page-{secrets.token_hex(3)}").strip("-")


class PagesStore:
    """Lightweight SQLite store for persistent live Pages."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    @contextmanager
    def _connection(self):
        # SQLite's transaction context alone leaves the Windows file handle open.
        with self._lock, closing(sqlite3.connect(str(self.db_path))) as conn:
            conn.row_factory = sqlite3.Row
            with conn:
                yield conn

    def _init_schema(self) -> None:
        with self._connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS pages (
                    id TEXT PRIMARY KEY,
                    slug TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    sections_json TEXT NOT NULL DEFAULT '[]',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    version INTEGER NOT NULL DEFAULT 1,
                    bot_id TEXT NOT NULL DEFAULT '',
                    thread_id TEXT NOT NULL DEFAULT '',
                    schedule_cron TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS page_revisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    page_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    sections_json TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS page_comments (
                    id TEXT PRIMARY KEY,
                    page_id TEXT NOT NULL,
                    section_id TEXT NOT NULL DEFAULT '',
                    author TEXT NOT NULL DEFAULT 'user',
                    body TEXT NOT NULL,
                    resolved INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                """
            )

    @staticmethod
    def _row_to_page(row: sqlite3.Row, *, comments: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        sections = json.loads(row["sections_json"] or "[]")
        metadata = json.loads(row["metadata_json"] or "{}")
        out: dict[str, Any] = {
            "id": row["id"],
            "slug": row["slug"],
            "title": row["title"],
            "summary": row["summary"],
            "sections": sections,
            "metadata": metadata,
            "version": int(row["version"]),
            "bot_id": row["bot_id"],
            "thread_id": row["thread_id"],
            "schedule_cron": row["schedule_cron"],
            "updated_at": float(row["updated_at"]),
            "created_at": float(row["created_at"]),
            "view_url": f"/api/pages/{row['id']}/view",
        }
        if comments is not None:
            out["comments"] = comments
        return out

    def _normalize_sections(self, sections: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for idx, sec in enumerate(sections or []):
            if not isinstance(sec, dict):
                continue
            sid = str(sec.get("id") or f"sec-{idx + 1}").strip()[:48]
            heading = str(sec.get("heading") or sec.get("title") or f"区块 {idx + 1}").strip()[:120]
            body = str(sec.get("body") or sec.get("content") or "").strip()[:8000]
            items_raw = sec.get("items") or []
            items: list[dict[str, Any]] = []
            if isinstance(items_raw, list):
                for j, it in enumerate(items_raw[:100]):
                    if isinstance(it, str):
                        items.append({"id": f"{sid}-item-{j + 1}", "text": it.strip()[:400], "done": False})
                    elif isinstance(it, dict):
                        items.append({
                            "id": str(it.get("id") or f"{sid}-item-{j + 1}")[:48],
                            "text": str(it.get("text") or it.get("title") or "").strip()[:400],
                            "done": bool(it.get("done", False)),
                        })
            normalized.append({"id": sid, "heading": heading, "body": body, "items": items})
        return normalized

    def upsert_page(
        self,
        *,
        title: str,
        summary: str = "",
        sections: list[dict[str, Any]] | None = None,
        slug: str = "",
        page_id: str = "",
        bot_id: str = "",
        thread_id: str = "",
        metadata: dict[str, Any] | None = None,
        note: str = "更新内容",
    ) -> dict[str, Any]:
        ts = time.time()
        clean_title = (title or "未命名页面").strip()[:120]
        clean_summary = (summary or "").strip()[:600]
        norm_sections = self._normalize_sections(sections)
        sections_json = json.dumps(norm_sections, ensure_ascii=False)
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        target_slug = _slugify(slug or clean_title)

        with self._connection() as conn:
            existing = None
            if page_id:
                existing = conn.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
            if not existing and target_slug:
                existing = conn.execute("SELECT * FROM pages WHERE slug = ?", (target_slug,)).fetchone()

            if existing:
                pid = existing["id"]
                new_ver = int(existing["version"]) + 1
                conn.execute(
                    """
                    UPDATE pages
                    SET title=?, summary=?, sections_json=?, metadata_json=?, version=?,
                        bot_id=COALESCE(NULLIF(?, ''), bot_id),
                        thread_id=COALESCE(NULLIF(?, ''), thread_id),
                        updated_at=?
                    WHERE id=?
                    """,
                    (clean_title, clean_summary, sections_json, meta_json, new_ver, bot_id, thread_id, ts, pid),
                )
            else:
                pid = page_id or f"pg_{secrets.token_hex(6)}"
                new_ver = 1
                # Ensure unique slug if collision
                base_slug = target_slug
                suffix = 1
                while conn.execute("SELECT 1 FROM pages WHERE slug = ?", (target_slug,)).fetchone():
                    suffix += 1
                    target_slug = f"{base_slug}-{suffix}"
                conn.execute(
                    """
                    INSERT INTO pages (id, slug, title, summary, sections_json, metadata_json, version, bot_id, thread_id, updated_at, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (pid, target_slug, clean_title, clean_summary, sections_json, meta_json, new_ver, bot_id, thread_id, ts, ts),
                )

            conn.execute(
                """
                INSERT INTO page_revisions (page_id, version, title, summary, sections_json, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (pid, new_ver, clean_title, clean_summary, sections_json, (note or "")[:200], ts),
            )
            row = conn.execute("SELECT * FROM pages WHERE id = ?", (pid,)).fetchone()
        return self._row_to_page(row, comments=self.list_comments(pid))

    def get_page(self, page_id_or_slug: str) -> dict[str, Any] | None:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM pages WHERE id = ? OR slug = ?",
                (page_id_or_slug, page_id_or_slug),
            ).fetchone()
        if not row:
            return None
        return self._row_to_page(row, comments=self.list_comments(row["id"]))

    def list_pages(self, *, bot_id: str = "", limit: int = 50) -> list[dict[str, Any]]:
        with self._connection() as conn:
            if bot_id:
                rows = conn.execute(
                    "SELECT * FROM pages WHERE bot_id = ? ORDER BY updated_at DESC LIMIT ?",
                    (bot_id, max(1, min(limit, 200))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM pages ORDER BY updated_at DESC LIMIT ?",
                    (max(1, min(limit, 200)),),
                ).fetchall()
        return [self._row_to_page(r) for r in rows]

    def list_revisions(self, page_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT id, page_id, version, title, summary, note, created_at FROM page_revisions WHERE page_id = ? ORDER BY version DESC LIMIT ?",
                (page_id, max(1, min(limit, 100))),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_comments(self, page_id: str) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM page_comments WHERE page_id = ? ORDER BY created_at DESC LIMIT 100",
                (page_id,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "page_id": r["page_id"],
                "section_id": r["section_id"],
                "author": r["author"],
                "body": r["body"],
                "resolved": bool(r["resolved"]),
                "created_at": float(r["created_at"]),
            }
            for r in rows
        ]

    def add_comment(self, page_id: str, body: str, *, section_id: str = "", author: str = "user") -> dict[str, Any]:
        page = self.get_page(page_id)
        if not page:
            raise KeyError("页面不存在")
        clean_body = (body or "").strip()[:1000]
        if not clean_body:
            raise ValueError("评论内容不能为空")
        cid = f"cmt_{secrets.token_hex(5)}"
        ts = time.time()
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO page_comments (id, page_id, section_id, author, body, resolved, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
                (cid, page["id"], (section_id or "").strip()[:48], (author or "user")[:32], clean_body, ts),
            )
        return {
            "id": cid,
            "page_id": page["id"],
            "section_id": (section_id or "").strip()[:48],
            "author": (author or "user")[:32],
            "body": clean_body,
            "resolved": False,
            "created_at": ts,
        }

    def set_schedule(self, page_id: str, schedule_cron: str) -> dict[str, Any]:
        page = self.get_page(page_id)
        if not page:
            raise KeyError("页面不存在")
        cron = (schedule_cron or "").strip()[:64]
        with self._connection() as conn:
            conn.execute(
                "UPDATE pages SET schedule_cron = ?, updated_at = ? WHERE id = ?",
                (cron, time.time(), page["id"]),
            )
        updated = self.get_page(page["id"])
        assert updated is not None
        return updated

    def apply_action(
        self,
        page_id: str,
        action: str,
        *,
        section_id: str = "",
        item_id: str = "",
        text: str = "",
    ) -> dict[str, Any]:
        page = self.get_page(page_id)
        if not page:
            raise KeyError("页面不存在")
        sections = page["sections"]
        if not sections:
            sections = [{"id": "sec-1", "heading": "记录", "body": "", "items": []}]
        target_sec = next((s for s in sections if s["id"] == section_id), sections[0])
        act = (action or "").strip().lower()
        note = ""
        if act == "toggle_item":
            for it in target_sec.get("items", []):
                if it.get("id") == item_id:
                    it["done"] = not bool(it.get("done", False))
                    note = f"切换待办: {it.get('text', '')[:30]}"
                    break
        elif act == "append_item":
            clean_text = (text or "").strip()[:400]
            if not clean_text:
                raise ValueError("内容不能为空")
            target_sec.setdefault("items", []).append({
                "id": f"{target_sec['id']}-item-{secrets.token_hex(3)}",
                "text": clean_text,
                "done": False,
            })
            note = f"新增条目: {clean_text[:30]}"
        elif act == "resolve_comment":
            with self._connection() as conn:
                conn.execute("UPDATE page_comments SET resolved = 1 WHERE id = ? AND page_id = ?", (item_id, page["id"]))
            return self.get_page(page["id"]) or page
        else:
            raise ValueError(f"不支持的页面操作: {act}")

        return self.upsert_page(
            page_id=page["id"],
            slug=page["slug"],
            title=page["title"],
            summary=page["summary"],
            sections=sections,
            metadata=page["metadata"],
            note=note or act,
        )

    def render_page_html(self, page: dict[str, Any]) -> str:
        """Render a clean, Grok-minimal dark live HTML page with section comments & inline actions."""
        esc = html.escape
        title = esc(str(page["title"]))
        summary = esc(str(page.get("summary") or ""))
        ver = int(page.get("version") or 1)
        sched = esc(str(page.get("schedule_cron") or ""))
        updated_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(page.get("updated_at") or time.time())))

        comments_by_sec: dict[str, list[dict[str, Any]]] = {}
        for c in page.get("comments") or []:
            comments_by_sec.setdefault(c.get("section_id") or "", []).append(c)

        sections_html: list[str] = []
        for sec in page.get("sections") or []:
            sid = esc(str(sec.get("id") or ""))
            heading = esc(str(sec.get("heading") or ""))
            body = esc(str(sec.get("body") or "")).replace("\n", "<br>")
            items_html = []
            for it in sec.get("items") or []:
                iid = esc(str(it.get("id") or ""))
                done = bool(it.get("done", False))
                cls = "item done" if done else "item"
                checked = "checked" if done else ""
                items_html.append(
                    f'<label class="{cls}">'
                    f'<input type="checkbox" {checked} data-item="{iid}" onchange="toggleItem(this.closest(&quot;section&quot;).dataset.section,this.dataset.item)" />'
                    f'<span>{esc(str(it.get("text") or ""))}</span>'
                    f"</label>"
                )
            sec_comments = comments_by_sec.get(sec.get("id") or "", [])
            cmt_html = "".join(
                f'<div class="cmt"><span class="cmt-body">{esc(c["body"])}</span></div>'
                for c in sec_comments
            )
            sections_html.append(
                f'<section class="card" data-section="{sid}">'
                f'<div class="card-head"><h2>{heading}</h2></div>'
                + (f'<p class="body">{body}</p>' if body else "")
                + (f'<div class="items">{"".join(items_html)}</div>' if items_html else "")
                + f'<div class="add-row">'
                  f'<input type="text" id="add-{sid}" placeholder="追加条目…" />'
                  f'<button onclick="appendItem(this.closest(&quot;section&quot;).dataset.section)">添加</button>'
                  f"</div>"
                + (f'<div class="cmts">{cmt_html}</div>' if cmt_html else "")
                + f'<div class="add-row cmt-row">'
                  f'<input type="text" id="cmt-{sid}" placeholder="针对此区块批注修改意见…" />'
                  f'<button class="ghost" onclick="addComment(this.closest(&quot;section&quot;).dataset.section)">批注</button>'
                  f"</div>"
                + "</section>"
            )

        sched_badge = f'<span class="badge">定时刷新 · {sched}</span>' if sched else ""
        return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<meta name="color-scheme" content="dark" />
<title>{title} · Zivora Page</title>
<style>
  :root {{ color-scheme: dark; bg: #0c0d0f; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: #0c0d0f; color: #eceef2; line-height: 1.55; }}
  main {{ max-width: 760px; margin: 0 auto; padding: 28px 18px 64px; }}
  header {{ display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px; align-items: flex-start; margin-bottom: 20px; border-bottom: 1px solid rgba(255,255,255,0.08); padding-bottom: 16px; }}
  h1 {{ margin: 0 0 6px; font-size: 22px; font-weight: 650; letter-spacing: -0.02em; }}
  .summary {{ margin: 0; color: #9aa0aa; font-size: 14px; }}
  .meta {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 12px; color: #8c939e; }}
  .badge {{ padding: 3px 9px; border-radius: 999px; background: rgba(255,255,255,0.07); border: 1px solid rgba(255,255,255,0.08); color: #cfd5df; }}
  .btn-primary {{ background: #eceef2; color: #0c0d0f; border: 0; border-radius: 999px; padding: 7px 14px; font-size: 12px; font-weight: 600; cursor: pointer; }}
  .card {{ background: #14161a; border: 1px solid rgba(255,255,255,0.08); border-radius: 16px; padding: 16px 18px; margin-bottom: 14px; }}
  .card h2 {{ margin: 0 0 8px; font-size: 15px; font-weight: 600; color: #f3f5f8; }}
  .body {{ margin: 0 0 12px; color: #c7cdd6; font-size: 14px; }}
  .items {{ display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }}
  .item {{ display: flex; align-items: center; gap: 9px; font-size: 14px; color: #dde2ea; cursor: pointer; }}
  .item.done span {{ text-decoration: line-through; color: #717782; }}
  .add-row {{ display: flex; gap: 8px; margin-top: 8px; }}
  .add-row input {{ flex: 1; background: #0d0e11; border: 1px solid rgba(255,255,255,0.1); border-radius: 10px; padding: 7px 10px; color: #eceef2; font-size: 13px; }}
  .add-row button {{ background: #232730; color: #eceef2; border: 1px solid rgba(255,255,255,0.12); border-radius: 10px; padding: 7px 12px; font-size: 12px; cursor: pointer; }}
  .add-row button.ghost {{ background: transparent; color: #9aa0aa; }}
  .cmts {{ margin-top: 10px; padding-top: 10px; border-top: 1px dashed rgba(255,255,255,0.09); display: flex; flex-direction: column; gap: 6px; }}
  .cmt {{ font-size: 12px; color: #b9c2cf; background: rgba(255,255,255,0.04); padding: 6px 10px; border-radius: 8px; }}
  #toast {{ position: fixed; bottom: 18px; left: 50%; transform: translateX(-50%); background: #232730; color: #fff; padding: 8px 14px; border-radius: 999px; font-size: 12px; opacity: 0; transition: opacity .2s; pointer-events: none; }}
  #toast.show {{ opacity: 1; }}
</style>
</head>
<body>
<main>
  <header>
    <div>
      <h1>{title}</h1>
      <p class="summary">{summary}</p>
      <div class="meta" style="margin-top:8px;">
        <span class="badge">v{ver}</span>
        <span>更新于 {updated_str}</span>
        {sched_badge}
      </div>
    </div>
    <button class="btn-primary" onclick="location.reload()">一键刷新进展</button>
  </header>
  {"".join(sections_html) or '<section class="card"><p class="body">暂无区块内容。</p></section>'}
</main>
<div id="toast"></div>
<script>
function toast(msg) {{
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  setTimeout(() => el.classList.remove('show'), 1800);
}}
async function postJson(url, body) {{
  const res = await fetch(url, {{
    method: 'POST',
    headers: {{ 'Content-Type': 'application/json', 'X-Page-Action': '1' }},
    body: JSON.stringify(body),
  }});
  if (!res.ok) throw new Error('请求失败 ' + res.status);
  return res.json();
}}
async function toggleItem(section_id, item_id) {{
  try {{
    await postJson('./action', {{ action: 'toggle_item', section_id, item_id }});
    toast('已更新状态');
  }} catch (e) {{ toast(e.message); }}
}}
async function appendItem(section_id) {{
  const input = document.getElementById('add-' + section_id);
  const text = (input.value || '').trim();
  if (!text) return;
  try {{
    await postJson('./action', {{ action: 'append_item', section_id, text }});
    location.reload();
  }} catch (e) {{ toast(e.message); }}
}}
async function addComment(section_id) {{
  const input = document.getElementById('cmt-' + section_id);
  const body = (input.value || '').trim();
  if (!body) return;
  try {{
    await postJson('./comment', {{ section_id, body }});
    location.reload();
  }} catch (e) {{ toast(e.message); }}
}}
</script>
</body>
</html>"""
