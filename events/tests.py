"""
活動審核發布（events/review.py）。

重點：staff 改不到公開內容、公開版只在核准時更新、核准綁定內容雜湊、
milestone 刪除以 is_live=False 傳遞。
"""

import datetime as dt
import re

from django.contrib.auth.models import Permission, User
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse

from events import review as er
from events.models import (
    Event, EventGame, EventMilestone, EventMilestonePublication, EventPublication, EventReview,
)
from game.models import Edition, Game
from translation.models import Tribe


def _user(username, *codenames, staff=True):
    user = User.objects.create_user(username=username, password="pw", is_staff=staff)
    if codenames:
        user.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="events", codename__in=codenames,
        ))
    return User.objects.get(pk=user.pk)   # 重新取一份，避免權限快取


STAFF_PERMS = ("view_event", "add_event", "change_event",
               "view_eventmilestone", "add_eventmilestone", "change_eventmilestone", "delete_eventmilestone")


class EventReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # 建 User 會連帶建 Member，Member.tribe 預設指向 pk=1
        Tribe.objects.get_or_create(pk=1, defaults={"language": "en", "name": "English"})
        cls.staff = _user("staff", *STAFF_PERMS)
        cls.admin = User.objects.create_superuser("boss", password="pw")
        cls.game = Game.objects.create(canonical_name="Contest Game")
        cls.other_game = Game.objects.create(canonical_name="Edition Game")
        cls.edition = Edition.objects.create(game=cls.other_game, name="Edition Game", slug="edition-game")

    def setUp(self):
        self.event = Event.objects.create(
            event_type="contest", event_subtype="design_contest", title="Design Cup",
            start_date=dt.date(2027, 3, 1), end_date=dt.date(2027, 6, 30),
        )
        self.m1 = EventMilestone.objects.create(
            event=self.event, milestone_type="registration_close", date=dt.date(2027, 4, 1))
        self.m2 = EventMilestone.objects.create(
            event=self.event, milestone_type="submission_deadline", date=dt.date(2027, 5, 15))
        EventGame.objects.create(event=self.event, game=self.game, role="tournament_title")
        EventGame.objects.create(event=self.event, edition=self.edition, role="award_nominee")
        er.refresh_content_hash(self.event)

    def _state(self):
        self.event.refresh_from_db()
        er.refresh_content_hash(self.event)
        return er.review_state(self.event)

    def _approve(self):
        er.refresh_content_hash(self.event)
        return er.approve(self.event, self.admin, self.event.content_hash)

    # ── 基本流程 ──

    def test_slug_generated(self):
        self.assertEqual(self.event.slug, "design-cup-2027")

    def test_submit_then_approve_publishes_snapshot(self):
        self.assertEqual(self._state(), er.State.DRAFT)
        er.submit(self.event, self.staff)
        self.assertEqual(self._state(), er.State.PENDING)
        self.assertEqual(er.pending_review_queryset().count(), 1)

        self._approve()
        self.assertEqual(self._state(), er.State.LIVE)
        pub = EventPublication.objects.get(pk=self.event.pk)
        self.assertTrue(pub.is_live)
        self.assertEqual(pub.approved_by_name, "boss")
        self.assertEqual(pub.content["title"], "Design Cup")
        self.assertEqual(set(pub.game_ids), {self.game.id, self.other_game.id})
        self.assertEqual(
            set(EventMilestonePublication.objects.filter(is_live=True).values_list("pk", flat=True)),
            {self.m1.pk, self.m2.pk},
        )
        self.assertEqual(EventPublication.objects.live().filter(game_ids__contains=[self.other_game.id]).count(), 1)

    def test_staff_cannot_approve(self):
        with self.assertRaises(PermissionDenied):
            er.approve(self.event, self.staff, self.event.content_hash)
        self.assertFalse(EventPublication.objects.exists())

    def test_reject(self):
        er.submit(self.event, self.staff)
        er.reject(self.event, self.admin, self.event.content_hash, "日期不對")
        self.assertEqual(self._state(), er.State.REJECTED)
        self.assertFalse(EventPublication.objects.exists())

    def test_withdraw(self):
        er.submit(self.event, self.staff)
        er.withdraw(self.event, self.staff)
        self.assertEqual(self._state(), er.State.DRAFT)
        with self.assertRaises(er.ReviewError):
            er.withdraw(self.event, self.staff)

    # ── 發布後修改 ──

    def test_edit_after_publish_keeps_live_version(self):
        self._approve()
        Event.objects.filter(pk=self.event.pk).update(title="Design Cup RENAMED")
        self.assertEqual(self._state(), er.State.LIVE_WITH_CHANGES)
        pub = EventPublication.objects.get(pk=self.event.pk)
        self.assertEqual(pub.content["title"], "Design Cup")

    def test_child_edit_changes_hash(self):
        self._approve()
        EventMilestone.objects.create(event=self.event, milestone_type="results_announced", date=dt.date(2027, 7, 1))
        self.assertEqual(self._state(), er.State.LIVE_WITH_CHANGES)

    def test_renaming_linked_game_does_not_mark_changed(self):
        self._approve()
        Game.objects.filter(pk=self.game.pk).update(canonical_name="Renamed Game")
        self.assertEqual(self._state(), er.State.LIVE)

    def test_reapprove_marks_deleted_milestone_not_live(self):
        self._approve()
        m2_pk = self.m2.pk   # delete() 之後 instance.pk 會變 None
        self.m2.delete()
        self._approve()
        self.assertTrue(EventMilestonePublication.objects.get(pk=self.m1.pk).is_live)
        self.assertFalse(EventMilestonePublication.objects.get(pk=m2_pk).is_live)

    def test_stale_hash_rejected(self):
        er.refresh_content_hash(self.event)
        seen = self.event.content_hash
        EventMilestone.objects.create(event=self.event, milestone_type="other", date=dt.date(2027, 8, 1))
        with self.assertRaises(er.ReviewError):
            er.approve(self.event, self.admin, seen)
        self.assertFalse(EventPublication.objects.exists())

    def test_unpublish(self):
        self._approve()
        er.unpublish(self.event, self.admin)
        self.assertFalse(EventPublication.objects.get(pk=self.event.pk).is_live)
        self.assertEqual(self._state(), er.State.DRAFT)
        with self.assertRaises(er.ReviewError):
            er.unpublish(self.event, self.admin)

    def test_submit_same_as_live_refused(self):
        self._approve()
        with self.assertRaises(er.ReviewError):
            er.submit(self.event, self.staff)

    def test_slug_taken_by_other_publication_blocks_approve(self):
        EventPublication.objects.create(
            id="00000000-0000-0000-0000-000000000001", content={}, content_hash="x",
            event_type="other", slug=self.event.slug, start_date=dt.date(2020, 1, 1),
            schedule_status="scheduled",
        )
        with self.assertRaises(er.ReviewError):
            self._approve()

    # ── admin ──

    def test_admin_state_filter_and_review_page(self):
        er.submit(self.event, self.staff)
        self.client.force_login(self.admin)
        url = reverse("admin:events_event_changelist") + "?review=pending"
        resp = self.client.get(url)
        self.assertContains(resp, "Design Cup")
        resp = self.client.get(reverse("admin:events_event_review", args=[self.event.pk]))
        self.assertContains(resp, "核准並發布")
        resp = self.client.post(
            reverse("admin:events_event_review", args=[self.event.pk]),
            {"decision": "approve", "expected_hash": self.event.content_hash},
        )
        self.assertRedirects(resp, reverse("admin:events_event_changelist"), fetch_redirect_response=False)
        self.assertTrue(EventPublication.objects.get(pk=self.event.pk).is_live)

    def test_admin_list_defaults_to_pending(self):
        other = Event.objects.create(event_type="other", title="Draft Only", start_date=dt.date(2027, 9, 1))
        er.refresh_content_hash(other)
        er.submit(self.event, self.staff)
        self.client.force_login(self.admin)
        base = reverse("admin:events_event_changelist")

        resp = self.client.get(base + "?q=Cup")
        self.assertRedirects(resp, base + "?q=Cup&review=pending", fetch_redirect_response=False)

        resp = self.client.get(base + "?review=pending")
        self.assertContains(resp, "Design Cup")
        self.assertNotContains(resp, "Draft Only")

        resp = self.client.get(base + "?review=all")
        self.assertContains(resp, "Design Cup")
        self.assertContains(resp, "Draft Only")

    def _batch_approve(self, user, *events):
        self.client.force_login(user)
        return self.client.post(
            reverse("admin:events_event_changelist"),
            {"action": "approve_selected", "_selected_action": [str(e.pk) for e in events]},
            follow=True,
        )

    def test_batch_approve_only_pending_and_only_submitted_version(self):
        draft = Event.objects.create(event_type="other", title="Never Submitted", start_date=dt.date(2027, 9, 1))
        stale = Event.objects.create(event_type="other", title="Edited After Submit", start_date=dt.date(2027, 10, 1))
        er.refresh_content_hash(draft)
        er.refresh_content_hash(stale)
        er.submit(self.event, self.staff)
        er.submit(stale, self.staff)
        Event.objects.filter(pk=stale.pk).update(title="Edited After Submit v2")

        resp = self._batch_approve(self.admin, self.event, draft, stale)
        self.assertContains(resp, "已核准並發布 1 筆")
        self.assertTrue(EventPublication.objects.get(pk=self.event.pk).is_live)
        self.assertFalse(EventPublication.objects.filter(pk=draft.pk).exists())
        self.assertFalse(EventPublication.objects.filter(pk=stale.pk).exists())

    def test_batch_approve_action_hidden_from_staff(self):
        er.submit(self.event, self.staff)
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("admin:events_event_changelist") + "?review=all")
        self.assertNotContains(resp, "approve_selected")
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("admin:events_event_changelist") + "?review=all")
        self.assertContains(resp, "approve_selected")

    def test_batch_approve_refused_for_staff(self):
        er.submit(self.event, self.staff)
        self._batch_approve(self.staff, self.event)
        self.assertFalse(EventPublication.objects.exists())

    # ── 沒有開始日（比賽常查不到徵件開始日） ──

    def test_event_without_start_date_publishes_via_milestones(self):
        e = Event.objects.create(event_type="contest", event_subtype="design_contest", title="Mystery Contest")
        EventMilestone.objects.create(event=e, milestone_type="submission_deadline", date=dt.date(2027, 8, 31))
        self.assertEqual(e.slug, "mystery-contest")
        er.refresh_content_hash(e)
        er.submit(e, self.staff)
        er.approve(e, self.admin, e.content_hash)
        pub = EventPublication.objects.get(pk=e.pk)
        self.assertIsNone(pub.start_date)
        self.assertEqual(pub.milestones.get().date, dt.date(2027, 8, 31))
        self.assertEqual(er.review_state(e), er.State.LIVE)

    def test_no_dates_at_all_cannot_publish(self):
        e = Event.objects.create(event_type="contest", event_subtype="design_contest", title="Dateless")
        er.refresh_content_hash(e)
        problems = er.validate_for_publish(e)
        self.assertTrue(any("至少填一個日期" in p for p in problems))
        with self.assertRaises(er.ReviewError):
            er.approve(e, self.admin, e.content_hash)
        self.assertFalse(EventPublication.objects.exists())

    def test_end_date_only_can_publish(self):
        e = Event.objects.create(event_type="contest", event_subtype="design_contest", title="Ends Only", end_date=dt.date(2027, 9, 30))
        er.refresh_content_hash(e)
        self.assertEqual(er.validate_for_publish(e), [])
        er.approve(e, self.admin, e.content_hash)
        pub = EventPublication.objects.get(pk=e.pk)
        self.assertIsNone(pub.start_date)
        self.assertEqual(pub.end_date, dt.date(2027, 9, 30))

    def test_admin_changelist_with_dateless_event(self):
        Event.objects.create(event_type="other", title="Dateless Listed")
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("admin:events_event_changelist") + "?review=all")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Dateless Listed")

    def test_admin_staff_cannot_open_review_page(self):
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("admin:events_event_review", args=[self.event.pk]))
        self.assertEqual(resp.status_code, 403)

    def test_admin_change_page_and_submit(self):
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("admin:events_event_change", args=[self.event.pk]))
        self.assertContains(resp, "審核狀態：草稿")
        self.assertNotContains(resp, "前往審核")
        self.client.post(reverse("admin:events_event_submit_review", args=[self.event.pk]), {"comment": "請看"})
        self.assertEqual(EventReview.objects.get().action, EventReview.Action.SUBMITTED)


# ─── 前台 ──────────────────────────────────────────

import uuid as _uuid

from events import selectors as sel


def _pub(title, start=None, end=None, precision="day", event_type="convention", live=True,
         translations=(), city="Essen", country="DE", slug=None, event_subtype="", **content):
    pid = _uuid.uuid4()
    c = {
        "title": title, "summary": "", "translations": list(translations),
        "start_date": start.isoformat() if start else None,
        "end_date": end.isoformat() if end else None,
        "start_time": None, "end_time": None, "timezone": "Europe/Berlin",
        "venue": "", "city": city, "country_code": country, "url": "", "image": "",
        "milestones": [], "games": [], "entities": [],
        "display": {"series_name": "", "series_slug": "", "games": {}, "editions": {}, "entities": {}},
    }
    c.update(content)
    return EventPublication.objects.create(
        id=pid, content=c, content_hash="x", event_type=event_type, event_subtype=event_subtype,
        slug=slug or f"{title.lower().replace(' ', '-')}-{str(pid)[:4]}",
        start_date=start, end_date=end, date_precision=precision,
        schedule_status="scheduled", country_code=country, is_live=live,
    )


def _ms(pub, date, mtype="registration_close", precision="day", live=True):
    return EventMilestonePublication.objects.create(
        id=_uuid.uuid4(), publication=pub, milestone_type=mtype, date=date,
        date_precision=precision, is_live=live,
    )


def _titles(data):
    dated = {i.title for items in [d.items for w in data.weeks for d in w if d.in_month] for i in items}
    return dated, {i.title for i in data.undated}


class FrontendSelectorTests(TestCase):
    def test_cross_month_event_in_both_months(self):
        _pub("Spiel", dt.date(2027, 3, 30), dt.date(2027, 4, 2))
        mar = sel.month_items(2027, 3, "en")
        apr = sel.month_items(2027, 4, "en")
        self.assertIn("Spiel", _titles(mar)[0])
        self.assertIn("Spiel", _titles(apr)[0])
        # 清單：四月那筆放在 4/1（當月第一天），附完整區間
        (first_day, items), = apr.agenda
        self.assertEqual(first_day, dt.date(2027, 4, 1))
        self.assertEqual(items[0].date_text, "Mar 30 – Apr 2, 2027")

    def test_end_only_event_shows_on_end_day(self):
        _pub("Deadline Cup", end=dt.date(2027, 5, 20), event_type="contest", event_subtype="design_contest")
        data = sel.month_items(2027, 5, "en")
        day = next(d for w in data.weeks for d in w if d.date == dt.date(2027, 5, 20))
        self.assertEqual([i.title for i in day.items], ["Deadline Cup"])

    def test_milestones_and_unpublished(self):
        live = _pub("Live Contest", event_type="contest", event_subtype="design_contest", end=dt.date(2027, 9, 1))
        _ms(live, dt.date(2027, 6, 15))
        _ms(live, dt.date(2027, 6, 16), live=False)
        gone = _pub("Withdrawn", dt.date(2027, 6, 10), live=False)
        _ms(gone, dt.date(2027, 6, 20))
        data = sel.month_items(2027, 6, "en")
        dated, _ = _titles(data)
        self.assertEqual(dated, {"Live Contest"})
        days = [d.date for w in data.weeks for d in w if d.in_month and d.items]
        self.assertEqual(days, [dt.date(2027, 6, 15)])

    def test_quarter_precision_in_each_month_of_quarter(self):
        _pub("Big Release", dt.date(2027, 1, 1), precision="quarter", event_type="product", event_subtype="release")
        for m in (1, 2, 3):
            dated, undated = _titles(sel.month_items(2027, m, "en"))
            self.assertIn("Big Release", undated)
            self.assertNotIn("Big Release", dated)
        self.assertNotIn("Big Release", _titles(sel.month_items(2027, 4, "en"))[1])
        item = sel.month_items(2027, 2, "ja").undated[0]
        self.assertEqual(item.date_text, "2027年 Q1")

    def test_type_filter(self):
        _pub("Con", dt.date(2027, 7, 1), event_type="convention")
        _pub("Tour", dt.date(2027, 7, 2), event_type="contest", event_subtype="tournament")
        dated, _ = _titles(sel.month_items(2027, 7, "en", event_type="contest"))
        self.assertEqual(dated, {"Tour"})


class FrontendViewTests(TestCase):
    def test_calendar_page_and_bad_month(self):
        _pub("Spiel Essen", dt.date(2027, 10, 7), dt.date(2027, 10, 10))
        resp = self.client.get(reverse("events:calendar") + "?month=2027-10")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Spiel Essen")
        self.assertContains(resp, 'rel="canonical" href="http')
        self.assertContains(resp, "?month=2027-10")
        for bad in ("abc", "2027-13", "1900-01"):
            self.assertEqual(self.client.get(reverse("events:calendar") + f"?month={bad}").status_code, 200)

    def test_filter_params_are_noindex(self):
        resp = self.client.get(reverse("events:calendar") + "?view=list")
        self.assertContains(resp, 'name="robots" content="noindex')
        resp = self.client.get(reverse("events:calendar"))
        self.assertNotContains(resp, 'name="robots" content="noindex')

    def test_translation_fallback(self):
        _pub("Original Title", dt.date(2027, 10, 7),
             translations=[{"language": "ja", "title": "日本語タイトル", "summary": ""}])
        _pub("Only Original", dt.date(2027, 10, 8))
        resp = self.client.get("/ja/events/?month=2027-10")
        self.assertContains(resp, "日本語タイトル")
        self.assertNotContains(resp, "Original Title")
        self.assertContains(resp, "Only Original")

    def test_detail_page(self):
        p = _pub("Spiel Essen", dt.date(2027, 10, 7), dt.date(2027, 10, 10), slug="spiel-essen-2027")
        _ms(p, dt.date(2027, 6, 1), mtype="registration_open")
        resp = self.client.get(reverse("events:detail", kwargs={"slug": "spiel-essen-2027"}))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, '"@type": "Event"')
        self.assertContains(resp, '"startDate": "2027-10-07"')
        self.assertContains(resp, "events.milestone.registration_open")  # 測試 DB 沒有文案，回 key

    def test_detail_unicode_slug(self):
        _pub("卡坦島大賽", dt.date(2027, 10, 7), slug="卡坦島大賽-2027")
        resp = self.client.get(reverse("events:detail", kwargs={"slug": "卡坦島大賽-2027"}))
        self.assertEqual(resp.status_code, 200)

    def test_detail_unpublished_404(self):
        _pub("Gone", dt.date(2027, 10, 7), slug="gone-2027", live=False)
        resp = self.client.get(reverse("events:detail", kwargs={"slug": "gone-2027"}))
        self.assertEqual(resp.status_code, 404)

    def test_detail_without_start_date_has_no_event_jsonld(self):
        _pub("Ends Only", end=dt.date(2027, 9, 30), slug="ends-only")
        resp = self.client.get(reverse("events:detail", kwargs={"slug": "ends-only"}))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, '"@type": "Event"')

    def test_anonymous_no_cookies(self):
        _pub("Spiel Essen", dt.date(2027, 10, 7), slug="spiel-essen-cookie")
        for url in (reverse("events:calendar") + "?month=2027-10",
                    reverse("events:detail", kwargs={"slug": "spiel-essen-cookie"})):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertFalse(resp.cookies, f"{url} 設了 cookie：{list(resp.cookies)}")


class CountryNameTests(TestCase):
    def test_country_name(self):
        self.assertEqual(sel.country_name("DE", "en"), "Germany")
        self.assertEqual(sel.country_name("de", "zh"), "德國")    # 小寫也查得到
        self.assertEqual(sel.country_name("TW", "ja"), "台湾")
        self.assertEqual(sel.country_name("ZZ", "en"), "ZZ")     # 查不到回代碼
        self.assertEqual(sel.country_name("", "en"), "")

    def test_location_in_pages(self):
        _pub("Spiel Essen", dt.date(2027, 10, 7), slug="spiel-essen-loc")
        resp = self.client.get("/de/events/spiel-essen-loc/")
        self.assertContains(resp, "Essen, Deutschland")
        resp = self.client.get("/zh/events/?month=2027-10&view=list")
        self.assertContains(resp, "Essen, 德國")


class UpcomingTests(TestCase):
    TODAY = dt.date(2027, 3, 10)

    def _up(self, **kw):
        kw.setdefault("today", self.TODAY)
        return sel.upcoming_items("en", **kw)

    def _titles(self, data):
        return (
            [i.title for i in data.ongoing],
            [[i.title for i in items] for _, _, items in data.months],
            [i.title for i in data.undated],
        )

    def test_ongoing_future_past_and_horizon(self):
        _pub("Running", dt.date(2027, 3, 8), dt.date(2027, 3, 12))          # 進行中
        _pub("Starts Today", dt.date(2027, 3, 10), dt.date(2027, 3, 11))    # 今天開始 → 不算進行中
        _pub("Ended Yesterday", dt.date(2027, 3, 1), dt.date(2027, 3, 9))
        _pub("Soon", dt.date(2027, 4, 5))
        _pub("Far Away", dt.date(2027, 12, 1))                              # 超出 6 個月（到 8/31）
        data = self._up()
        ongoing, months, _ = self._titles(data)
        self.assertEqual(ongoing, ["Running"])
        self.assertEqual(months, [["Starts Today"], ["Soon"]])
        self.assertEqual([(y, m) for y, m, _ in data.months], [(2027, 3), (2027, 4)])
        self.assertEqual(data.horizon_end, dt.date(2027, 8, 31))
        # 展開到 12 個月才看得到
        self.assertIn(["Far Away"], self._titles(self._up(months=12))[1])

    def test_milestones_future_only_and_sorted_with_events(self):
        p = _pub("Contest", end=dt.date(2027, 6, 30), event_type="contest", event_subtype="design_contest")
        _ms(p, dt.date(2027, 3, 9))                        # 昨天，不列
        _ms(p, dt.date(2027, 3, 20), mtype="judging")
        _ms(p, dt.date(2027, 4, 2), live=False)            # 已下架，不列
        _pub("Con", dt.date(2027, 3, 20))                  # 同一天：活動排在子日期前面
        _, months, _ = self._titles(self._up())
        # 3 月：活動 Con、比賽的評審子日期。比賽有子日期，所以它本身（結束日 6/30）不再以活動身分出現。
        self.assertEqual(months, [["Con", "Contest"]])
        march = self._up().months[0][2]
        self.assertEqual([i.kind for i in march], ["event", "milestone"])

    def test_unpublished_and_type_filter(self):
        _pub("Gone", dt.date(2027, 4, 1), live=False)
        _pub("Con", dt.date(2027, 4, 2), event_type="convention")
        _pub("Tour", dt.date(2027, 4, 3), event_type="contest")
        self.assertEqual(self._titles(self._up(event_type="contest"))[1], [["Tour"]])
        self.assertNotIn("Gone", sum(self._titles(self._up())[1], []))

    def test_undated_periods(self):
        _pub("Q1 Release", dt.date(2027, 1, 1), precision="quarter", event_type="product", event_subtype="release")  # 到 3 月底，還沒過完
        _pub("Q4 Last Year", dt.date(2026, 10, 1), precision="quarter", event_type="product", event_subtype="release")  # 已過
        _pub("Q2 Release", dt.date(2027, 4, 1), precision="quarter", event_type="product", event_subtype="release")
        _pub("Year Release", dt.date(2027, 1, 1), precision="year", event_type="product", event_subtype="release")
        _pub("Q4 Release", dt.date(2027, 10, 1), precision="quarter", event_type="product", event_subtype="release")  # 超出 6 個月
        data = self._up()
        self.assertEqual(self._titles(data)[2], ["Q1 Release", "Year Release", "Q2 Release"])
        self.assertTrue(data.undated[0].date_text.startswith("Q1"))

    def test_empty(self):
        self.assertTrue(self._up().is_empty)

    def test_horizon_wraps_year(self):
        self.assertEqual(sel._horizon_end(dt.date(2027, 11, 15), 6), dt.date(2028, 4, 30))
        self.assertEqual(sel._horizon_end(dt.date(2027, 12, 31), 24), dt.date(2029, 11, 30))


class UpcomingViewTests(TestCase):
    def test_page(self):
        soon = dt.date.today() + dt.timedelta(days=20)
        _pub("Spiel Soon", soon, slug="spiel-soon")
        resp = self.client.get(reverse("events:upcoming"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Spiel Soon")
        self.assertNotContains(resp, 'name="robots" content="noindex')
        self.assertFalse(resp.cookies)
        self.assertEqual(self.client.get("/zh/events/upcoming/").status_code, 200)

    def test_params(self):
        resp = self.client.get(reverse("events:upcoming") + "?months=12")
        self.assertContains(resp, 'name="robots" content="noindex')
        for bad in ("abc", "7", "-1", "999"):
            self.assertEqual(self.client.get(reverse("events:upcoming") + f"?months={bad}").status_code, 200)
        # 最大範圍沒有「顯示更晚」
        self.assertNotContains(self.client.get(reverse("events:upcoming") + "?months=24"), "events.upcoming.more")

    def test_route_not_shadowed_by_slug(self):
        # /events/upcoming/ 走固定路由，而不是找 slug="upcoming" 的活動
        self.assertEqual(self.client.get("/events/upcoming/").resolver_match.view_name, "events:upcoming")

    def test_reserved_slug(self):
        e = Event.objects.create(event_type="other", title="Upcoming", end_date=dt.date(2027, 5, 1))
        self.assertEqual(e.slug, "upcoming-event")
        Event.objects.filter(pk=e.pk).update(slug="upcoming")
        e.refresh_from_db()
        self.assertTrue(any("系統保留" in p for p in er.validate_for_publish(e)))

    def test_calendar_links_to_upcoming(self):
        self.assertContains(self.client.get(reverse("events:calendar")), reverse("events:upcoming"))


class TypeFilterTests(TestCase):
    def _chips(self, url):
        html = self.client.get(url).content.decode()
        return re.findall(r'class="ev-chip[^"]*" href="[^"]*"', html)

    def test_only_types_with_live_events(self):
        _pub("Con", dt.date(2027, 4, 2), event_type="convention")
        _pub("Tour", dt.date(2027, 4, 3), event_type="contest")
        _pub("Hidden", dt.date(2027, 4, 4), event_type="award", live=False)   # 已下架不算
        self.assertEqual(sel.available_types(), ["convention", "contest"])
        for url in (reverse("events:calendar"), reverse("events:upcoming")):
            html = self.client.get(url).content.decode()
            self.assertIn("type=convention", html)
            self.assertIn("type=contest", html)
            self.assertNotIn("type=award", html)
            self.assertNotIn("type=training", html)

    def test_selected_type_always_listed(self):
        _pub("Con", dt.date(2027, 4, 2), event_type="convention")
        _pub("Tour", dt.date(2027, 4, 3), event_type="contest")
        self.assertEqual(sel.available_types("award"), ["convention", "contest", "award"])
        html = self.client.get(reverse("events:calendar") + "?type=award").content.decode()
        self.assertIn("type=award", html)

    def test_single_type_hides_filter_bar(self):
        _pub("Con", dt.date(2027, 4, 2), event_type="convention")
        for url in (reverse("events:calendar"), reverse("events:upcoming")):
            self.assertNotIn("ev-filters", self.client.get(url).content.decode())
        self.assertNotIn("ev-filters", self.client.get(reverse("events:calendar")).content.decode())

    def test_no_events_hides_filter_bar(self):
        self.assertNotIn("ev-filters", self.client.get(reverse("events:calendar")).content.decode())


# ─── 大類／子類 ────────────────────────────────────

import importlib

from django.core.exceptions import ValidationError


class CategorySubtypeTests(TestCase):
    def test_clean_rejects_mismatched_subtype(self):
        ok = Event(event_type="contest", event_subtype="tournament", title="x", start_date=dt.date(2027, 1, 1))
        ok.clean()                                              # 合法
        Event(event_type="convention", event_subtype="", title="x").clean()   # 子類可留空
        for cat, sub in [("convention", "course"), ("contest", "course"), ("training", "release"), ("award", "tournament")]:
            with self.assertRaises(ValidationError, msg=(cat, sub)):
                Event(event_type=cat, event_subtype=sub, title="x").clean()

    def test_validate_for_publish_blocks_mismatch(self):
        e = Event.objects.create(event_type="training", event_subtype="release", title="Bad", end_date=dt.date(2027, 1, 1))
        er.refresh_content_hash(e)
        self.assertTrue(any("與所選大類不符" in p for p in er.validate_for_publish(e)))

    def test_empty_subtype_does_not_change_hash(self):
        """子類是後來才加的欄位：留空時雜湊要和沒有這個欄位時一樣，已發布的活動才不會全部變成「有修改」。"""
        e = Event.objects.create(event_type="convention", title="Old Con", start_date=dt.date(2027, 1, 1))
        snap = er.build_snapshot(e)
        legacy = {k: v for k, v in snap.items() if k != "event_subtype"}
        self.assertEqual(er.snapshot_hash(snap), er.snapshot_hash(legacy))
        e.event_subtype = ""
        self.assertEqual(er.snapshot_hash(er.build_snapshot(e)), er.snapshot_hash(legacy))

    def test_setting_subtype_after_publish_marks_changed(self):
        Tribe.objects.get_or_create(pk=1, defaults={"language": "en", "name": "English"})   # 建 User 會連帶建 Member
        admin = User.objects.create_superuser("boss2", password="pw")
        e = Event.objects.create(event_type="product", title="Box", start_date=dt.date(2027, 1, 1))
        er.refresh_content_hash(e)
        er.approve(e, admin, e.content_hash)
        self.assertEqual(er.review_state(e), er.State.LIVE)
        Event.objects.filter(pk=e.pk).update(event_subtype="release")
        e.refresh_from_db()
        er.refresh_content_hash(e)
        self.assertEqual(er.review_state(e), er.State.LIVE_WITH_CHANGES)
        er.approve(e, admin, e.content_hash)
        pub = EventPublication.objects.get(pk=e.pk)
        self.assertEqual((pub.event_type, pub.event_subtype), ("product", "release"))
        self.assertEqual(pub.content["event_subtype"], "release")

    def test_snapshot_diff_shows_subtype(self):
        e = Event.objects.create(event_type="training", event_subtype="course", title="Class", end_date=dt.date(2027, 1, 1))
        fields = dict((label, new) for label, _, new, _ in er.snapshot_diff(None, er.build_snapshot(e))["fields"])
        self.assertEqual(fields["大類"], "training")
        self.assertEqual(fields["子類"], "course")

    def test_available_subtypes(self):
        _pub("A", dt.date(2027, 4, 1), event_type="contest", event_subtype="tournament")
        _pub("B", dt.date(2027, 4, 2), event_type="contest", event_subtype="design_contest")
        _pub("C", dt.date(2027, 4, 3), event_type="contest")                                 # 沒子類
        _pub("D", dt.date(2027, 4, 4), event_type="contest", event_subtype="design_contest", live=False)
        _pub("E", dt.date(2027, 4, 5), event_type="training", event_subtype="course")
        self.assertEqual(sel.available_subtypes("contest"), ["design_contest", "tournament"])   # 依定義順序
        self.assertEqual(sel.available_subtypes("training"), ["course"])
        self.assertEqual(sel.available_subtypes("convention"), [])
        self.assertIn("workshop", sel.available_subtypes("training", selected="workshop"))
        self.assertEqual(sel.valid_subtype("contest", "tournament"), "tournament")
        self.assertEqual(sel.valid_subtype("training", "tournament"), "")        # 不屬於該大類
        self.assertEqual(sel.valid_subtype("", "tournament"), "")


class SubtypeFilterViewTests(TestCase):
    def setUp(self):
        _pub("Design A", dt.date(2027, 4, 1), event_type="contest", event_subtype="design_contest")
        _pub("Tour B", dt.date(2027, 4, 2), event_type="contest", event_subtype="tournament")
        _pub("Generic C", dt.date(2027, 4, 3), event_type="contest")
        _pub("Course D", dt.date(2027, 4, 4), event_type="training", event_subtype="course")
        _pub("Con E", dt.date(2027, 4, 5), event_type="convention")

    def _get(self, qs):
        return self.client.get(reverse("events:calendar") + "?month=2027-04&view=list" + qs).content.decode()

    def test_category_filter_includes_all_its_subtypes(self):
        html = self._get("&type=contest")
        for t in ("Design A", "Tour B", "Generic C"):
            self.assertIn(t, html)
        self.assertNotIn("Course D", html)

    def test_subtype_filter(self):
        html = self._get("&type=contest&sub=tournament")
        self.assertIn("Tour B", html)
        self.assertNotIn("Design A", html)
        self.assertNotIn("Generic C", html)

    def test_subtype_of_other_category_ignored(self):
        html = self._get("&type=training&sub=tournament")      # tournament 不屬於 training → 當作沒選子類
        self.assertIn("Course D", html)
        self.assertNotIn("Tour B", html)

    def test_chips(self):
        html = self._get("")
        self.assertIn("type=contest", html)
        self.assertNotIn("ev-filters--sub", html)               # 沒選大類就沒有第二排
        html = self._get("&type=contest")
        self.assertIn("ev-filters--sub", html)
        self.assertIn("sub=tournament", html)
        self.assertIn("sub=design_contest", html)
        self.assertNotIn("sub=course", html)
        # 換大類會清掉子類
        self.assertNotIn("sub=", re.search(r'href="([^"]*type=training[^"]*)"', self._get("&type=contest&sub=tournament")).group(1))
        # training 只有一種子類 → 不需要第二排
        self.assertNotIn("ev-filters--sub", self._get("&type=training"))

    def test_noindex_with_filters(self):
        self.assertIn('name="robots" content="noindex', self._get("&type=contest&sub=tournament"))

    def test_upcoming_subtype_filter(self):
        soon = dt.date.today() + dt.timedelta(days=10)
        _pub("Up Tour", soon, event_type="contest", event_subtype="tournament")
        _pub("Up Design", soon, event_type="contest", event_subtype="design_contest")
        html = self.client.get(reverse("events:upcoming") + "?type=contest&sub=tournament").content.decode()
        self.assertIn("Up Tour", html)
        self.assertNotIn("Up Design", html)

    def test_detail_shows_both_labels(self):
        _pub("Tour Detail", dt.date(2027, 4, 9), event_type="contest", event_subtype="tournament", slug="tour-detail")
        html = self.client.get(reverse("events:detail", kwargs={"slug": "tour-detail"})).content.decode()
        self.assertIn("events.type.contest", html)
        self.assertIn("events.subtype.tournament", html)

    def test_item_tag_uses_most_specific(self):
        html = self._get("")
        self.assertIn("events.subtype.design_contest", html)    # 有子類 → 標籤用子類
        self.assertIn("events.type.convention", html)           # 沒子類 → 用大類


class TypeMigrationTests(TestCase):
    """0005 把舊的單層類型對應到大類＋子類（在 CI 的空資料庫上不會自動跑，所以直接呼叫函式）。"""

    def setUp(self):
        self.mig = importlib.import_module("events.migrations.0005_event_category_subtype")
        from django.apps import apps
        self.apps = apps

    def test_forwards_and_backwards(self):
        legacy = {"tournament": ("contest", "tournament"), "design_contest": ("contest", "design_contest"),
                  "release": ("product", "release"), "crowdfunding": ("product", "crowdfunding"),
                  "online_showcase": ("other", ""), "convention": ("convention", ""), "award": ("award", "")}
        events = {}
        for i, old in enumerate(legacy):
            e = Event.objects.create(event_type=old, title=f"E {old}", start_date=dt.date(2027, 1, i + 1))
            p = _pub(f"P {old}", dt.date(2027, 1, i + 1), event_type=old)
            events[old] = (e, p)
        before = {old: EventPublication.objects.get(pk=p.pk).updated_at for old, (e, p) in events.items()}

        self.mig.forwards(self.apps, None)
        for old, (cat, sub) in legacy.items():
            e, p = events[old]
            e.refresh_from_db(); p.refresh_from_db()
            self.assertEqual((e.event_type, e.event_subtype), (cat, sub), old)
            self.assertEqual((p.event_type, p.event_subtype), (cat, sub), old)
            if old in ("convention", "award"):
                self.assertEqual(p.updated_at, before[old])         # 沒變的不動，不會觸發同步
            else:
                self.assertEqual((p.content["event_type"], p.content["event_subtype"]), (cat, sub), old)
                self.assertGreater(p.updated_at, before[old])       # 變了的要動 updated_at，delta sync 才會送

        self.mig.backwards(self.apps, None)
        for old in ("tournament", "design_contest", "release", "crowdfunding", "convention", "award"):
            e, _ = events[old]; e.refresh_from_db()
            self.assertEqual((e.event_type, e.event_subtype), (old, ""), old)


class LearningToTrainingMigrationTests(TestCase):
    def setUp(self):
        self.mig = importlib.import_module("events.migrations.0006_learning_to_training")
        from django.apps import apps
        self.apps = apps

    def test_forwards_and_backwards(self):
        cases = {  # 舊 (大類, 子類) → 新 (大類, 子類)
            ("learning", ""): ("training", ""),
            ("learning", "course"): ("training", "course"),
            ("learning", "workshop"): ("training", "workshop"),
            ("learning", "camp"): ("training", ""),          # camp 已移除，只保留大類
        }
        rows = {}
        for i, (cat, sub) in enumerate(cases):
            e = Event.objects.create(event_type=cat, event_subtype=sub, title=f"E {i}", start_date=dt.date(2027, 2, i + 1))
            p = _pub(f"P {i}", dt.date(2027, 2, i + 1), event_type=cat, event_subtype=sub)
            rows[(cat, sub)] = (e, p)
        untouched = _pub("Con", dt.date(2027, 2, 20), event_type="convention")
        untouched_at = untouched.updated_at

        self.mig.forwards(self.apps, None)
        for old, new in cases.items():
            e, p = rows[old]; e.refresh_from_db(); p.refresh_from_db()
            self.assertEqual((e.event_type, e.event_subtype), new, old)
            self.assertEqual((p.event_type, p.event_subtype), new, old)
            self.assertEqual((p.content["event_type"], p.content["event_subtype"]), new, old)
        untouched.refresh_from_db()
        self.assertEqual(untouched.updated_at, untouched_at)           # 別的大類完全不動

        # 反向：certificate 在舊分類沒有對應，只留大類
        cert = Event.objects.create(event_type="training", event_subtype="certificate", title="Cert", end_date=dt.date(2027, 3, 1))
        self.mig.backwards(self.apps, None)
        cert.refresh_from_db()
        self.assertEqual((cert.event_type, cert.event_subtype), ("learning", ""))
        e, _ = rows[("learning", "course")]; e.refresh_from_db()
        self.assertEqual((e.event_type, e.event_subtype), ("learning", "course"))

    def test_new_hierarchy(self):
        from events.models import SUBTYPES, EventType, EventSubtype
        self.assertNotIn("learning", [t.value for t in EventType])
        self.assertEqual([s.value for s in SUBTYPES[EventType.TRAINING]], ["course", "workshop", "certificate"])
        self.assertNotIn("camp", [s.value for s in EventSubtype])
        Event(event_type="training", event_subtype="certificate", title="x").clean()
        with self.assertRaises(ValidationError):
            Event(event_type="training", event_subtype="camp", title="x").clean()


class ContestMilestoneOnlyTests(TestCase):
    """比賽類：月曆只標子日期，不畫整段期間；沒有子日期時退回顯示整段。"""

    def _contest(self, title="Design Cup", **kw):
        kw.setdefault("event_subtype", "design_contest")
        return _pub(title, dt.date(2027, 3, 1), dt.date(2027, 6, 30), event_type="contest", **kw)

    def _days(self, data):
        return {d.date: [i.title for i in d.items] for w in data.weeks for d in w if d.in_month and d.items}

    def test_span_hidden_when_milestones_exist(self):
        c = self._contest()
        _ms(c, dt.date(2027, 4, 1), mtype="registration_close")
        _ms(c, dt.date(2027, 5, 15), mtype="submission_deadline")
        _ms(c, dt.date(2027, 6, 20), mtype="results_announced", live=False)    # 已下架的不算
        for month, expected in ((3, {}), (4, {dt.date(2027, 4, 1): ["Design Cup"]}),
                                (5, {dt.date(2027, 5, 15): ["Design Cup"]}), (6, {})):
            data = sel.month_items(2027, month, "en")
            self.assertEqual(self._days(data), expected, month)
        kinds = {i.kind for w in sel.month_items(2027, 4, "en").weeks for d in w for i in d.items}
        self.assertEqual(kinds, {"milestone"})                                  # 只有子日期，沒有 event
        self.assertEqual(len(sel.month_items(2027, 4, "en").agenda), 1)

    def test_fallback_to_span_without_milestones(self):
        self._contest()
        days = self._days(sel.month_items(2027, 5, "en"))
        self.assertEqual(len(days), 31)                                         # 沒子日期 → 整段都畫（不然會消失）
        c2 = self._contest("Withdrawn MS")
        _ms(c2, dt.date(2027, 5, 10), live=False)                               # 子日期全部下架 → 也算沒有
        self.assertEqual(len(self._days(sel.month_items(2027, 5, "en"))), 31)

    def test_other_categories_unaffected(self):
        con = _pub("Spiel", dt.date(2027, 4, 1), dt.date(2027, 4, 3), event_type="convention")
        _ms(con, dt.date(2027, 3, 1))                                           # 展會有子日期也照樣畫整段
        self.assertEqual(sorted(self._days(sel.month_items(2027, 4, "en"))), [dt.date(2027, 4, d) for d in (1, 2, 3)])

    def test_type_filter_still_finds_contest_via_milestones(self):
        c = self._contest()
        _ms(c, dt.date(2027, 4, 1))
        _pub("Con", dt.date(2027, 4, 1), event_type="convention")
        titles = [i.title for w in sel.month_items(2027, 4, "en", event_type="contest").weeks for d in w for i in d.items]
        self.assertEqual(titles, ["Design Cup"])

    def test_upcoming_no_span_no_ongoing(self):
        today = dt.date(2027, 4, 10)
        c = self._contest()                                   # 3/1–6/30，今天正在進行中
        _ms(c, dt.date(2027, 4, 20), mtype="registration_close")
        _ms(c, dt.date(2027, 4, 5))                           # 已過
        data = sel.upcoming_items("en", today=today)
        self.assertEqual(data.ongoing, [])                    # 不出現在「進行中」
        (y, m, items), = data.months
        self.assertEqual((y, m, [(i.kind, i.start) for i in items]), (2027, 4, [("milestone", dt.date(2027, 4, 20))]))
        # 沒有子日期的比賽維持原樣
        self._contest("No MS")
        self.assertEqual([i.title for i in sel.upcoming_items("en", today=today).ongoing], ["No MS"])

    def test_review_warning_and_detail_page(self):
        e = Event.objects.create(event_type="contest", event_subtype="tournament", title="Cup W", end_date=dt.date(2027, 5, 1))
        self.assertTrue(any("退回顯示整段期間" in w for w in er.publish_warnings(e)))
        EventMilestone.objects.create(event=e, milestone_type="registration_close", date=dt.date(2027, 4, 1))
        # 有子日期了，但結束日 5/1 沒有對應的子日期 → 月曆上那一天不會出現，要提醒
        self.assertTrue(any("2027-05-01" in w and "沒有對應的子日期" in w for w in er.publish_warnings(e)))
        EventMilestone.objects.create(event=e, milestone_type="results_announced", date=dt.date(2027, 5, 1))
        self.assertEqual(er.publish_warnings(e), [])
        con = Event.objects.create(event_type="convention", title="Con W", end_date=dt.date(2027, 5, 1))
        self.assertEqual(er.publish_warnings(con), [])        # 展會畫整段期間，不提醒
        # 活動本身的日期照常保留，詳情頁照樣顯示
        _pub("Detail Cup", dt.date(2027, 3, 1), dt.date(2027, 6, 30), event_type="contest", slug="detail-cup")
        html = self.client.get(reverse("events:detail", kwargs={"slug": "detail-cup"})).content.decode()
        self.assertIn("Mar 1 – Jun 30, 2027", html)


class CrowdfundingMilestoneOnlyTests(TestCase):
    """產品類（含募資）也只標子日期，規則和比賽一樣。"""

    def _days(self, data):
        return {d.date: [i.title for i in d.items] for w in data.weeks for d in w if d.in_month and d.items}

    def test_rule_by_type(self):
        from events.models import is_milestone_only
        self.assertFalse(is_milestone_only("convention"))          # 只有展會畫整段期間
        for t in ("contest", "training", "product", "award", "other"):
            self.assertTrue(is_milestone_only(t), t)

    def test_crowdfunding_shows_only_launch_and_end(self):
        c = _pub("Big Campaign", dt.date(2027, 4, 5), dt.date(2027, 5, 20), event_type="product", event_subtype="crowdfunding")
        _ms(c, dt.date(2027, 4, 5), mtype="campaign_launch")
        _ms(c, dt.date(2027, 5, 20), mtype="campaign_end")
        self.assertEqual(self._days(sel.month_items(2027, 4, "en")), {dt.date(2027, 4, 5): ["Big Campaign"]})
        self.assertEqual(self._days(sel.month_items(2027, 5, "en")), {dt.date(2027, 5, 20): ["Big Campaign"]})
        data = sel.upcoming_items("en", today=dt.date(2027, 4, 10))
        self.assertEqual(data.ongoing, [])
        self.assertEqual([[i.kind for i in items] for _, _, items in data.months], [["milestone"]])   # 只剩 5/20 的結束日

    def test_release_and_warehouse_sale_also_only_milestones(self):
        for title, sub in (("Pre-order Window", "release"), ("Clearance", "warehouse_sale"), ("Plain Product", "")):
            p = _pub(title, dt.date(2027, 4, 10), dt.date(2027, 4, 12), event_type="product", event_subtype=sub)
            _ms(p, dt.date(2027, 4, 1), mtype="preorder_open")
        days = self._days(sel.month_items(2027, 4, "en"))
        self.assertEqual(sorted(days), [dt.date(2027, 4, 1)])         # 只有 4/1 的子日期，4/10–12 不畫

    def test_without_milestones_falls_back_and_warns(self):
        _pub("No Dates", dt.date(2027, 4, 5), dt.date(2027, 4, 8), event_type="product", event_subtype="crowdfunding")
        self.assertEqual(len(self._days(sel.month_items(2027, 4, "en"))), 4)        # 退回整段，不會消失
        for sub in ("crowdfunding", "release"):
            ev = Event.objects.create(event_type="product", event_subtype=sub, title=f"E {sub}", end_date=dt.date(2027, 5, 1))
            self.assertTrue(any("退回顯示整段期間" in w for w in er.publish_warnings(ev)), sub)


class SameDayDuplicateTests(TestCase):
    """單日活動當天，同一筆活動的子日期不重複出現（例如頒獎日又有一個「結果公布」）。"""

    def _day_titles(self, data, date):
        return [(i.kind, i.title) for w in data.weeks for d in w if d.date == date for i in d.items]

    def test_single_day_event_hides_same_day_milestone(self):
        for label, kw in (("start only", dict(start=dt.date(2027, 2, 25))),
                          ("end only", dict(end=dt.date(2027, 2, 25))),
                          ("start=end", dict(start=dt.date(2027, 2, 25), end=dt.date(2027, 2, 25)))):
            EventPublication.objects.all().delete()
            p = _pub("As d'Or", event_type="convention", **kw)
            _ms(p, dt.date(2027, 2, 25), mtype="results_announced")
            _ms(p, dt.date(2027, 2, 10), mtype="finalists_announced")       # 不同天的子日期照常顯示
            data = sel.month_items(2027, 2, "en")
            self.assertEqual(self._day_titles(data, dt.date(2027, 2, 25)), [("event", "As d'Or")], label)
            self.assertEqual(self._day_titles(data, dt.date(2027, 2, 10)), [("milestone", "As d'Or")], label)
            self.assertEqual([i.kind for _, items in data.agenda for i in items], ["milestone", "event"], label)

    def test_multi_day_event_keeps_milestone(self):
        p = _pub("Spiel", dt.date(2027, 2, 24), dt.date(2027, 2, 26), event_type="convention")
        _ms(p, dt.date(2027, 2, 25), mtype="early_bird_deadline")
        self.assertEqual(sorted(k for k, _ in self._day_titles(sel.month_items(2027, 2, "en"), dt.date(2027, 2, 25))),
                         ["event", "milestone"])

    def test_other_events_milestones_not_affected(self):
        a = _pub("Award A", dt.date(2027, 2, 25), event_type="convention")
        b = _pub("Award B", dt.date(2027, 2, 25), event_type="convention")
        _ms(b, dt.date(2027, 2, 25), mtype="results_announced")             # B 自己的子日期被併掉，A 的活動還在
        self.assertEqual(sorted(self._day_titles(sel.month_items(2027, 2, "en"), dt.date(2027, 2, 25))),
                         [("event", "Award A"), ("event", "Award B")])

    def test_upcoming_dedupes_too(self):
        today = dt.date(2027, 2, 1)
        p = _pub("As d'Or", dt.date(2027, 2, 25), event_type="convention")
        _ms(p, dt.date(2027, 2, 25), mtype="results_announced")
        _ms(p, dt.date(2027, 2, 20), mtype="finalists_announced")
        (_, _, items), = sel.upcoming_items("en", today=today).months
        self.assertEqual([i.kind for i in items], ["milestone", "event"])   # 2/20 子日期、2/25 活動；沒有第二條 2/25


class DetailBackLinkTests(TestCase):
    def setUp(self):
        _pub("Spiel", dt.date(2027, 10, 7), slug="spiel-back", event_type="convention")

    def _back(self, referer=None, path="/events/spiel-back/"):
        extra = {"HTTP_REFERER": referer} if referer is not None else {}
        html = self.client.get(path, **extra).content.decode()
        return re.search(r'<a class="ev-back" href="([^"]*)">‹ ([^<]*)</a>', html).groups()

    def test_returns_to_same_month_and_filters(self):
        href, label = self._back("http://testserver/events/?month=2027-04&view=list&type=contest&sub=tournament")
        self.assertEqual(href, "/events/?month=2027-04&amp;view=list&amp;type=contest&amp;sub=tournament")
        self.assertEqual(label, "events.detail.back")                      # 測試 DB 沒有文案，回 key

    def test_returns_to_upcoming(self):
        href, label = self._back("http://testserver/events/upcoming/?months=12&type=award")
        self.assertEqual(href, "/events/upcoming/?months=12&amp;type=award")
        self.assertEqual(label, "events.detail.back_upcoming")

    def test_no_params_in_referer(self):
        self.assertEqual(self._back("http://testserver/events/")[0], "/events/")

    def test_fallback_to_event_month(self):
        fallback = "/events/?month=2027-10"
        self.assertEqual(self._back()[0], fallback)                         # 沒有 Referer（直接開連結）
        self.assertEqual(self._back("")[0], fallback)
        self.assertEqual(self._back("http://evil.example/events/?month=2027-04")[0], fallback)   # 別的網站
        self.assertEqual(self._back("http://testserver/games/?q=catan")[0], fallback)           # 本站但不是活動頁
        self.assertEqual(self._back("http://testserver/events/spiel-back/")[0], fallback)       # 另一個詳情頁
        self.assertEqual(self._back("not a url")[0], fallback)
        self.assertEqual(self._back("javascript:alert(1)")[0], fallback)

    def test_only_known_params_kept(self):
        href, _ = self._back("http://testserver/events/?month=2027-04&evil=1&q=%3Cscript%3E&type=" + "x" * 50)
        self.assertEqual(href, "/events/?month=2027-04")                    # 未知參數與過長的值都丟掉

    def test_language_must_match(self):
        # 英文頁來的 Referer 不能用在日文詳情頁（會把使用者帶回英文版）
        _ = self._back("http://testserver/events/?month=2027-04", path="/ja/events/spiel-back/")
        href, _label = self._back("http://testserver/events/?month=2027-04", path="/ja/events/spiel-back/")
        self.assertEqual(href, "/ja/events/?month=2027-10")
        href, _label = self._back("http://testserver/ja/events/?month=2027-04&type=award", path="/ja/events/spiel-back/")
        self.assertEqual(href, "/ja/events/?month=2027-04&amp;type=award")


class LanguageSwitchKeepsStateTests(TestCase):
    """切換語言後維持月份、篩選、以及詳情頁要回去的地方。"""

    def setUp(self):
        _pub("Spiel", dt.date(2027, 10, 7), slug="spiel-lang", event_type="convention")

    def _switch_links(self, url, **extra):
        """語言選單裡每個語言的連結 {code: href}（桌機那組）。"""
        html = self.client.get(url, **extra).content.decode()
        menu = html[html.index('class="lang-menu"'):]
        menu = menu[:menu.index("</ul>")]
        return dict((c, h) for h, c in re.findall(r'<a href="([^"]*)" hreflang="(\w+)"', menu)), html

    def test_calendar_keeps_month_and_filters(self):
        links, html = self._switch_links("/events/?month=2027-04&view=list&type=contest&sub=tournament")
        self.assertEqual(links["ja"], "/ja/events/?month=2027-04&amp;view=list&amp;type=contest&amp;sub=tournament")
        self.assertEqual(links["en"], "/events/?month=2027-04&amp;view=list&amp;type=contest&amp;sub=tournament")
        self.assertEqual(links["zh"], "/zh/events/?month=2027-04&amp;view=list&amp;type=contest&amp;sub=tournament")
        # hreflang（給搜尋引擎）永遠是乾淨的正規網址，不帶任何參數
        alternates = re.findall(r'<link rel="alternate" hreflang="(\w+)" href="([^"]*)"', html)
        self.assertEqual(len(alternates), 6)
        self.assertTrue(all("?" not in href for _, href in alternates), alternates)

    def test_calendar_without_params_stays_clean(self):
        links, _ = self._switch_links("/events/")
        self.assertEqual(links["ja"], "/ja/events/")
        links, _ = self._switch_links("/events/?month=zzz&evil=1")           # 不合法的月份、未知參數不會被帶過去
        self.assertEqual(links["ja"], "/ja/events/?month=" + dt.date.today().strftime("%Y-%m"))
        self.assertNotIn("evil", links["ja"])

    def test_upcoming_keeps_range_and_filters(self):
        links, _ = self._switch_links("/events/upcoming/?months=12&type=award")
        self.assertEqual(links["de"], "/de/events/upcoming/?months=12&amp;type=award")
        links, _ = self._switch_links("/events/upcoming/")
        self.assertEqual(links["de"], "/de/events/upcoming/")

    def test_detail_keeps_where_to_go_back(self):
        # 從月曆點進詳情頁 → 語言選單帶著 from + 月份與篩選
        links, _ = self._switch_links(
            "/events/spiel-lang/", HTTP_REFERER="http://testserver/events/?month=2027-04&type=contest")
        self.assertEqual(links["ja"], "/ja/events/spiel-lang/?from=calendar&amp;month=2027-04&amp;type=contest")

        # 切到日文後，「回到月曆」仍是原本的月份與篩選（這時的 Referer 是英文詳情頁，已經沒有資訊）
        links, html = self._switch_links(
            "/ja/events/spiel-lang/?from=calendar&month=2027-04&type=contest",
            HTTP_REFERER="http://testserver/events/spiel-lang/?from=calendar&month=2027-04&type=contest")
        self.assertIn('<a class="ev-back" href="/ja/events/?month=2027-04&amp;type=contest">', html)
        # 再切一次（來回）也不會掉
        self.assertEqual(links["de"], "/de/events/spiel-lang/?from=calendar&amp;month=2027-04&amp;type=contest")
        # canonical 只看路徑，帶參數的詳情頁不會被當成另一頁
        self.assertRegex(html, r'<link rel="canonical" href="[^"?]*/ja/events/spiel-lang/">')

    def test_detail_from_upcoming(self):
        links, _ = self._switch_links("/events/spiel-lang/", HTTP_REFERER="http://testserver/events/upcoming/?months=24")
        self.assertEqual(links["fr"], "/fr/events/spiel-lang/?from=upcoming&amp;months=24")
        _, html = self._switch_links("/fr/events/spiel-lang/?from=upcoming&months=24")
        self.assertIn('<a class="ev-back" href="/fr/events/upcoming/?months=24">‹ events.detail.back_upcoming</a>', html)

    def test_detail_without_explicit_origin_has_clean_switcher(self):
        links, html = self._switch_links("/events/spiel-lang/")               # 直接開連結
        self.assertEqual(links["ja"], "/ja/events/spiel-lang/")
        self.assertIn('<a class="ev-back" href="/events/?month=2027-10">', html)   # 退回活動所在月份

    def test_bad_from_is_ignored(self):
        for q in ("?from=evil", "?from=http://evil.example/", "?from=", "?from=calendar&evil=1&month=" + "9" * 40):
            links, html = self._switch_links("/events/spiel-lang/" + q)
            self.assertNotIn("evil", html.split('class="ev-back"')[1].split(">")[0], q)
        links, html = self._switch_links("/events/spiel-lang/?from=evil")
        self.assertIn('<a class="ev-back" href="/events/?month=2027-10">', html)
        self.assertEqual(links["ja"], "/ja/events/spiel-lang/")

    def test_other_pages_unaffected(self):
        links, _ = self._switch_links("/about/")
        self.assertEqual(links["ja"], "/ja/about/")


class NavAndSitemapTests(TestCase):
    def setUp(self):
        self.live = _pub("Spiel", dt.date(2027, 10, 7), slug="spiel-sm")
        self.off = _pub("Hidden", dt.date(2027, 10, 8), slug="hidden-sm")
        EventPublication.objects.filter(pk=self.off.pk).update(is_live=False)

    def test_nav_link_on_pages_and_active_on_events(self):
        r = self.client.get("/events/")
        self.assertContains(r, 'href="/events/"', count=None)
        self.assertContains(r, 'class="active"')
        r = self.client.get("/about/")
        self.assertContains(r, 'href="/events/"')

    def test_sitemap_index_lists_events_section(self):
        r = self.client.get("/sitemap.xml")
        self.assertContains(r, "sitemap-events.xml")

    def test_events_sitemap_has_live_detail_only_with_alternates(self):
        r = self.client.get("/sitemap-events.xml")
        body = r.content.decode()
        self.assertIn("/events/spiel-sm/", body)
        self.assertIn("/ja/events/spiel-sm/", body)
        self.assertIn('hreflang="de"', body)
        self.assertNotIn("hidden-sm", body)

    def test_static_sitemap_includes_calendar_and_upcoming(self):
        body = self.client.get("/sitemap-static.xml").content.decode()
        self.assertIn("/events/</loc>", body)
        self.assertIn("/events/upcoming/</loc>", body)
        self.assertIn("https://", body)


class DashboardPageVisitTests(TestCase):
    def test_events_is_tracked_and_counted_without_cookie(self):
        from stats.models import PageVisit
        from stats.reports import TRACKED_PAGES, all_page_visit_insights

        self.assertIn("events", TRACKED_PAGES)
        before = PageVisit.objects.filter(page="events").count()
        # 沒有 UA 的請求會被當成爬蟲排除，所以測試要帶一般瀏覽器的 UA
        ua = {"HTTP_USER_AGENT": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0 Safari/537.36"}
        r = self.client.get("/events/", **ua)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.cookies)
        self.client.get("/events/upcoming/", **ua)
        self.client.get("/events/", HTTP_USER_AGENT="Googlebot/2.1")
        total = sum(PageVisit.objects.filter(page="events").values_list("count", flat=True))
        self.assertEqual(total, 2)
        self.assertEqual(all_page_visit_insights()["events"]["label"], "活動月曆")
        self.assertEqual(all_page_visit_insights()["events"]["summary"]["total"], 2)
        self.assertEqual(before, 0)


class AdminListCountryFilterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Tribe.objects.get_or_create(pk=1, defaults={"language": "en", "name": "English"})
        cls.admin = User.objects.create_superuser("boss_cc", password="pw")
        for i, cc in enumerate(["DE", "DE", "de", "FR", ""]):
            Event.objects.create(
                event_type="convention", title=f"Con {i}", country_code=cc,
                start_date=dt.date(2027, 3, 1 + i),
            )

    def setUp(self):
        self.client.force_login(self.admin)

    def _list(self, **params):
        params.setdefault("review", "all")
        return self.client.get(reverse("admin:events_event_changelist"), params)

    def test_hides_precision_and_importance_columns(self):
        body = self._list().content.decode()
        head = body.split("<thead>")[1].split("</thead>")[0]
        self.assertNotIn("Date precision", head)
        self.assertNotIn("Importance", head)
        self.assertIn("Country code", head)

    def test_country_filter_options_show_counts(self):
        body = self._list().content.decode()
        self.assertIn("DE 德國（3）", body)       # 大小寫合併計算
        self.assertIn("FR 法國（1）", body)
        self.assertIn("（未填）（1）", body)
        self.assertLess(body.index("DE 德國（3）"), body.index("FR 法國（1）"))  # 數量大的在前

    def test_country_filter_applies(self):
        body = self._list(cc="DE").content.decode()
        for t in ("Con 0", "Con 1", "Con 2"):
            self.assertIn(t, body)
        self.assertNotIn("Con 3", body)
        body = self._list(cc="__none__").content.decode()
        self.assertIn("Con 4", body)
        self.assertNotIn("Con 0", body)


class TicketSaleMilestoneTests(TestCase):
    def test_ticket_sale_open_in_choices_and_has_six_languages(self):
        from events.models import MilestoneType
        from events.ui_strings import STRINGS
        self.assertIn("ticket_sale_open", MilestoneType.values)
        self.assertEqual(
            set(STRINGS["events.milestone.ticket_sale_open"]), {"en", "zh", "ja", "de", "fr", "es"})

    def test_ticket_sale_open_shows_on_calendar(self):
        # 測試資料庫沒有載入譯文，{% t %} 會直接輸出 key，所以用 key 確認有被渲染
        ev = _pub("Spiel", dt.date(2027, 10, 7), slug="spiel-tix")
        _ms(ev, dt.date(2027, 6, 1), "ticket_sale_open")
        body = self.client.get("/events/?month=2027-06").content.decode()
        self.assertIn("events.milestone.ticket_sale_open", body)


class TypeIconTests(TestCase):
    ICONS = {
        "convention": "fa-regular fa-calendar-days",
        "contest": "fa-solid fa-trophy",
        "training": "fa-solid fa-book-open",
        "product": "fa-solid fa-box-open",
        "award": "fa-solid fa-award",
        "other": "fa-solid fa-ticket",
    }

    def test_each_category_has_its_icon_and_color_class(self):
        from django.template.loader import render_to_string
        for t, icon in self.ICONS.items():
            html = render_to_string("events/partials/type_icon.html", {"t": t})
            self.assertIn(icon, html)
            self.assertIn(f"ev-type--{t}", html)

    def test_all_event_types_covered_and_colored_in_theme(self):
        from events.models import EventType
        css = open("static/css/theme.css", encoding="utf-8").read()
        self.assertEqual(set(self.ICONS), set(EventType.values))
        for t in EventType.values:
            # 淺色與深色主題各定義一次
            self.assertEqual(css.count(f"--event-type-{t}:"), 2, t)

    def test_pages_render_icons_without_cookie(self):
        _pub("Spiel", dt.date(2027, 10, 7), slug="spiel-icon")
        for url in ("/events/?month=2027-10", "/events/?month=2027-10&view=list",
                    "/events/upcoming/?months=24", "/events/spiel-icon/"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertContains(r, "fa-calendar-days", msg_prefix=url)
            self.assertFalse(r.cookies)


class CountryNameOverrideTests(TestCase):
    def test_hk_and_mo_use_short_names_in_every_language(self):
        from events.selectors import country_name
        hk = {"en": "Hong Kong", "zh": "香港", "ja": "香港", "de": "Hongkong", "fr": "Hong Kong", "es": "Hong Kong"}
        mo = {"en": "Macao", "zh": "澳門", "ja": "マカオ", "de": "Macau", "fr": "Macao", "es": "Macao"}
        for lang, name in hk.items():
            self.assertEqual(country_name("HK", lang), name, lang)
        for lang, name in mo.items():
            self.assertEqual(country_name("mo", lang), name, lang)
        self.assertEqual(country_name("DE", "zh"), "德國")   # 其他國家不受影響


class AdminCoordinatesColumnTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Tribe.objects.get_or_create(pk=1, defaults={"language": "en", "name": "English"})
        cls.admin = User.objects.create_superuser("boss_geo", password="pw")

    def test_marks_events_with_both_coordinates_only(self):
        from events.admin import EventAdmin
        from django.contrib.admin.sites import site
        ma = site._registry[Event]
        both = Event(event_type="convention", title="A", latitude=51.4, longitude=7.0)
        only_lat = Event(event_type="convention", title="B", latitude=51.4)
        none = Event(event_type="convention", title="C")
        self.assertEqual(ma.has_coordinates(both), "📍")
        self.assertEqual(ma.has_coordinates(only_lat), "-")
        self.assertEqual(ma.has_coordinates(none), "-")

    def test_column_in_changelist(self):
        Event.objects.create(event_type="convention", title="Geo Con", latitude=51.4, longitude=7.0)
        Event.objects.create(event_type="convention", title="Plain Con")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("admin:events_event_changelist"), {"review": "all"})
        self.assertContains(r, "經緯")
        self.assertContains(r, "📍", count=1)


class EventMapTests(TestCase):
    TODAY = dt.date(2027, 3, 10)

    def _range(self, start=None, days=30, **kw):
        start = start or self.TODAY
        return sel.range_items(start, start + dt.timedelta(days=days - 1), "en", **kw)

    def test_locate_priority(self):
        self.assertEqual(sel.locate({"latitude": "51.43", "longitude": "6.99", "country_code": "DE"}),
                         (51.43, 6.99, False))
        lat, lng, approx = sel.locate({"latitude": None, "longitude": None, "country_code": "de"})
        self.assertTrue(approx)
        self.assertEqual((lat, lng), (51.17, 10.45))
        lat, lng, approx = sel.locate({"country_code": "", "region": "TWN"})
        self.assertTrue(approx)
        self.assertEqual((lat, lng), (23.7, 120.96))

    def test_locate_none(self):
        self.assertIsNone(sel.locate({"region": "GLOBAL"}))
        self.assertIsNone(sel.locate({"country_code": "", "latitude": None}))
        self.assertIsNone(sel.locate({"latitude": "999", "longitude": "0"}))

    def test_range_items(self):
        _pub("Inside", dt.date(2027, 3, 20))
        _pub("Ongoing", dt.date(2027, 3, 8), dt.date(2027, 3, 12))
        _pub("Too late", dt.date(2027, 4, 15))
        _pub("Past", dt.date(2027, 3, 1), dt.date(2027, 3, 5))
        _pub("Month only", dt.date(2027, 3, 1), precision="month")
        _pub("Other month", dt.date(2027, 6, 1), precision="month")
        titles = [i.title for i in self._range()]
        self.assertEqual(titles, ["Ongoing", "Inside", "Month only"])
        # 範圍剛好到 4/8 之前，4/15 的活動才不會進來；日數放大才會
        self.assertIn("Too late", [i.title for i in self._range(days=40)])

    def test_range_items_type_filter_and_milestones(self):
        p = _pub("Fair", dt.date(2027, 3, 20), event_type="convention")
        _pub("Cup", dt.date(2027, 3, 21), event_type="contest")
        _ms(p, dt.date(2027, 3, 15))
        items = self._range(event_type="convention")
        self.assertEqual([(i.title, i.kind) for i in items], [("Fair", "milestone"), ("Fair", "event")])

    def test_map_points_merge_and_unlocated(self):
        _pub("A", dt.date(2027, 3, 12), country="DE", latitude="51.4", longitude="7.0")
        _pub("B", dt.date(2027, 3, 13), country="DE", latitude="51.4", longitude="7.0")
        _pub("C", dt.date(2027, 3, 14), country="FR")
        _pub("D", dt.date(2027, 3, 15), country="", city="", is_online=True)
        points, unlocated = sel.map_points(self._range())
        self.assertEqual(len(points), 2)
        exact = [p for p in points if not p["approx"]][0]
        self.assertEqual([i.title for i in exact["items"]], ["A", "B"])
        self.assertEqual([p["approx"] for p in points], [False, True])
        self.assertEqual([i.title for i in unlocated], ["D"])

    def test_map_view_defaults_and_bad_params(self):
        _pub("Soon", dt.date.today() + dt.timedelta(days=3), slug="soon-map")
        resp = self.client.get(reverse("events:map"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="ev-map-data"')
        self.assertContains(resp, "Soon")
        self.assertEqual(resp.context["days"], 30)
        for bad in ("?days=999", "?days=x", "?start=garbage", "?start=1900-01-01"):
            r = self.client.get(reverse("events:map") + bad)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.context["days"], 30)
            self.assertEqual(r.context["start"], dt.date.today())

    def test_map_view_days_and_start(self):
        r = self.client.get(reverse("events:map") + "?start=2027-03-10&days=7")
        self.assertEqual(r.context["days"], 7)
        self.assertEqual(r.context["end"], dt.date(2027, 3, 16))
        self.assertIn("start=2027-03-17", r.context["next_url"])

    def test_map_route_not_slug(self):
        self.assertEqual(self.client.get("/events/map/").resolver_match.view_name, "events:map")

    def test_detail_back_to_map(self):
        _pub("Backer", dt.date(2027, 3, 20), slug="backer-map")
        resp = self.client.get("/events/backer-map/",
                               HTTP_REFERER="http://testserver/events/map/?days=14&start=2027-03-10")
        self.assertContains(resp, 'href="/events/map/?days=14&amp;start=2027-03-10"')
        self.assertContains(resp, "events.detail.back_map")

    def test_map_keeps_state_on_language_switch(self):
        resp = self.client.get("/events/map/?days=14&type=convention")
        self.assertContains(resp, "/de/events/map/?days=14&amp;type=convention")


class AwardMilestoneOnlyTests(TestCase):
    """獎項和其他展會以外的大類一樣：有子日期就只標子日期（單日或多日都是）。"""

    def _days(self, d):
        data = sel.month_items(2027, 2, "en", today=dt.date(2027, 2, 1))
        for week in data.weeks:
            for day in week:
                if day.date == d:
                    return [(i.kind, i.title) for i in day.items]
        return []

    def test_multi_day_award_only_shows_milestones(self):
        a = _pub("Toy Award", dt.date(2027, 1, 20), end=dt.date(2027, 2, 20), slug="toy-aw", event_type="award")
        _ms(a, dt.date(2027, 2, 10), "finalists_announced")
        self.assertEqual(self._days(dt.date(2027, 2, 15)), [])
        self.assertEqual(self._days(dt.date(2027, 2, 10)), [("milestone", "Toy Award")])

    def test_single_day_award_also_only_shows_milestones(self):
        a = _pub("Gala", dt.date(2027, 2, 25), slug="gala-aw", event_type="award")
        _ms(a, dt.date(2027, 2, 25), "results_announced")          # 頒獎日也要寫成子日期
        _ms(a, dt.date(2027, 2, 5), "finalists_announced")
        self.assertEqual(self._days(dt.date(2027, 2, 25)), [("milestone", "Gala")])
        self.assertEqual(self._days(dt.date(2027, 2, 5)), [("milestone", "Gala")])

    def test_award_without_milestones_falls_back_to_span(self):
        _pub("Bare Award", dt.date(2027, 1, 20), end=dt.date(2027, 2, 20), slug="bare-aw", event_type="award")
        self.assertEqual(self._days(dt.date(2027, 2, 15)), [("event", "Bare Award")])


class ConventionSpanAndOpenDayTests(TestCase):
    """展會畫整段期間；中間休館的展會結束日留空，每個開放日寫成子日期。"""

    def _day(self, d, month=10):
        data = sel.month_items(2027, month, "en", today=dt.date(2027, 10, 1))
        return [(i.kind, i.title) for w in data.weeks for day in w if day.date == d for i in day.items]

    def test_convention_with_milestones_still_draws_whole_span(self):
        p = _pub("Spiel", dt.date(2027, 10, 7), dt.date(2027, 10, 10), slug="spiel-span")
        _ms(p, dt.date(2027, 10, 1), "early_bird_deadline")
        for d in (7, 8, 9, 10):
            self.assertIn(("event", "Spiel"), self._day(dt.date(2027, 10, d)))

    def test_gap_convention_uses_open_day_milestones(self):
        p = _pub("Gap Con", dt.date(2027, 10, 7), slug="gap-con")          # 結束日留空
        for d in (8, 10):
            _ms(p, dt.date(2027, 10, d), "open_day")
        _ms(p, dt.date(2027, 10, 7), "open_day")                           # 開始日的子日期被去重，只剩活動
        self.assertEqual(self._day(dt.date(2027, 10, 7)), [("event", "Gap Con")])
        self.assertEqual(self._day(dt.date(2027, 10, 8)), [("milestone", "Gap Con")])
        self.assertEqual(self._day(dt.date(2027, 10, 9)), [])              # 休館日
        self.assertEqual(self._day(dt.date(2027, 10, 10)), [("milestone", "Gap Con")])

    def test_jsonld_end_date_from_last_open_day(self):
        from events.structured_data import event_jsonld
        p = _pub("Gap Con", dt.date(2027, 10, 7), slug="gap-con2",
                 milestones=[{"milestone_type": "open_day", "date": "2027-10-08"},
                             {"milestone_type": "open_day", "date": "2027-10-10"},
                             {"milestone_type": "early_bird_deadline", "date": "2027-12-01"}])
        node = event_jsonld(p, "https://x/e/", "Gap Con", "")
        self.assertEqual(node["startDate"], "2027-10-07")
        self.assertEqual(node["endDate"], "2027-10-10")

    def test_coverage_warning_skipped_for_convention_and_coarse_precision(self):
        con = Event.objects.create(event_type="convention", title="C", start_date=dt.date(2027, 5, 1))
        self.assertEqual(er.publish_warnings(con), [])
        q = Event.objects.create(event_type="product", title="Q", start_date=dt.date(2027, 4, 1), date_precision="quarter")
        EventMilestone.objects.create(event=q, milestone_type="release", date=dt.date(2027, 5, 20))
        self.assertEqual(er.publish_warnings(q), [])        # 日期精度不是「日」，開始日只是期間第一天

class SearchTests(TestCase):
    TODAY = dt.date(2026, 6, 15)

    def _search(self, q):
        return sel.search_items(q, "en", today=self.TODAY)

    def test_matches_title_city_entity_game_and_accent_insensitive(self):
        _pub("Spiel Essen", start=dt.date(2026, 10, 1), end=dt.date(2026, 10, 4), city="Essen")
        _pub("Other Con", start=dt.date(2026, 9, 1), end=dt.date(2026, 9, 2), city="Düsseldorf",
             display={"series_name": "", "series_slug": "", "games": {"g": "Catan"}, "editions": {},
                      "entities": {"e": "Hasbro"}})
        titles = lambda q: [i.title for i in self._search(q)[0]]
        self.assertEqual(titles("spiel"), ["Spiel Essen"])
        self.assertEqual(titles("dusseldorf"), ["Other Con"])
        self.assertEqual(titles("hasbro"), ["Other Con"])
        self.assertEqual(titles("catan"), ["Other Con"])
        self.assertEqual(titles("germany"), ["Other Con", "Spiel Essen"])   # 國家全名也能搜，依日期排序

    def test_all_tokens_required(self):
        _pub("Spiel Essen", start=dt.date(2026, 10, 1), end=dt.date(2026, 10, 4))
        self.assertEqual(len(self._search("spiel essen")[0]), 1)
        self.assertEqual(self._search("spiel paris"), ([], [], False))

    def test_past_events_sorted_after_upcoming_and_withdrawn_hidden(self):
        _pub("Con Old", start=dt.date(2025, 1, 1), end=dt.date(2025, 1, 2))
        _pub("Con New", start=dt.date(2026, 12, 1), end=dt.date(2026, 12, 2))
        _pub("Con Gone", start=dt.date(2026, 12, 1), live=False)
        up, past, _ = self._search("con")
        self.assertEqual([i.title for i in up], ["Con New"])
        self.assertEqual([i.title for i in past], ["Con Old"])

    def test_view(self):
        _pub("Spiel Essen", start=dt.date(2099, 10, 1), end=dt.date(2099, 10, 4), slug="spiel-essen-2099")
        r = self.client.get(reverse("events:search"), {"q": "spiel"})
        self.assertContains(r, "spiel-essen-2099")
        self.assertContains(r, 'name="robots" content="noindex')
        self.assertEqual(self.client.get(reverse("events:search"), {"q": "x"}).status_code, 200)
        self.assertEqual(self.client.get(reverse("events:search")).status_code, 200)

    def test_search_box_on_other_pages(self):
        for name in ("events:calendar", "events:upcoming", "events:map"):
            self.assertContains(self.client.get(reverse(name)), 'action="%s"' % reverse("events:search"))
