"""Edition slug：一律以 Game 名為基底，只含英數與連字號。"""
from django.test import TestCase

from game.models import Edition, Game
from game.slugs import build_edition_slug_base
from translation.models import Tribe


class EditionSlugTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.en = Tribe.objects.create(name="en - English", language="en")
        cls.zh = Tribe.objects.create(name="zh - 華文", language="zh")
        cls.game = Game.objects.create(canonical_name="Ticket to Ride: Europe")

    def make(self, **kw):
        kw.setdefault("game", self.game)
        kw.setdefault("language", self.en)
        return Edition.objects.create(**kw)

    def test_uses_game_name_not_edition_name(self):
        e = self.make(name="Deluxe Edition", release_year=2026)
        self.assertEqual(e.slug, "ticket-to-ride-europe-2026")

    def test_non_english_adds_language_code(self):
        e = self.make(name="鐵道任務：歐洲篇", language=self.zh, release_year=2026)
        self.assertEqual(e.slug, "ticket-to-ride-europe-zh-2026")

    def test_collision_appends_edition_name(self):
        a = self.make(name="A Edition", release_year=2026)
        b = self.make(name="Deluxe Edition", release_year=2026)
        self.assertEqual(a.slug, "ticket-to-ride-europe-2026")
        self.assertEqual(b.slug, "ticket-to-ride-europe-2026-deluxe-edition")

    def test_collision_without_ascii_name_gets_uuid_prefix(self):
        self.make(name="A", release_year=2026)
        b = self.make(name="豪華版", release_year=2026)
        self.assertEqual(b.slug, f"ticket-to-ride-europe-2026-{str(b.pk)[:6]}")

    def test_collision_with_same_name_gets_uuid_prefix(self):
        # 沒有年份時 DB 唯一限制不攔同名，slug 才會連「加名稱」都撞到
        self.make(name="Deluxe")
        self.make(name="Deluxe")
        c = self.make(name="Deluxe")
        self.assertEqual(c.slug, f"ticket-to-ride-europe-{str(c.pk)[:6]}")

    def test_cjk_game_name_falls_back_to_ascii_edition_name(self):
        g = Game.objects.create(canonical_name="卡坦島")
        e = Edition(game=g, name="Catan Deluxe", language=self.en, release_year=2019)
        self.assertEqual(build_edition_slug_base(e), "catan-deluxe-2019")

    def test_all_non_ascii_falls_back_to_edition(self):
        g = Game.objects.create(canonical_name="卡坦島")
        e = Edition(game=g, name="繁中版", language=self.zh, release_year=2019)
        self.assertEqual(build_edition_slug_base(e), "edition-zh-2019")

    def test_slug_is_ascii(self):
        g = Game.objects.create(canonical_name="Fürstenfeld")
        e = Edition(game=g, name="", language=self.en)
        self.assertEqual(build_edition_slug_base(e), "furstenfeld")
