"""Live Chinese retail product search tool (verified CNY prices, real photos, clickable store links)."""
from __future__ import annotations

import asyncio
import re
import secrets
import urllib.parse
from typing import Any

import httpx
from bs4 import BeautifulSoup

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def _norm_https(url: str) -> str:
    clean = (url or "").strip()
    if clean.startswith("//"):
        return "https:" + clean
    if clean.startswith("http://"):
        return "https://" + clean[len("http://"):]
    return clean


async def _fetch_suning_price(client: httpx.AsyncClient, shop_id: str, item_id: str) -> float | None:
    url = (
        f"https://ds.suning.com/ds/generalForTile/"
        f"{item_id.zfill(18)}__{shop_id}-025-2-0000000000-1--ds0000000002898.jsonp"
    )
    try:
        r = await client.get(url, timeout=4.5)
        m = re.search(r'"price":"(\d+(?:\.\d+)?)"', r.text)
        if m:
            val = float(m.group(1))
            return val if val > 0 else None
    except Exception:
        return None
    return None


async def fetch_live_products(
    query: str,
    *,
    limit: int = 6,
    min_price: float | None = None,
    max_price: float | None = None,
) -> list[dict[str, Any]]:
    """Fetch live products with verified RMB prices and real product photos."""
    q = (query or "").strip()
    if not q:
        return []
    search_url = f"https://search.suning.com/{urllib.parse.quote(q)}/"
    async with httpx.AsyncClient(headers=_HEADERS, timeout=8.0, follow_redirects=True) as client:
        resp = await client.get(search_url)
        if resp.status_code >= 400 or not resp.text:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        raw_rows: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        for li in soup.select("li.item-wrap")[:24]:
            title_a = li.select_one(".title-selling-point a")
            if not title_a:
                continue
            title = " ".join(title_a.get_text(" ", strip=True).split())[:110]
            href = _norm_https(title_a.get("href") or "")
            if not title or not href or href in seen_urls:
                continue
            m = re.search(r"/(\d+)/(\d+)\.html", href)
            if not m:
                continue
            seen_urls.add(href)
            img_el = li.select_one("img")
            img_url = _norm_https((img_el.get("src") or img_el.get("src2") or "") if img_el else "")
            shop_el = li.select_one(".store-stock a")
            merchant = (shop_el.get_text(" ", strip=True) if shop_el else "苏宁易购")[:40] or "苏宁易购"
            raw_rows.append({
                "title": title,
                "url": href,
                "image": img_url if img_url.startswith("https://") else "",
                "merchant": merchant,
                "shop_id": m.group(1),
                "item_id": m.group(2),
            })
            if len(raw_rows) >= max(limit * 2, 12):
                break

        if not raw_rows:
            return []

        prices = await asyncio.gather(
            *(_fetch_suning_price(client, row["shop_id"], row["item_id"]) for row in raw_rows)
        )

    results: list[dict[str, Any]] = []
    for row, price in zip(raw_rows, prices):
        if price is None or price <= 0:
            continue
        if min_price is not None and price < min_price:
            continue
        if max_price is not None and price > max_price:
            continue
        results.append({
            "title": row["title"],
            "price": round(price, 2),
            "currency": "CNY",
            "merchant": row["merchant"],
            "url": row["url"],
            "image": row["image"],
        })
        if len(results) >= limit:
            break
    return results


def build_shopping_card(query: str, items: list[dict[str, Any]], *, max_price: float | None = None) -> tuple[dict, dict]:
    """Build both mobile Card envelope and Phone Bot native shopping v2 card payload."""
    ref_id = "shp_" + secrets.token_hex(6)
    mobile_card = {
        "schema_version": 1,
        "kind": "shopping",
        "source_refs": [ref_id],
        "data": {
            "query": (query or "").strip()[:80],
            "max_price": max_price,
            "items": items[:8],
        },
    }
    products = []
    for idx, it in enumerate(items[:8]):
        images = [it["image"]] if it.get("image") else []
        prod: dict[str, Any] = {
            "title": str(it.get("title") or "")[:120],
            "images": images,
            "specs": [],
            "reasons": [],
            "variants": [{
                "options": {},
                "selected": True,
                "offers": [{
                    "seller": str(it.get("merchant") or "苏宁易购")[:60],
                    "url": str(it.get("url") or "https://www.suning.com"),
                    "price": {"amount": round(float(it.get("price") or 0), 2), "currency": str(it.get("currency") or "CNY")},
                }],
            }],
        }
        if idx == 0:
            prod["badge"] = "实价推荐"
        products.append(prod)
    budget_note = f"（预算 ≤ ¥{int(max_price)}）" if max_price else ""
    grok_richcard = {
        "content": f"已实查 {len(products)} 款「{query}」在售商品{budget_note}：\n- ",
        "cards": {
            "start": len(f"已实查 {len(products)} 款「{query}」在售商品{budget_note}：\n"),
            "items": [{"card": {"kind": "shopping", "v": 2, "sentAtMs": int(__import__("time").time() * 1000), "followUps": [], "products": products}}],
        },
    }
    return mobile_card, grok_richcard
