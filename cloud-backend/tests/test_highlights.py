"""Tests for Zivora-inspired highlights: compare_options, .ics calendar cards, watch_page, proactive polish."""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.cards import calendar_card, cards_for, comparison_cards
from app.proactive_polish import clean_brief, is_quiet, quiet_hours_active
from app.watch_tools import _validate_public_url, check_watch
from app.zivora_compat import project_messages


def test_comparison_cards_units_and_validation():
    cards, desktop = comparison_cards(
        "通勤降噪耳机对比",
        ["价格", "续航", "重量", "特点"],
        [
            {"name": "Sony XM5", "values": ["¥2199", "30小时", "250g", "降噪强"]},
            {"name": "Bose QC Ultra", "values": ["¥2499", "24小时", "253g", "佩戴舒适"]},
        ],
    )
    assert [c["kind"] for c in cards] == ["comparison", "chart"]
    cmp_data = cards[0]["data"]
    assert cmp_data["title"] == "通勤降噪耳机对比"
    assert cmp_data["standalone"] is True
    assert cmp_data["units"] == ["", "¥", "小时", "g", ""]
    chart = cards[1]["data"]
    assert chart["labels"] == ["Sony XM5", "Bose QC Ultra"]
    assert [s["column"] for s in chart["series"]] == [1, 2, 3]
    assert chart["series"][0]["values"] == [2199.0, 2499.0]
    assert desktop["title"] == "通勤降噪耳机对比"
    assert len(desktop["options"]) == 2

    projected = project_messages({
        "id": "m1", "role": "bot", "content": "推荐 Sony XM5", "created_at": 100.0,
        "meta": {"comparisons": [desktop], "attachments": []},
    })
    assert len(projected) == 2
    assert projected[0]["kind"] == "openmuse.comparison"
    assert projected[0]["data"] == desktop
    assert projected[1]["text"] == "推荐 Sony XM5"

    with pytest.raises(ValueError):
        comparison_cards("重复选项", ["价格", "续航"], [
            {"name": "A", "values": ["10", "20"]},
            {"name": "A", "values": ["15", "25"]},
        ])


def test_ics_calendar_card_parsing_and_cards_for(tmp_path):
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//GrokBot//Calendar//ZH\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:orca-evt-123@grokbot.local\r\n"
        "DTSTAMP:20261218T000000Z\r\n"
        "DTSTART:20261220T063000Z\r\n"
        "DTEND:20261220T073000Z\r\n"
        "SUMMARY:项目整合评审\r\n"
        "LOCATION:A302 会议室\r\n"
        "SEQUENCE:1\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    ).encode("utf-8")
    cal = calendar_card(ics, tz_name="Asia/Shanghai")
    assert cal is not None
    assert cal["summary"] == "项目整合评审"
    assert cal["location"] == "A302 会议室"
    assert cal["day"] == "2026-12-20"
    assert cal["start_min"] == 14 * 60 + 30
    assert cal["duration_min"] == 60
    assert cal["sequence"] == 1

    path = tmp_path / "meeting.ics"
    path.write_bytes(ics)
    art = dict(id="cal1", name="meeting.ics", rel_path="meeting.ics", size_bytes=len(ics),
               version=1, sha256=hashlib.sha256(ics).hexdigest())
    db = SimpleNamespace(get_artifact=lambda aid: art if aid == "cal1" else None)
    cards = cards_for(db, tmp_path, [art])
    assert [c["kind"] for c in cards] == ["result", "file", "calendar"]
    assert cards[2]["data"]["summary"] == "项目整合评审"

    # Keep the recurrence rule on the event card.
    recurring = ics.replace(b"SEQUENCE:1", b"RRULE:FREQ=DAILY")
    assert calendar_card(recurring)["rrule"] == "FREQ=DAILY"


def test_watch_page_modes_and_ssrf_guard(tmp_path):
    for blocked in (
        "http://127.0.0.1:18870/api/health",
        "http://100.100.100.200/latest/meta-data/",
        "https://phonework.example.ts.net/grok/",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValueError):
            _validate_public_url(blocked)

    pages = iter([
        ("https://example.com/flight", "<html><body>特价票价￥680</body></html>".encode(), "utf-8"),
        ("https://example.com/flight", "<html><body>特价票价￥680</body></html>".encode(), "utf-8"),
        ("https://example.com/flight", "<html><body>特价票价￥450 已降价</body></html>".encode(), "utf-8"),
        ("https://example.com/flight", "<html><body>特价票价￥420 继续降价</body></html>".encode(), "utf-8"),
    ])
    fetcher = lambda _url: next(pages)

    r1 = asyncio.run(check_watch(
        tmp_path, "t1", url="https://example.com/flight", mode="numeric",
        number=500, above=False, number_pattern=r"票价￥(\d+)", fetcher=fetcher,
    ))
    assert r1["changed"] is False and r1["reason"] == "baseline" and r1["value"] == 680.0

    r2 = asyncio.run(check_watch(
        tmp_path, "t1", url="https://example.com/flight", mode="numeric",
        number=500, above=False, number_pattern=r"票价￥(\d+)", fetcher=fetcher,
    ))
    assert r2["changed"] is False and r2["reason"] == "unchanged"

    r3 = asyncio.run(check_watch(
        tmp_path, "t1", url="https://example.com/flight", mode="numeric",
        number=500, above=False, number_pattern=r"票价￥(\d+)", fetcher=fetcher,
    ))
    assert r3["changed"] is True and r3["reason"] == "threshold_crossed" and r3["value"] == 450.0 and r3["previous_value"] == 680.0

    # Already below threshold -> edge-triggered so does not spam again
    r4 = asyncio.run(check_watch(
        tmp_path, "t1", url="https://example.com/flight", mode="numeric",
        number=500, above=False, number_pattern=r"票价￥(\d+)", fetcher=fetcher,
    ))
    assert r4["changed"] is False and r4["reason"] == "unchanged"


def test_proactive_polish_quiet_and_filler():
    assert is_quiet("[quiet]")
    assert is_quiet(" 【QUIET】 ")
    assert not is_quiet("有新变动")

    raw = "检查结果：\n上海飞北京票价已降至 450 元（产物 ID: file_abc123）。\n```\n需要我继续处理吗\n```\n希望这能帮到你！"
    cleaned = clean_brief(raw, attached_ids={"file_abc123"})
    assert "检查结果" not in cleaned
    assert "file_abc123" not in cleaned
    assert "希望这能帮到你" not in cleaned
    assert "```\n需要我继续处理吗\n```" in cleaned  # code block preserved

    tz = ZoneInfo("Asia/Shanghai")
    late = dt.datetime(2026, 12, 18, 23, 30, tzinfo=tz).timestamp()
    noon = dt.datetime(2026, 12, 18, 12, 0, tzinfo=tz).timestamp()
    active, wake = quiet_hours_active(True, late)
    assert active is True and dt.datetime.fromtimestamp(wake, tz).hour == 8
    assert quiet_hours_active(True, noon)[0] is False
    assert quiet_hours_active(False, late)[0] is False


def test_planner_selects_compare_and_watch_tools():
    from app.planner import CloudModelPlanner
    from app.tools import CLOUD_TOOLS_SCHEMA

    cmp_names = {
        t["function"]["name"]
        for t in CloudModelPlanner._select_tools(
            CLOUD_TOOLS_SCHEMA, [{"role": "user", "content": "帮我对比一下三款降噪耳机怎么选"}]
        )
    }
    assert "compare_options" in cmp_names

    watch_names = {
        t["function"]["name"]
        for t in CloudModelPlanner._select_tools(
            CLOUD_TOOLS_SCHEMA, [{"role": "user", "content": "帮我盯着这个网页，降价低于阈值时提醒我"}]
        )
    }
    assert "watch_page" in watch_names

