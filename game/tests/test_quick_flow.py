"""Quick Flow：Full Flow 指向 Quick Flow、公開頁與 admin 行為。"""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from game.models import Edition, Game, Rulebook, RulebookFlowchart
from game.tests.flowchart_helpers import publish_flowchart
from translation.models import Tribe

FULL_JSON = {
    "nodes": [{"id": "n1", "type": "action", "data": {"label": "Full step"}}],
    "edges": [],
}
QUICK_JSON = {
    "nodes": [{"id": "q1", "type": "action", "data": {"label": "Quick step"}}],
    "edges": [],
}


class QuickFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        tribe, _ = Tribe.objects.get_or_create(pk=1, defaults={"language": "en", "name": "English"})
        cls.game = Game.objects.create(canonical_name="Quick Game")
        cls.edition = Edition.objects.create(game=cls.game, name="Quick Game", slug="quick-game")
        cls.rb = Rulebook.objects.create(edition=cls.edition, title="QG Rules", language=tribe)
        cls.full = RulebookFlowchart.objects.create(
            rulebook=cls.rb, ruleset="base", initial=True, react_flow_json=FULL_JSON,
        )
        cls.quick = RulebookFlowchart.objects.create(
            rulebook=cls.rb, ruleset="base", kind="quick", initial=True,
            react_flow_json=QUICK_JSON,
        )

    def test_same_ruleset_allowed_across_kinds(self):
        self.assertEqual(RulebookFlowchart.objects.filter(rulebook=self.rb).count(), 2)

    def test_quick_cannot_point_to_quick_or_full_target(self):
        self.quick.quick_flow = self.quick
        with self.assertRaises(ValidationError):
            self.quick.clean()
        self.full.quick_flow = self.full
        with self.assertRaises(ValidationError):
            self.full.clean()

    def test_display_name_uses_game_name(self):
        self.assertEqual(self.quick.display_name, "Quick Game")

    def test_quick_not_listed_as_ruleset_and_not_a_flowchart_alone(self):
        publish_flowchart(self.quick)  # 只有 Quick 公開、沒有 Full
        r = self.client.get("/games/quick-game/flowchart/")
        self.assertEqual(r.status_code, 404)

    def test_page_exposes_quick_pane_when_full_points_to_published_quick(self):
        publish_flowchart(self.full)
        publish_flowchart(self.quick)
        RulebookFlowchart.objects.filter(pk=self.full.pk).update(quick_flow=self.quick)
        html = self.client.get("/games/quick-game/flowchart/").content.decode()
        self.assertIn('data-fc-mode="quick"', html)
        self.assertIn('id="fc-viewer-q0"', html)
        self.assertIn('data-first-quick="q0"', html)
        self.assertEqual(html.count('id="fc-viewer-q0"'), 1)

    def test_unpublished_quick_gives_no_pane(self):
        publish_flowchart(self.full)
        RulebookFlowchart.objects.filter(pk=self.full.pk).update(quick_flow=self.quick)
        html = self.client.get("/games/quick-game/flowchart/").content.decode()
        self.assertNotIn('id="fc-viewer-q0"', html)
        self.assertIn('data-first-quick=""', html)


class QuickFlowPreviewTests(TestCase):
    """編輯頁「預覽」帶 ?preview=<quick id>：開頁就是 Quick 模式，顯示草稿。"""

    @classmethod
    def setUpTestData(cls):
        tribe, _ = Tribe.objects.get_or_create(pk=1, defaults={"language": "en", "name": "English"})
        cls.user = get_user_model().objects.create_superuser("pv", "pv@example.com", "pw")
        game = Game.objects.create(canonical_name="Preview Game")
        ed = Edition.objects.create(game=game, name="Preview Game", slug="preview-game")
        rb = Rulebook.objects.create(edition=ed, title="PG Rules", language=tribe)
        cls.full = publish_flowchart(RulebookFlowchart.objects.create(
            rulebook=rb, ruleset="base", initial=True, react_flow_json=FULL_JSON,
        )) or RulebookFlowchart.objects.get(rulebook=rb, kind="full")
        # Quick 只有草稿、從未發布，也沒有任何 Full 指向它
        cls.quick = RulebookFlowchart.objects.create(
            rulebook=rb, ruleset="base", kind="quick", react_flow_json=QUICK_JSON,
        )

    def test_preview_quick_opens_in_quick_mode_with_draft(self):
        self.client.force_login(self.user)
        html = self.client.get(f"/games/preview-game/flowchart/?preview={self.quick.pk}").content.decode()
        self.assertIn('data-start-quick="q0"', html)
        self.assertIn('data-first-quick="q0"', html)
        self.assertIn("Quick step", html)

    def test_anonymous_cannot_preview_quick(self):
        html = self.client.get(f"/games/preview-game/flowchart/?preview={self.quick.pk}").content.decode()
        self.assertIn('data-start-quick=""', html)
        self.assertNotIn("Quick step", html)


class QuickFlowSaveTests(TestCase):
    """編輯器 Save 帶 kind，Quick Flow 的存檔不能蓋到同 ruleset 的 Full Flow。"""

    @classmethod
    def setUpTestData(cls):
        tribe, _ = Tribe.objects.get_or_create(pk=1, defaults={"language": "en", "name": "English"})
        cls.user = get_user_model().objects.create_superuser("sv", "sv@example.com", "pw")
        game = Game.objects.create(canonical_name="Save Game")
        ed = Edition.objects.create(game=game, name="Save Game", slug="save-game")
        rb = Rulebook.objects.create(edition=ed, title="SG Rules", language=tribe)
        cls.full = RulebookFlowchart.objects.create(
            rulebook=rb, ruleset="base", react_flow_json=FULL_JSON, adjusted_json=FULL_JSON,
        )
        cls.quick = RulebookFlowchart.objects.create(
            rulebook=rb, ruleset="base", kind="quick", react_flow_json=QUICK_JSON,
        )
        cls.rb = rb

    def setUp(self):
        self.client.force_login(self.user)

    def _patch(self, query):
        import json
        return self.client.patch(
            f"/api/game/rulebooks/{self.rb.id}/flowchart/adjust/?ruleset=base{query}",
            data=json.dumps({"detail": "detailed", "adjusted_json": QUICK_JSON}),
            content_type="application/json",
        )

    def test_patch_with_kind_quick_only_touches_quick(self):
        self.assertEqual(self._patch("&kind=quick").status_code, 200)
        self.full.refresh_from_db()
        self.quick.refresh_from_db()
        self.assertEqual(self.full.adjusted_json, FULL_JSON)
        self.assertEqual(self.quick.adjusted_json, QUICK_JSON)

    def test_change_form_adjust_url_is_not_html_escaped(self):
        r = self.client.get(
            reverse("admin:game_rulebookflowchart_change", args=[self.quick.pk])
        )
        html = r.content.decode()
        # escapejs 把 & 與 = 編成 & / =，JS 字串執行時會還原成正確的 URL
        self.assertIn("\\u0026kind\\u003Dquick", html)
        self.assertNotIn("&amp;kind", html)


class QuickFlowAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        tribe, _ = Tribe.objects.get_or_create(pk=1, defaults={"language": "en", "name": "English"})
        cls.admin = get_user_model().objects.create_superuser("qa", "qa@example.com", "pw")
        game = Game.objects.create(canonical_name="Admin Game")
        ed = Edition.objects.create(game=game, name="Admin Game", slug="admin-game")
        rb = Rulebook.objects.create(edition=ed, title="AG Rules", language=tribe)
        cls.f1 = RulebookFlowchart.objects.create(rulebook=rb, ruleset="a", react_flow_json=FULL_JSON)
        cls.f2 = RulebookFlowchart.objects.create(rulebook=rb, ruleset="b", react_flow_json=FULL_JSON)

    def setUp(self):
        self.client.force_login(self.admin)

    def test_create_quick_flow_action_links_selected_fulls(self):
        url = reverse("admin:game_rulebookflowchart_changelist")
        r = self.client.post(url, {
            "action": "create_quick_flow",
            "_selected_action": [str(self.f1.pk), str(self.f2.pk)],
        })
        self.assertEqual(r.status_code, 302)
        quick = RulebookFlowchart.objects.get(kind="quick")
        self.assertEqual(quick.ruleset, "a")
        for f in (self.f1, self.f2):
            f.refresh_from_db()
            self.assertEqual(f.quick_flow_id, quick.pk)
        self.assertEqual(quick.full_flows.count(), 2)

    def test_quick_flow_autocomplete_lists_only_same_game_quicks_by_ruleset(self):
        tribe, _ = Tribe.objects.get_or_create(pk=1, defaults={"language": "en", "name": "English"})
        q_same = RulebookFlowchart.objects.create(
            rulebook=self.f1.rulebook, ruleset="fast-play", kind="quick", react_flow_json=FULL_JSON,
        )
        other_game = Game.objects.create(canonical_name="Other Game")
        other_ed = Edition.objects.create(game=other_game, name="Other Game", slug="other-game")
        other_rb = Rulebook.objects.create(edition=other_ed, title="OG Rules", language=tribe)
        RulebookFlowchart.objects.create(
            rulebook=other_rb, ruleset="fast-other", kind="quick", react_flow_json=FULL_JSON,
        )
        r = self.client.get(
            reverse("admin:autocomplete"),
            {"term": "fast", "app_label": "game", "model_name": "rulebookflowchart",
             "field_name": "quick_flow"},
            HTTP_REFERER=f"http://testserver/power/game/rulebookflowchart/{self.f1.pk}/change/",
        )
        self.assertEqual(r.status_code, 200)
        results = r.json()["results"]
        self.assertEqual([x["text"] for x in results], ["fast-play"])
        self.assertEqual(results[0]["id"], str(q_same.pk))

    def test_changelist_renders_quick_flow_column(self):
        self.client.post(reverse("admin:game_rulebookflowchart_changelist"), {
            "action": "create_quick_flow", "_selected_action": [str(self.f1.pk)],
        })
        r = self.client.get(reverse("admin:game_rulebookflowchart_changelist"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Admin Game · a")
