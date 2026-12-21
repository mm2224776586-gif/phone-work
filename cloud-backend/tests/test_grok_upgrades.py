"""Verification tests for Phone Bot capability upgrades ported into phone-work-merge."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from app import cards, proactive_polish, shopping_tools, templates_catalog, tools, zivora_compat
from app.pages_store import PagesStore


class TestGrokUpgrades(unittest.TestCase):
    def test_shopping_card_v2_schema(self) -> None:
        mob, rich = shopping_tools.build_shopping_card(
            "机械键盘",
            [
                {
                    "title": "Keychron K8 Max 三模茶轴",
                    "price": 599.0,
                    "currency": "CNY",
                    "merchant": "苏宁自营",
                    "url": "https://product.suning.com/000/123.html",
                    "image": "https://imgservice.suning.cn/1.jpg",
                }
            ],
            max_price=800,
        )
        self.assertEqual(mob["kind"], "shopping")
        self.assertEqual(mob["data"]["items"][0]["price"], 599.0)
        card = rich["cards"]["items"][0]["card"]
        self.assertEqual(card["kind"], "shopping")
        self.assertEqual(card["v"], 2)
        self.assertEqual(card["followUps"], [])
        prod = card["products"][0]
        self.assertIsInstance(prod["images"], list)
        self.assertIsInstance(prod["specs"], list)
        self.assertIsInstance(prod["reasons"], list)
        self.assertEqual(prod["variants"][0]["offers"][0]["price"]["amount"], 599.0)

    def test_spending_card_and_projection(self) -> None:
        mob, rich = cards.spending_card(
            title="12月预算",
            categories=[{"category": "餐饮", "amount": 1200}, {"category": "交通", "amount": 300}],
        )
        self.assertEqual(mob["kind"], "spending")
        self.assertEqual(mob["data"]["total_amount"], 1500.0)
        self.assertEqual(rich["cards"]["items"][0]["card"]["kind"], "finance_spending")

        proj = zivora_compat.project_messages({
            "id": "msg_1",
            "thread_id": "t_1",
            "role": "assistant",
            "content": "ok",
            "created_at": 1700000000,
            "meta": {"richcards": [rich]},
        })
        self.assertTrue(any(p.get("kind") == "openmuse.richcard" for p in proj))

    def test_pages_store_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = PagesStore(Path(tmp) / "pages.db")
            p1 = store.upsert_page(
                title="期末复习看板",
                slug="finals-2026",
                summary="跟踪各科进度",
                sections=[{"id": "s1", "heading": "图形学", "body": "光栅化章节", "items": ["看完讲义"]}],
                note="初始化",
            )
            self.assertEqual(p1["version"], 1)
            self.assertTrue(p1["view_url"].endswith("/view"))

            p2 = store.apply_action(p1["id"], "append_item", section_id="s1", text="完成作业2")
            self.assertEqual(p2["version"], 2)
            self.assertEqual(len(p2["sections"][0]["items"]), 2)

            first_item_id = p2["sections"][0]["items"][0]["id"]
            p3 = store.apply_action(p1["id"], "toggle_item", section_id="s1", item_id=first_item_id)
            self.assertTrue(p3["sections"][0]["items"][0]["done"])

            cmt = store.add_comment(p1["id"], "这里补充抗锯齿考点", section_id="s1")
            self.assertEqual(cmt["section_id"], "s1")

            p4 = store.set_schedule(p1["id"], "0 20 * * *")
            self.assertEqual(p4["schedule_cron"], "0 20 * * *")

            html_doc = store.render_page_html(store.get_page(p1["id"]))
            self.assertIn("一键刷新进展", html_doc)
            self.assertIn("这里补充抗锯齿考点", html_doc)
            self.assertIn("期末复习看板", html_doc)

    def test_templates_catalog(self) -> None:
        all_tpl = templates_catalog.list_templates()
        self.assertGreaterEqual(len(all_tpl), 15)
        featured = templates_catalog.list_templates(featured_only=True)
        self.assertEqual(len(featured), 6)
        hit = templates_catalog.get_template("smart-shopper")
        self.assertIsNotNone(hit)
        assert hit is not None
        exported = templates_catalog.export_bot_template(
            {"id": "bot_demo", "name": "我的研究搭档", "shape": "circle", "color": "#0ea5e9", "system_prompt": "重证据"},
            [{"slug": "s1", "name": "精读", "bot_ids": ["bot_demo"]}],
        )
        self.assertEqual(exported["name"], "我的研究搭档")
        self.assertEqual(len(exported["skills"]), 1)

    def test_suggested_actions(self) -> None:
        s1 = proactive_polish.derive_suggested_actions("本周安排已生成", tools_used=["show_weekly_schedule"])
        self.assertIn("导出 ICS 日历", s1)
        s2 = proactive_polish.derive_suggested_actions("找到 3 款键盘", tools_used=["search_products"])
        self.assertIn("按价格排序", s2)
        s3 = proactive_polish.derive_suggested_actions("已起草邮件回复")
        self.assertIn("改得更简洁", s3)
        self.assertLessEqual(len(s1), 3)

    def test_watch_page_private_opt_in(self) -> None:
        old_priv = os.environ.get("GROKBOT_PRIVATE")
        old_allow = os.environ.get("GROKBOT_ALLOW_PRIVATE_WATCH")
        try:
            os.environ["GROKBOT_PRIVATE"] = "1"
            os.environ.pop("GROKBOT_ALLOW_PRIVATE_WATCH", None)
            names_default = {t["function"]["name"] for t in tools.runtime_tools()}
            self.assertNotIn("watch_page", names_default)

            os.environ["GROKBOT_ALLOW_PRIVATE_WATCH"] = "1"
            names_enabled = {t["function"]["name"] for t in tools.runtime_tools()}
            self.assertIn("watch_page", names_enabled)
        finally:
            if old_priv is None:
                os.environ.pop("GROKBOT_PRIVATE", None)
            else:
                os.environ["GROKBOT_PRIVATE"] = old_priv
            if old_allow is None:
                os.environ.pop("GROKBOT_ALLOW_PRIVATE_WATCH", None)
            else:
                os.environ["GROKBOT_ALLOW_PRIVATE_WATCH"] = old_allow


if __name__ == "__main__":
    unittest.main()

def test_authenticated_pages_and_template_import(tmp_path):
    from fastapi.testclient import TestClient
    from test_cloud_e2e import _make_test_app

    app = _make_test_app(tmp_path)
    app.state.container.db.register_device("paired", "phone")
    auth = {"Authorization": "Bearer paired"}
    with TestClient(app, base_url="https://testserver") as api:
        assert api.get("/api/pages").status_code == 401
        assert api.get("/api/templates").status_code == 401
        tpl = api.get("/api/templates", headers=auth).json()["templates"][0]
        bot = api.post(f"/api/templates/{tpl['slug']}/import", headers=auth).json()["bot"]
        assert api.get(f"/api/templates/export/{bot['id']}", headers=auth).is_success
        page = api.post("/api/pages", headers=auth, json={
            "title": "Tasks", "sections": [{"id": "s", "items": [{"id": "i", "text": "one"}]}],
        }).json()["page"]
        url = "/api/pages/" + page["id"]
        assert api.get(url + "/view").status_code == 401
        assert api.get(url + "/view", headers=auth).is_success
        assert api.get(url + "/view").is_success
        assert api.get(url).status_code == 401
        assert api.post(url + "/comment", json={"body": "hi"}).status_code == 401
        headers = {"X-Page-Action": "1"}
        assert api.post(url + "/comment", headers=headers, json={"body": "hi"}).is_success
        changed = api.post(url + "/action", headers=headers, json={
            "action": "toggle_item", "section_id": "s", "item_id": "i",
        }).json()["page"]
        assert changed["sections"][0]["items"][0]["done"]
