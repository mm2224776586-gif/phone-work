import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.cards import calendar_card, schedule_card, weekly_schedule_from_ics
from app.zivora_compat import project_messages


def test_calendar_card_supports_recurring_and_tzid():
    raw = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
        "UID:course-1\r\n"
        "DTSTART;TZID=Asia/Shanghai:20261221T090000\r\n"
        "DTEND;TZID=Asia/Shanghai:20261221T110000\r\n"
        "RRULE:FREQ=WEEKLY;BYDAY=MO,WE\r\n"
        "SUMMARY:深度学习\r\nLOCATION:教三 201\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    ).encode("utf-8")
    card = calendar_card(raw)
    assert card is not None
    assert card["summary"] == "深度学习"
    assert card["day"] == "2026-12-21"
    assert card["start_min"] == 9 * 60
    assert card["duration_min"] == 120
    assert card["recurrence"] == "每一、三"
    assert card["location"] == "教三 201"


def test_calendar_card_supports_all_day_and_multiday():
    raw = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
        "UID:trip-1\r\n"
        "DTSTART;VALUE=DATE:20261225\r\n"
        "DTEND;VALUE=DATE:20261227\r\n"
        "SUMMARY:学术年会\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    ).encode("utf-8")
    card = calendar_card(raw)
    assert card is not None
    assert card["all_day"] is True
    assert card["multi_day"] is True
    assert card["end_day"] == "2026-12-27"


def test_schedule_card_detects_conflicts_and_total_hours():
    card, payload = schedule_card(
        "本周课程与实验",
        [
            {"day": "周一", "start": "09:00", "end": "11:00", "title": "深度学习", "category": "课程"},
            {"day": "周三", "start": "14:00", "end": "16:00", "title": "图形学实验", "category": "课程"},
            {"day": "三", "start": "15:00", "end": "17:00", "title": "看电影", "category": "休息"},
        ],
    )
    assert card["kind"] == "schedule"
    assert payload["total_hours"] == 6.0
    assert len(payload["conflicts"]) == 1
    assert "图形学实验" in payload["conflicts"][0]
    assert sum(1 for b in payload["blocks"] if b["conflict"]) == 2


def test_weekly_schedule_from_multi_event_ics():
    raw = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        "BEGIN:VEVENT\r\nDTSTART;TZID=Asia/Shanghai:20261221T090000\r\nDTEND;TZID=Asia/Shanghai:20261221T103000\r\n"
        "RRULE:FREQ=WEEKLY;BYDAY=MO\r\nSUMMARY:算法课\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nDTSTART;TZID=Asia/Shanghai:20261223T140000\r\nDTEND;TZID=Asia/Shanghai:20261223T160000\r\n"
        "SUMMARY:项目例会\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    ).encode("utf-8")
    card = weekly_schedule_from_ics(raw, title="课表导入")
    assert card is not None
    assert card["kind"] == "schedule"
    assert len(card["data"]["blocks"]) == 2


def test_zivora_compat_projects_email_draft_and_schedule_card():
    row = {
        "id": "m1",
        "role": "bot",
        "content": "已准备邮件草稿和本周日程表",
        "created_at": 1797500000,
        "meta": {
            "schedules": [
                {
                    "title": "本周日程",
                    "blocks": [{"day": "周一", "start": "09:00", "end": "11:00", "title": "深度学习"}],
                }
            ],
            "approvalCard": {
                "id": "appr_1",
                "status": "pending",
                "args": {
                    "tool": "email_send",
                    "from": "me@example.com",
                    "to": "alice@example.com, bob@example.com",
                    "cc": "",
                    "subject": "周会纪要",
                    "body": "附件是本周进展。",
                },
            },
        },
    }
    projected = project_messages(row)
    kinds = [item.get("kind") for item in projected]
    assert "openmuse.schedule_card" in kinds
    assert "openmuse.email_draft" in kinds
    mail = next(item for item in projected if item.get("kind") == "openmuse.email_draft")
    assert mail["data"]["status"] == "editable"
    assert mail["data"]["draft"]["to"] == ["alice@example.com", "bob@example.com"]
    assert mail["data"]["draft"]["subject"] == "周会纪要"
