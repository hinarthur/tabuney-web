from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Exists, OuterRef
from django.http import HttpResponseNotAllowed
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone

from . import review as er
from .selectors import country_name
from .models import (
    Event, EventBookmark, EventEntity, EventGame, EventMilestone,
    EventMilestonePublication, EventPublication, EventReview, EventSeries,
    EventTranslation,
)


@admin.register(EventSeries)
class EventSeriesAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "organizer")
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}
    autocomplete_fields = ("organizer",)


class EventMilestoneInline(admin.TabularInline):
    model = EventMilestone
    extra = 0
    fields = ("milestone_type", "label", "date", "time", "date_precision", "region", "sort_order")


class EventTranslationInline(admin.TabularInline):
    model = EventTranslation
    extra = 0


class EventGameInline(admin.TabularInline):
    model = EventGame
    extra = 0
    autocomplete_fields = ("game", "edition")


class EventEntityInline(admin.TabularInline):
    model = EventEntity
    extra = 0
    autocomplete_fields = ("entity",)


class EventReviewStatusFilter(admin.SimpleListFilter):
    """審核狀態篩選。判準見 events.review.filter_by_state（與 review_state() 一致）。"""
    title = "審核狀態"
    parameter_name = "review"

    ALL = "all"

    def lookups(self, request, model_admin):
        return list(er.STATE_LABELS.items())

    def choices(self, changelist):
        # 預設是「待審」（見 EventAdmin.changelist_view），所以「全部」要有自己的值：
        # Django 內建的「All」是移除參數，移除後會又被導回待審。
        yield {
            "selected": self.value() == self.ALL,
            "query_string": changelist.get_query_string({self.parameter_name: self.ALL}),
            "display": "全部",
        }
        for lookup, title in self.lookup_choices:
            yield {
                "selected": self.value() == str(lookup),
                "query_string": changelist.get_query_string({self.parameter_name: lookup}),
                "display": title,
            }

    def queryset(self, request, queryset):
        value = self.value()
        if not value or value == self.ALL:
            return queryset
        return er.filter_by_state(queryset, value)


class EventCountryFilter(admin.SimpleListFilter):
    """
    國家代碼篩選，選項後面附數量（「DE 德國（6）」），數量大的排前面。

    數量是全部草稿的總數，不隨其他篩選條件變動（Django 4.2 沒有內建 facets，
    要跟著變動就得為每個選項再跑一次帶篩選的 count）。
    """
    title = "國家"
    parameter_name = "cc"

    NONE = "__none__"

    def lookups(self, request, model_admin):
        rows = (
            model_admin.model._default_manager.order_by()
            .values("country_code").annotate(n=Count("id"))
        )
        counts = {}
        for row in rows:
            code = (row["country_code"] or "").strip().upper()
            counts[code] = counts.get(code, 0) + row["n"]
        options = []
        for code, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            if not code:
                options.append((self.NONE, f"（未填）（{n}）"))
                continue
            name = country_name(code, "zh")
            label = f"{code} {name}" if name and name != code else code
            options.append((code, f"{label}（{n}）"))
        return options

    def queryset(self, request, queryset):
        value = self.value()
        if not value:
            return queryset
        if value == self.NONE:
            return queryset.filter(country_code="")
        return queryset.filter(country_code__iexact=value)


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    change_form_template = "admin/events/event/change_form.html"
    list_display = ("title", "event_type", "event_subtype", "start_date", "end_date",
                    "country_code", "has_coordinates", "has_organizer", "has_image", "review_status")
    list_filter = (EventReviewStatusFilter, "event_type", EventCountryFilter, "event_subtype",
                   "schedule_status", "date_precision", "is_online")
    search_fields = ("title", "city", "venue", "slug")
    date_hierarchy = "start_date"
    autocomplete_fields = ("series",)
    readonly_fields = ("content_edited_by", "content_edited_at")
    inlines = [EventMilestoneInline, EventTranslationInline, EventGameInline, EventEntityInline]
    actions = ("approve_selected", "unpublish_selected")

    def changelist_view(self, request, extra_context=None):
        # 列表預設只顯示待審；其他狀態用側欄篩選，「全部」是 ?review=all。
        # 只在 GET 且完全沒帶 review 時導向，保留其他查詢參數（搜尋、日期分組…）。
        if (request.method == "GET" and "review" not in request.GET
                and "_popup" not in request.GET and "_to_field" not in request.GET):
            params = request.GET.copy()
            params["review"] = er.State.PENDING
            return redirect(f"{request.path}?{params.urlencode()}")
        return super().changelist_view(request, extra_context)

    def get_queryset(self, request):
        qs = er.annotate_review_state(super().get_queryset(request))
        # 列表的「主辦」欄用 Exists 子查詢，避免每列多一次查詢
        return qs.annotate(_has_organizer=Exists(
            EventEntity.objects.filter(event=OuterRef("pk"), role=EventEntity.Role.ORGANIZER)))

    @admin.display(description="主辦")
    def has_organizer(self, obj):
        return "✔" if obj._has_organizer else "-"

    @admin.display(description="圖片")
    def has_image(self, obj):
        return "✔" if obj.image else "-"

    @admin.display(description="經緯")
    def has_coordinates(self, obj):
        # 兩個都有才算；只填一個等於沒有，地圖用不到
        return "📍" if obj.latitude is not None and obj.longitude is not None else "-"

    @admin.display(description="審核狀態")
    def review_status(self, obj):
        # 用 get_queryset 的 annotate 值算，避免列表每列多兩次查詢
        if obj._pub_live and obj._pub_hash == obj.content_hash:
            return er.STATE_LABELS[er.State.LIVE]
        if obj._latest_hash == obj.content_hash:
            if obj._latest_action == EventReview.Action.SUBMITTED:
                return er.STATE_LABELS[er.State.PENDING]
            if obj._latest_action == EventReview.Action.REJECTED:
                return er.STATE_LABELS[er.State.REJECTED]
        if obj._pub_live:
            return er.STATE_LABELS[er.State.LIVE_WITH_CHANGES]
        return er.STATE_LABELS[er.State.DRAFT]

    def save_model(self, request, obj, form, change):
        obj.content_edited_by = request.user
        obj.content_edited_at = timezone.now()
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        # inline 也存完了才算得出完整快照的雜湊
        er.refresh_content_hash(form.instance)

    # ── 審核 ──

    # 看得到審核類 action 的條件：events.review_event（super admin）。
    def has_review_permission(self, request):
        return er.can_review(request.user)

    @admin.action(description="✅ 批次核准並發布（只處理待審的活動，需審核權限）", permissions=["review"])
    def approve_selected(self, request, queryset):
        """
        沒進審核頁看差異，所以限制比單筆核准更嚴：
          - 只處理目前狀態是「待審」的活動，其他一律略過
          - expected_hash 用「送審當下」的雜湊，不是現在的：送審後又被改過的會被擋下，
            核准的一定是 staff 送審的那一版
        """
        done, skipped = [], []
        for event in queryset:
            er.refresh_content_hash(event)
            latest = er.latest_review(event)
            if er.review_state(event, latest=latest) != er.State.PENDING:
                skipped.append(f"{event.title}（不是待審）")
                continue
            try:
                er.approve(event, request.user, latest.content_hash)
                done.append(event.title)
            except er.ReviewError as e:
                skipped.append(f"{event.title}（{e}）")
        if done:
            self.message_user(request, f"✅ 已核准並發布 {len(done)} 筆。", level=messages.SUCCESS)
        if skipped:
            self.message_user(
                request, f"略過 {len(skipped)} 筆：" + "；".join(skipped), level=messages.WARNING,
            )

    @admin.action(description="🚫 下架（公開頁不再顯示，需審核權限）", permissions=["review"])
    def unpublish_selected(self, request, queryset):
        done = skipped = 0
        for event in queryset:
            try:
                er.unpublish(event, request.user)
                done += 1
            except er.ReviewError:
                skipped += 1
        self.message_user(
            request, f"已下架 {done} 筆，略過 {skipped} 筆（本來就沒有公開）。",
            level=messages.SUCCESS if done else messages.WARNING,
        )

    def get_urls(self):
        custom = [
            path("<path:object_id>/review/", self.admin_site.admin_view(self.review_view),
                 name="events_event_review"),
            path("<path:object_id>/submit-review/", self.admin_site.admin_view(self.submit_review_view),
                 name="events_event_submit_review"),
            path("<path:object_id>/withdraw-review/", self.admin_site.admin_view(self.withdraw_review_view),
                 name="events_event_withdraw_review"),
        ]
        return custom + super().get_urls()

    def change_view(self, request, object_id, form_url="", extra_context=None):
        extra_context = extra_context or {}
        event = self.get_object(request, object_id)
        if event is not None:
            er.refresh_content_hash(event)
            pub = er.get_publication(event)
            state = er.review_state(event, pub=pub)
            extra_context.update({
                "review_state_label": er.STATE_LABELS[state],
                "review_publication": pub if pub and pub.is_live else None,
                "review_can_review": er.can_review(request.user),
                "review_can_submit": er.can_edit(request.user) and state in (
                    er.State.DRAFT, er.State.REJECTED, er.State.LIVE_WITH_CHANGES),
                "review_can_withdraw": er.can_edit(request.user) and state == er.State.PENDING,
                "review_recent": event.reviews.select_related("actor", "last_editor")[:5],
            })
        return super().change_view(request, object_id, form_url, extra_context)

    def _post_action(self, request, object_id, fn, ok_msg):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        if not er.can_edit(request.user):
            raise PermissionDenied
        event = self.get_object(request, object_id)
        if event is None:
            return self._get_obj_does_not_exist_redirect(request, self.opts, object_id)
        try:
            fn(event, request.user, comment=request.POST.get("comment", "").strip())
            self.message_user(request, ok_msg, level=messages.SUCCESS)
        except er.ReviewError as e:
            self.message_user(request, str(e), level=messages.WARNING)
        return redirect(reverse("admin:events_event_change", args=[event.pk]))

    def submit_review_view(self, request, object_id):
        return self._post_action(request, object_id, er.submit, "已送審，等待審核。")

    def withdraw_review_view(self, request, object_id):
        return self._post_action(request, object_id, er.withdraw, "已收回送審，可以繼續編輯。")

    def review_view(self, request, object_id):
        """
        審核頁：草稿與公開版逐欄並排、子表新增／刪除、發布前檢查、審核歷史。
        核准／退回都帶 expected_hash：看到的版本若在送出前被改過就拒絕。
        """
        if not er.can_review(request.user):
            raise PermissionDenied
        event = self.get_object(request, object_id)
        if event is None:
            return self._get_obj_does_not_exist_redirect(request, self.opts, object_id)

        if request.method == "POST":
            decision = request.POST.get("decision")
            expected = request.POST.get("expected_hash", "")
            comment = request.POST.get("comment", "").strip()
            try:
                if decision == "approve":
                    er.approve(event, request.user, expected, comment)
                    self.message_user(request, f"✅ 已核准並發布「{event.title}」，公開頁改為顯示這一版。", level=messages.SUCCESS)
                    # 核准後回列表，方便接著審下一筆
                    return redirect(reverse("admin:events_event_changelist"))
                elif decision == "reject":
                    er.reject(event, request.user, expected, comment)
                    self.message_user(request, "已退回。", level=messages.SUCCESS)
                elif decision == "unpublish":
                    er.unpublish(event, request.user, comment)
                    self.message_user(request, "已下架。", level=messages.SUCCESS)
                else:
                    self.message_user(request, "未知的操作。", level=messages.ERROR)
                    return redirect(reverse("admin:events_event_review", args=[event.pk]))
                return redirect(reverse("admin:events_event_change", args=[event.pk]))
            except er.ReviewError as e:
                self.message_user(request, str(e), level=messages.ERROR)
                return redirect(reverse("admin:events_event_review", args=[event.pk]))

        er.refresh_content_hash(event)
        pub = er.get_publication(event)
        live = pub.content if pub and pub.is_live else None
        draft = er.build_snapshot(event)
        state = er.review_state(event, pub=pub)
        return TemplateResponse(
            request,
            "admin/events/event/review.html",
            {
                **self.admin_site.each_context(request),
                "title": f"審核活動：{event.title}",
                "opts": self.opts,
                "original": event,
                "state_label": er.STATE_LABELS[state],
                "publication": pub,
                "has_live": live is not None,
                "same_as_live": state == er.State.LIVE,
                "diff": er.snapshot_diff(live, draft),
                "problems": er.validate_for_publish(event),
                "warnings": er.publish_warnings(event),
                "reviews": event.reviews.select_related("actor", "last_editor")[:20],
            },
        )


class _ReadOnlyAdmin(admin.ModelAdmin):
    """發布表與審核紀錄只由 events/review.py 寫入，admin 只能看。"""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EventReview)
class EventReviewAdmin(_ReadOnlyAdmin):
    list_display = ("event", "action", "actor", "last_editor", "comment", "created_at")
    list_filter = ("action",)


class EventMilestonePublicationInline(admin.TabularInline):
    model = EventMilestonePublication
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(EventPublication)
class EventPublicationAdmin(_ReadOnlyAdmin):
    list_display = ("__str__", "event_type", "event_subtype", "start_date", "is_live", "approved_by_name", "approved_at")
    list_filter = ("is_live", "event_type", "event_subtype")
    inlines = [EventMilestonePublicationInline]


@admin.register(EventBookmark)
class EventBookmarkAdmin(admin.ModelAdmin):
    list_display = ("member", "publication", "remind_days_before", "created_at")
    raw_id_fields = ("member", "publication")
