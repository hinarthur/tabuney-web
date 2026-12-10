"""
活動審核發布（events/review.py）。

重點：staff 改不到公開內容、公開版只在核准時更新、核准綁定內容雜湊、
milestone 刪除以 is_live=False 傳遞。
"""

import datetime as dt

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
            event_type="design_contest", title="Design Cup",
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
        e = Event.objects.create(event_type="design_contest", title="Mystery Contest")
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
        e = Event.objects.create(event_type="design_contest", title="Dateless")
        er.refresh_content_hash(e)
        problems = er.validate_for_publish(e)
        self.assertTrue(any("至少填一個日期" in p for p in problems))
        with self.assertRaises(er.ReviewError):
            er.approve(e, self.admin, e.content_hash)
        self.assertFalse(EventPublication.objects.exists())

    def test_end_date_only_can_publish(self):
        e = Event.objects.create(event_type="design_contest", title="Ends Only", end_date=dt.date(2027, 9, 30))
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
