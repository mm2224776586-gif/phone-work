"""Bounded, read-only cards derived exclusively from immutable delivery records."""
import csv
import datetime as dt
import hashlib
import io
import math
import os
import re
import secrets
import zipfile
from itertools import islice
from zoneinfo import ZoneInfo

_UNIT_NUM = re.compile(
    r"^\s*([¥￥$€£])?\s*([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*"
    r"([%人次件元份台公里千克小时分钟天米个万亿度℃]*|[a-zA-Z]{1,4})\s*$"
)


def _ics_unescape(text: str) -> str:
    return text.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


_DAY_MAP = {"MO": "周一", "TU": "周二", "WE": "周三", "TH": "周四", "FR": "周五", "SA": "周六", "SU": "周日"}
_DAYS_ORDER = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _format_rrule(rrule: str) -> str:
    if not rrule:
        return ""
    parts = dict(item.split("=", 1) for item in rrule.upper().split(";") if "=" in item)
    freq = parts.get("FREQ", "")
    byday = [_DAY_MAP[d[-2:]] for d in parts.get("BYDAY", "").split(",") if d[-2:] in _DAY_MAP]
    if freq == "WEEKLY":
        return "每" + "、".join(d.replace("周", "") for d in byday) if byday else "每周重复"
    if freq == "DAILY":
        return "每天重复"
    if freq == "MONTHLY":
        return "每月重复"
    if freq == "YEARLY":
        return "每年重复"
    return "重复日程" if freq else ""


def _parse_ics_dt(raw: str, params: str, default_zone: ZoneInfo) -> tuple[dt.datetime | None, bool]:
    val = (raw or "").strip()
    if re.fullmatch(r"\d{8}", val) or "VALUE=DATE" in (params or "").upper():
        m = re.match(r"(\d{8})", val)
        if not m:
            return None, False
        try:
            d = dt.datetime.strptime(m.group(1), "%Y%m%d").replace(tzinfo=default_zone)
            return d, True
        except ValueError:
            return None, False
    if re.fullmatch(r"\d{8}T\d{6}Z", val):
        try:
            return dt.datetime.strptime(val, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc), False
        except ValueError:
            return None, False
    if re.fullmatch(r"\d{8}T\d{6}", val):
        tz_match = re.search(r"TZID=([^;:]+)", params or "", re.I)
        zone = default_zone
        if tz_match:
            try:
                zone = ZoneInfo(tz_match.group(1).strip().strip('"'))
            except Exception:
                zone = default_zone
        try:
            return dt.datetime.strptime(val, "%Y%m%dT%H%M%S").replace(tzinfo=zone), False
        except ValueError:
            return None, False
    return None, False


def _parse_ics_vevents(raw: bytes, tz_name: str | None = None) -> tuple[list[dict], ZoneInfo]:
    if not 0 < len(raw) <= 262144:
        return [], ZoneInfo(tz_name or os.getenv("GROKBOT_TIMEZONE", "Asia/Shanghai"))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], ZoneInfo(tz_name or os.getenv("GROKBOT_TIMEZONE", "Asia/Shanghai"))
    zone = ZoneInfo(tz_name or os.getenv("GROKBOT_TIMEZONE", "Asia/Shanghai"))
    unfolded = re.sub(r"\r?\n[ \t]", "", text)
    lines = [line.strip() for line in unfolded.splitlines() if line.strip()]
    events: list[dict] = []
    current: dict[str, tuple[str, str]] | None = None
    for line in lines:
        up = line.upper()
        if up == "BEGIN:VEVENT":
            current = {}
            continue
        if up == "END:VEVENT":
            if current is not None:
                events.append(current)
            current = None
            continue
        if current is None:
            if up.startswith("METHOD:"):
                return [], zone
            continue
        if ":" not in line:
            continue
        key_part, val = line.split(":", 1)
        if ";" in key_part:
            key, params = key_part.split(";", 1)
        else:
            key, params = key_part, ""
        current[key.upper()] = (val.strip(), params.strip())
    return events, zone


def calendar_card(raw: bytes, tz_name: str | None = None) -> dict | None:
    """Parse a single VEVENT (UTC, TZID local, all-day, multi-day, or recurring RRULE) from .ics."""
    events, zone = _parse_ics_vevents(raw, tz_name)
    if len(events) != 1:
        return None
    props = events[0]
    summary = _ics_unescape(props.get("SUMMARY", ("", ""))[0]).strip()
    start_dt, all_day = _parse_ics_dt(*props.get("DTSTART", ("", "")), zone)
    end_dt, _ = _parse_ics_dt(*props.get("DTEND", ("", "")), zone)
    if not summary or start_dt is None or end_dt is None:
        return None
    total_mins = int((end_dt - start_dt).total_seconds() // 60)
    if total_mins <= 0:
        total_mins = 1440 if all_day else 60
    start_local = start_dt.astimezone(zone)
    end_local = end_dt.astimezone(zone)
    start_min = 0 if all_day else start_local.hour * 60 + start_local.minute
    multi_day = total_mins > 1440 or (not all_day and start_min + total_mins > 1440)
    clamped_dur = min(max(1, total_mins), 1440 - start_min) if not all_day else min(total_mins, 1440)
    rrule_raw = props.get("RRULE", ("", ""))[0]
    try:
        seq = max(0, int(props.get("SEQUENCE", ("0", ""))[0]))
    except ValueError:
        seq = 0
    return {
        "summary": summary[:120],
        "location": _ics_unescape(props.get("LOCATION", ("", ""))[0]).strip()[:120],
        "description": _ics_unescape(props.get("DESCRIPTION", ("", ""))[0]).strip()[:400],
        "uid": props.get("UID", ("", ""))[0][:160],
        "sequence": seq,
        "day": start_local.strftime("%Y-%m-%d"),
        "end_day": end_local.strftime("%Y-%m-%d"),
        "start_min": start_min,
        "duration_min": max(1, clamped_dur),
        "total_duration_min": total_mins,
        "all_day": all_day,
        "multi_day": multi_day,
        "recurrence": _format_rrule(rrule_raw),
        "rrule": rrule_raw[:240],
        "timezone": str(zone),
        "start_utc": start_dt.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        "end_utc": end_dt.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
    }


def _hhmm_to_min(value: str) -> int:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(value or ""))
    if not m:
        raise ValueError(f"时间格式需为 HH:MM：{value}")
    h, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mm <= 59):
        raise ValueError(f"时间超出范围：{value}")
    return h * 60 + mm


def _norm_day_label(raw_day: str) -> str:
    s = str(raw_day or "").strip()
    aliases = {
        "一": "周一", "二": "周二", "三": "周三", "四": "周四", "五": "周五", "六": "周六", "日": "周日", "天": "周日",
        "星期一": "周一", "星期二": "周二", "星期三": "周三", "星期四": "周四", "星期五": "周五", "星期六": "周六", "星期日": "周日", "星期天": "周日",
        "mon": "周一", "tue": "周二", "wed": "周三", "thu": "周四", "fri": "周五", "sat": "周六", "sun": "周日",
    }
    if s in _DAYS_ORDER:
        return s
    return aliases.get(s.lower(), s if s in _DAYS_ORDER else "")


def schedule_card(title: str, blocks: list[dict], subtitle: str = "") -> tuple[dict, dict]:
    """Validate and build a native inline weekly schedule/timetable card with automatic conflict detection."""
    clean_title = (title or "").strip()[:80]
    if not clean_title:
        raise ValueError("title 不能为空")
    if not isinstance(blocks, list) or not (1 <= len(blocks) <= 60):
        raise ValueError("blocks 需包含 1–60 条日程块")
    clean_blocks: list[dict] = []
    for item in blocks:
        if not isinstance(item, dict):
            raise ValueError("每个日程块需为对象 {day, start, end, title, category?, note?}")
        day = _norm_day_label(item.get("day", ""))
        if not day:
            raise ValueError(f"无效星期：{item.get('day')}")
        s_min = _hhmm_to_min(str(item.get("start") or ""))
        e_min = _hhmm_to_min(str(item.get("end") or ""))
        if e_min <= s_min:
            raise ValueError(f"「{item.get('title')}」结束时间需晚于开始时间")
        b_title = str(item.get("title") or "").strip()[:80]
        if not b_title:
            raise ValueError("日程块 title 不能为空")
        clean_blocks.append({
            "day": day,
            "start": f"{s_min // 60:02d}:{s_min % 60:02d}",
            "end": f"{e_min // 60:02d}:{e_min % 60:02d}",
            "start_min": s_min,
            "end_min": e_min,
            "title": b_title,
            "category": str(item.get("category") or "日程").strip()[:20] or "日程",
            "note": str(item.get("note") or "").strip()[:120],
            "conflict": False,
        })

    # Detect overlapping blocks per day
    conflicts: list[str] = []
    total_mins = 0
    for day in _DAYS_ORDER:
        day_blocks = sorted([b for b in clean_blocks if b["day"] == day], key=lambda b: (b["start_min"], b["end_min"]))
        for i, a in enumerate(day_blocks):
            total_mins += a["end_min"] - a["start_min"]
            for b in day_blocks[i + 1:]:
                if b["start_min"] < a["end_min"]:
                    a["conflict"] = True
                    b["conflict"] = True
                    conflicts.append(f"{day}「{a['title']}」与「{b['title']}」重叠")

    ref_id = "sch_" + secrets.token_hex(6)
    payload = {
        "title": clean_title,
        "subtitle": (subtitle or "").strip()[:160],
        "days": list(_DAYS_ORDER),
        "blocks": clean_blocks,
        "conflicts": conflicts[:8],
        "total_hours": round(total_mins / 60.0, 1),
    }
    card_obj = {"schema_version": 1, "kind": "schedule", "source_refs": [ref_id], "data": payload}
    return card_obj, payload


def weekly_schedule_from_ics(raw: bytes, title: str = "本周日程表", tz_name: str | None = None) -> dict | None:
    """Convert a multi-VEVENT .ics timetable file into a native weekly schedule card."""
    events, zone = _parse_ics_vevents(raw, tz_name)
    if len(events) < 2:
        return None
    blocks: list[dict] = []
    for props in events[:60]:
        summary = _ics_unescape(props.get("SUMMARY", ("", ""))[0]).strip()
        start_dt, all_day = _parse_ics_dt(*props.get("DTSTART", ("", "")), zone)
        end_dt, _ = _parse_ics_dt(*props.get("DTEND", ("", "")), zone)
        if not summary or start_dt is None or end_dt is None or all_day:
            continue
        sl, el = start_dt.astimezone(zone), end_dt.astimezone(zone)
        if el <= sl or el.date() != sl.date():
            continue
        loc = _ics_unescape(props.get("LOCATION", ("", ""))[0]).strip()
        blocks.append({
            "day": _DAYS_ORDER[sl.weekday()],
            "start": sl.strftime("%H:%M"),
            "end": el.strftime("%H:%M"),
            "title": summary,
            "category": "课程" if props.get("RRULE") else "日程",
            "note": loc,
        })
    if not blocks:
        return None
    try:
        card_obj, _ = schedule_card(title, blocks)
        return card_obj
    except ValueError:
        return None


_FINANCE_CAT_MAP = {
    "房租": "RENT_AND_UTILITIES", "住宿": "RENT_AND_UTILITIES", "水电": "RENT_AND_UTILITIES", "rent": "RENT_AND_UTILITIES",
    "餐饮": "FOOD_AND_DRINK", "美食": "FOOD_AND_DRINK", "吃饭": "FOOD_AND_DRINK", "咖啡": "FOOD_AND_DRINK", "food": "FOOD_AND_DRINK",
    "购物": "GENERAL_MERCHANDISE", "数码": "GENERAL_MERCHANDISE", "日用": "GENERAL_MERCHANDISE", "shopping": "GENERAL_MERCHANDISE",
    "娱乐": "ENTERTAINMENT", "电影": "ENTERTAINMENT", "演出": "ENTERTAINMENT", "entertainment": "ENTERTAINMENT",
    "交通": "TRANSPORTATION", "打车": "TRANSPORTATION", "地铁": "TRANSPORTATION", "通勤": "TRANSPORTATION", "transport": "TRANSPORTATION",
    "旅行": "TRAVEL", "机票": "TRAVEL", "酒店": "TRAVEL", "景点": "TRAVEL", "门票": "TRAVEL", "travel": "TRAVEL",
    "医疗": "MEDICAL", "健康": "MEDICAL", "medical": "MEDICAL",
    "订阅": "GENERAL_SERVICES", "服务": "GENERAL_SERVICES", "services": "GENERAL_SERVICES",
}
_FINANCE_CAT_LABEL = {
    "RENT_AND_UTILITIES": "住宿与水电",
    "FOOD_AND_DRINK": "餐饮美食",
    "GENERAL_MERCHANDISE": "购物数码",
    "ENTERTAINMENT": "休闲娱乐",
    "TRANSPORTATION": "交通出行",
    "TRAVEL": "旅行酒店",
    "MEDICAL": "医疗健康",
    "GENERAL_SERVICES": "订阅服务",
    "OTHER": "其他",
}


def spending_card(
    *,
    title: str = "消费与预算拆分",
    date_from: str = "",
    date_to: str = "",
    categories: list[dict],
    currency: str = "CNY",
    pending_amount: float = 0.0,
) -> tuple[dict, dict]:
    """Build mobile SpendingCard envelope + Phone Bot native `finance_spending` richcard payload."""
    merged: dict[str, int] = {}
    for item in (categories or [])[:12]:
        if not isinstance(item, dict):
            continue
        raw_cat = str(item.get("category") or item.get("name") or "其他").strip()
        code = "OTHER"
        if raw_cat.upper() in _FINANCE_CAT_LABEL:
            code = raw_cat.upper()
        else:
            low = raw_cat.lower()
            for kw, mapped in _FINANCE_CAT_MAP.items():
                if kw in low:
                    code = mapped
                    break
        cents = int(item["cents"]) if item.get("cents") is not None else max(0, int(round(float(item.get("amount") or 0) * 100)))
        if cents > 0:
            merged[code] = merged.get(code, 0) + cents
    if not merged:
        raise ValueError("categories 至少需要一项大于 0 的金额")
    ordered = sorted(merged.items(), key=lambda kv: -kv[1])
    total_cents = sum(v for _, v in ordered)
    today = dt.date.today()
    d_from = (date_from or today.replace(day=1).isoformat()).strip()[:10]
    d_to = (date_to or today.isoformat()).strip()[:10]
    cur = (currency or "CNY").strip().upper()[:6]
    ref_id = "fin_" + secrets.token_hex(6)
    mobile_card = {
        "schema_version": 1,
        "kind": "spending",
        "source_refs": [ref_id],
        "data": {
            "title": (title or "消费与预算拆分").strip()[:80],
            "currency": cur,
            "from": d_from,
            "to": d_to,
            "total_amount": round(total_cents / 100.0, 2),
            "pending_amount": round(max(0.0, float(pending_amount or 0.0)), 2),
            "items": [
                {
                    "category": code,
                    "label": _FINANCE_CAT_LABEL.get(code, code),
                    "amount": round(cents / 100.0, 2),
                    "share": round(cents / total_cents, 4),
                }
                for code, cents in ordered
            ],
        },
    }
    summary = f"{title.strip() or '消费与预算拆分'}（合计 {cur} {total_cents / 100.0:.2f}）"
    grok_richcard = {
        "content": summary + "\n- ",
        "cards": {
            "start": len(summary) + 1,
            "items": [{
                "card": {
                    "kind": "finance_spending",
                    "finance": {
                        "view": "spending",
                        "currency": cur,
                        "period": {
                            "from": d_from,
                            "to": d_to,
                            "spentCents": total_cents,
                            "categories": [{"category": code, "cents": cents} for code, cents in ordered],
                            "partial": False,
                        },
                        "pendingCents": max(0, int(round(float(pending_amount or 0) * 100))),
                        "filter": {},
                    },
                }
            }],
        },
    }
    return mobile_card, grok_richcard


def comparison_cards(title: str, criteria: list[str], options: list[dict]) -> tuple[list[dict], dict]:
    """Validate and build standalone comparison + unit-aware chart cards for compare_options."""
    clean_title = (title or "").strip()[:80]
    clean_criteria = [str(c).strip()[:40] for c in (criteria or [])]
    if not clean_title or not (2 <= len(clean_criteria) <= 6) or not all(clean_criteria):
        raise ValueError("title 不能为空，且 criteria 需包含 2–6 个非空维度")
    if len(set(clean_criteria)) != len(clean_criteria):
        raise ValueError("criteria 维度名称不能重复")
    if not (2 <= len(options or []) <= 6):
        raise ValueError("options 需包含 2–6 个可选项")
    clean_options = []
    seen_names: set[str] = set()
    for opt in options:
        if not isinstance(opt, dict):
            raise ValueError("每个 option 需为对象 {name, values}")
        name = str(opt.get("name") or "").strip()[:60]
        vals = opt.get("values")
        if not name or name in seen_names or not isinstance(vals, list) or len(vals) != len(clean_criteria):
            raise ValueError("每个选项需有唯一名称且 values 数量与 criteria 一致")
        clean_vals = [str(v).strip()[:100] for v in vals]
        if not all(clean_vals):
            raise ValueError("选项的每个维度值不能为空")
        seen_names.add(name)
        clean_options.append({"name": name, "values": clean_vals})

    ref_id = "cmp_" + secrets.token_hex(6)
    columns = ["选项", *clean_criteria]
    rows = [[o["name"], *o["values"]] for o in clean_options]
    units = [""] + [m[1] if (m := re.search(r"[(（]([^()（）]+)[)）]$", col)) else "" for col in clean_criteria]
    series = []
    for i in range(1, len(columns)):
        parsed = [_UNIT_NUM.match(row[i]) for row in rows]
        if any(p is None for p in parsed):
            continue
        prefixes = {p.group(1) or "" for p in parsed}
        suffixes = {p.group(3) or "" for p in parsed}
        if len(prefixes) != 1 or len(suffixes) != 1:
            continue
        unit = (next(iter(suffixes)) or next(iter(prefixes)) or units[i]).strip()
        vals = [float(p.group(2).replace(",", "")) for p in parsed]
        if not all(math.isfinite(v) and abs(v) <= 2**53 - 1 for v in vals):
            continue
        if unit:
            units[i] = unit
        series.append({"column": i, "values": vals, "unit": unit})

    cards = [
        {
            "schema_version": 1,
            "kind": "comparison",
            "source_refs": [ref_id],
            "data": {
                "title": clean_title,
                "columns": columns,
                "rows": rows,
                "units": units,
                "standalone": True,
            },
        }
    ]
    if series:
        chart_data = {
            "column": series[0]["column"],
            "values": series[0]["values"],
            "labels": [r[0] for r in rows],
            "series": series,
        }
        cards.append({"schema_version": 1, "kind": "chart", "source_refs": [ref_id], "data": chart_data})
    desktop_payload = {"title": clean_title, "criteria": clean_criteria, "options": clean_options}
    return cards, desktop_payload


def spreadsheet(raw):
    from openpyxl import load_workbook
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        parts = archive.infolist()
        if len(parts) > 128 or sum(p.file_size for p in parts) > 8 * 1024**2:
            raise ValueError("oversized workbook")
        for part in parts:
            if part.filename.lower().endswith((".xml",".rels")):
                content = archive.read(part).replace(b"\\x00", b"").upper()
                if b"<!DOCTYPE" in content or b"<!ENTITY" in content:
                    raise ValueError("unsupported XML")
    book = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    try:
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            if (sheet.max_column or 0) > 8 or (sheet.max_row or 0) > 51:
                continue
            rows = []
            for row in islice(sheet.iter_rows(), 52):
                if len(row)>8 or any(c.data_type in ("f","e") for c in row):
                    rows = []
                    break
                def display(c):
                    if c.value is None:
                        return ""
                    if c.is_date and hasattr(c.value, "isoformat"):
                        return c.value.isoformat().removesuffix("T00:00:00")
                    if isinstance(c.value,(int,float)) and c.number_format.endswith("%"):
                        return f"{c.value:.10%}".rstrip("%").rstrip("0").rstrip(".")+"%"
                    return str(c.value)
                rows.append([display(c) for c in row])
            if 2 <= len(rows) <= 51 and len(rows[0]) >= 2 and all(rows[0]):
                return rows
        raise ValueError("no simple table")
    finally:
        book.close()


def cards_for(db, root, attachments):
    cards = []
    for ref in attachments[:6]:
        art = db.get_artifact(ref["id"])
        if not art:
            continue

        def card(kind, data):
            cards.append(dict(schema_version=1, kind=kind, source_refs=[art["id"]], data=data))

        card("file", {"version": art["version"], "name": art["name"]})
        lower_name = art["name"].lower()
        if lower_name.endswith(".ics") and 0 < art["size_bytes"] <= 65536:
            try:
                path = (root / art["rel_path"]).resolve()
                if path.is_relative_to(root.resolve()) and path.is_file():
                    raw = path.read_bytes()
                    if len(raw) == art["size_bytes"] and hashlib.sha256(raw).hexdigest() == art["sha256"]:
                        cal = calendar_card(raw)
                        if cal:
                            card("calendar", cal)
                        else:
                            sched = weekly_schedule_from_ics(raw, title=art["name"].removesuffix(".ics"))
                            if sched:
                                cards.append({**sched, "source_refs": [art["id"]]})
            except (OSError, ValueError, RuntimeError):
                pass
            continue
        xlsx = lower_name.endswith(".xlsx")
        limit = 2 * 1024**2 if xlsx else 65536
        if not lower_name.endswith((".csv",".xlsx")) or not 0 < art["size_bytes"] <= limit:
            continue
        try:
            path = (root / art["rel_path"]).resolve()
            if not path.is_relative_to(root.resolve()) or not path.is_file():
                continue
            with path.open("rb") as stream:
                raw = stream.read(limit + 1)
            if len(raw) != art["size_bytes"] or hashlib.sha256(raw).hexdigest() != art["sha256"]:
                continue
            if xlsx:
                try:
                    columns, *rows = spreadsheet(raw)
                except Exception:
                    # Malformed Office archives must never interrupt file delivery.
                    continue
            else:
                columns, *rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True))
            if not (2 <= len(columns) <= 8 and 1 <= len(rows) <= 50 and all(columns)
                    and len(set(columns)) == len(columns)
                    and all(len(row) == len(columns) and row[0] for row in rows)
                    and all(len(cell) <= 100 for row in [columns, *rows] for cell in row)):
                continue
            units = [m[1] if (m := re.search(r"[(（]([^()（）]+)[)）]$", col)) else "" for col in columns]
            series = []
            for i in range(1, len(columns)):
                cells = [row[i] for row in rows]
                if all(v.endswith("%") for v in cells):
                    units[i] = "%"
                    cells = [v[:-1] for v in cells]
                if not all(re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", v) for v in cells):
                    continue
                values = list(map(float, cells))
                if all(math.isfinite(v) and abs(v) <= 2**53-1 for v in values):
                    series.append(dict(column=i,values=values))
            card("comparison", dict(columns=columns, rows=rows, units=units))
            if series:
                chart = dict(**series[0],labels=[row[0] for row in rows])
                if len(series)>1:
                    chart["series"] = series
                card("chart", chart)
        except (OSError, ValueError, csv.Error, RuntimeError):
            continue
    if cards:
        cards.insert(0, dict(schema_version=1, kind="result", data={"count":len(attachments)},
                             source_refs=[a["id"] for a in attachments]))
    return cards


def travel_card(tool, raw):
    import json
    sources = {"mcp__travel__search_hotels":"hotel", "mcp__travel__flight_link":"flight",
               "mcp__travel__map_link":"map", "mcp__12306__query_train_tickets":"rail",
               "mcp__weather__get_weather":"weather"}
    if tool not in sources:
        return None
    kind = sources[tool]
    try:
        data = json.loads(raw) if isinstance(raw,str) else raw
        if not isinstance(data,dict) or data.get("ok") is False:
            return None
        if kind == "hotel":
            rows = data["hotels"][:6]
            title = data["city"]+" "+data.get("area","")
            detail = f'{data["check_in"]} 至 {data["check_out"]} · {data["adults"]} 位成人 · 1 间'
            url = data["source"]
        elif kind == "rail":
            q = data["query"]
            title, detail = f'{q["from"]} → {q["to"]}', q["date"]
            rows = [dict(name=f'{r["车次"]} · {r["发车"]} → {r["到达"]}',
                         location=f'{r["出发站"]} → {r["到达站"]} · 二等座 {r["二等座"]}') for r in data["trains"][:6]]
            url = 'https://www.12306.cn/'
        elif kind == "weather":
            title,detail,url = data["city"],"当地天气 · Open-Meteo","https://open-meteo.com/"
            d = data["daily"]
            rows = [dict(name=day,location=f"{lo}–{hi} °C"+(f" · 降水概率 {rain}%" if rain is not None else ""))
                    for day,lo,hi,rain in list(zip(d["time"],d["temperature_2m_min"],d["temperature_2m_max"],
                                                  d["precipitation_probability_max"]))[:7]
                    if lo is not None and hi is not None]
        else:
            title,detail,url,rows = data["title"],data["detail"],data["url"],[]
        return dict(kind="travel",schema_version=1,source_refs=[tool],
                    data=dict(category=kind,title=title,detail=detail,url=url,rows=rows,checked=data.get("checked")))
    except (KeyError,TypeError,ValueError,IndexError):
        return None
