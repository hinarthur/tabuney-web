"""
桌遊活動月曆：展會、比賽、新品發售、募資等重要日子。

比照流程圖（game.RulebookFlowchart / FlowchartPublication）的「草稿 + 發布快照」：

  本機（草稿，不同步）                 VPS（發布，同步）
  EventSeries                          EventPublication          (PK = Event.id)
  Event ─┬ EventTranslation              └ EventMilestonePublication (PK = EventMilestone.id)
         ├ EventMilestone              EventBookmark（會員資料，只在 VPS 產生）
         ├ EventGame
         ├ EventEntity
         └ EventReview（審核紀錄）

staff 編輯草稿；super admin（events.review_event）核准時由 events/review.py
寫入發布表。前台只讀發布表，所以核准後再改草稿不影響公開內容，直到再次核准。
"""

import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from game.models import TimeStampedModel
from translation.models import Region, Tribe


# ─── 共用 choices ─────────────────────────────────

class EventType(models.TextChoices):
    """大類（必填）。"""
    CONVENTION = "convention", "展會"
    CONTEST = "contest", "比賽"
    TRAINING = "training", "培訓"
    PRODUCT = "product", "產品"
    AWARD = "award", "獎項"
    OTHER = "other", "其他"


class EventSubtype(models.TextChoices):
    """子類（選填）。每個子類只屬於一個大類，見 SUBTYPES。"""
    DESIGN_CONTEST = "design_contest", "設計比賽"
    TOURNAMENT = "tournament", "遊戲比賽"
    COURSE = "course", "課程"
    WORKSHOP = "workshop", "工作坊"
    CERTIFICATE = "certificate", "證書"
    RELEASE = "release", "發售"
    CROWDFUNDING = "crowdfunding", "募資"
    WAREHOUSE_SALE = "warehouse_sale", "倉庫特賣"


# 大類 → 其下的子類。沒有出現的大類（convention／award／other）沒有子類。
SUBTYPES = {
    EventType.CONTEST: [EventSubtype.DESIGN_CONTEST, EventSubtype.TOURNAMENT],
    EventType.TRAINING: [EventSubtype.COURSE, EventSubtype.WORKSHOP, EventSubtype.CERTIFICATE],
    EventType.PRODUCT: [EventSubtype.RELEASE, EventSubtype.CROWDFUNDING, EventSubtype.WAREHOUSE_SALE],
}
SUBTYPE_PARENT = {sub.value: parent.value for parent, subs in SUBTYPES.items() for sub in subs}

# 月曆怎麼畫活動：
#   展會（SPAN_EVENT_TYPES）：從開始日畫到結束日，每一天都在月曆上。
#     若展會中間有休館日，結束日留空，把每個開放日各寫成一筆子日期（類型「開放日」）。
#   其他大類：只要有子日期，就只標出子日期（報名截止、作品提交、頒獎日、發售日…），
#     不畫活動本身的整段期間——這些活動橫跨的時間長，整段畫出來會蓋住一整排而看不出重點。
#     所以活動日本身也要寫成一筆子日期，不然那一天不會出現（審核頁會提醒）。
#     開始日／結束日仍保留，詳情頁和搜尋引擎的結構化資料照常用。
#     沒有任何子日期的活動會退回畫整段期間（見 selectors._hide_long_spans）。
SPAN_EVENT_TYPES = {EventType.CONVENTION.value}


def is_milestone_only(event_type):
    """這個大類的活動，月曆上是否只標子日期（有子日期的前提下）。"""
    return event_type not in SPAN_EVENT_TYPES


def subtype_error(event_type, event_subtype):
    """子類與大類不符時回傳錯誤訊息，沒問題回 None。子類留空永遠合法。"""
    if not event_subtype:
        return None
    parent = SUBTYPE_PARENT.get(event_subtype)
    if parent is None:
        return f"不認識的子類「{event_subtype}」。"
    if parent != event_type:
        label = dict(EventType.choices).get(parent, parent)
        return f"子類「{dict(EventSubtype.choices)[event_subtype]}」屬於大類「{label}」，與所選大類不符。"
    return None


class DatePrecision(models.TextChoices):
    """只知道「2027 Q2」時，日期存該期間第一天，precision 記 quarter，前台照精度顯示。"""
    DAY = "day", "日"
    MONTH = "month", "月"
    QUARTER = "quarter", "季"
    YEAR = "year", "年"


class ScheduleStatus(models.TextChoices):
    """活動本身的狀態，和審核無關。"""
    SCHEDULED = "scheduled", "如期"
    TENTATIVE = "tentative", "未確定"
    POSTPONED = "postponed", "延期"
    CANCELLED = "cancelled", "取消"


class MilestoneType(models.TextChoices):
    REGISTRATION_OPEN = "registration_open", "開放報名"
    REGISTRATION_CLOSE = "registration_close", "報名截止"
    OPEN_DAY = "open_day", "開放日"
    SUBMISSION_DEADLINE = "submission_deadline", "作品提交截止"
    TICKET_SALE_OPEN = "ticket_sale_open", "門票開售"
    EARLY_BIRD_DEADLINE = "early_bird_deadline", "早鳥截止"
    JUDGING = "judging", "評審"
    FINALISTS_ANNOUNCED = "finalists_announced", "入圍公布"
    RESULTS_ANNOUNCED = "results_announced", "結果公布"
    PREORDER_OPEN = "preorder_open", "開放預購"
    RELEASE = "release", "發售"
    CAMPAIGN_LAUNCH = "campaign_launch", "募資開始"
    CAMPAIGN_END = "campaign_end", "募資結束"
    OTHER = "other", "其他"


def event_image_upload(instance, filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "jpg"
    return f"events/{instance.id}.{ext}"


# ─── 草稿表（只在本機） ───────────────────────────

class EventSeries(TimeStampedModel):
    """歷屆分組（例如 Essen Spiel）。不帶 event_type：同一系列可同時有展會和比賽。"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, allow_unicode=True)
    website = models.URLField(blank=True)
    organizer = models.ForeignKey(
        "game.Entity", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="event_series",
    )
    note = models.CharField(max_length=200, blank=True, help_text="給人看的備註，例如「每年 10 月」")

    class Meta:
        verbose_name_plural = "event series"

    def __str__(self):
        return self.name


class Event(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    series = models.ForeignKey(
        EventSeries, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="events",
    )
    event_type = models.CharField(max_length=20, choices=EventType.choices, db_index=True, verbose_name="大類")
    event_subtype = models.CharField(
        max_length=20, choices=EventSubtype.choices, blank=True, default="", verbose_name="子類",
        help_text="選填，必須屬於上面選的大類：比賽（設計比賽／遊戲比賽）、培訓（課程／工作坊／證書）、產品（發售／募資／倉庫特賣）",
    )

    # 原文標題/簡介；其他語言放 EventTranslation
    title = models.CharField(max_length=200)
    summary = models.TextField(blank=True)
    language = models.ForeignKey(
        Tribe, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
        help_text="原文標題/簡介的語言",
    )
    # null 理由同 Edition.slug：繞過 save() 的建立路徑不會讓頁面 500
    slug = models.SlugField(max_length=220, unique=True, null=True, blank=True, allow_unicode=True)

    # 可留空：比賽常查不到開始徵件日，只知道截止日等子日期（放 EventMilestone）。
    # 沒有 start_date 的活動在月曆上靠 end_date 或子日期出現；發布前至少要有其中一個日期（見 review.validate_for_publish）。
    start_date = models.DateField(null=True, blank=True, help_text="不確定可留空，改填下方的子日期")
    end_date = models.DateField(null=True, blank=True, help_text="單日活動留空；開始日不明但知道結束日時，只填這個也可以")
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    timezone = models.CharField(max_length=64, default="UTC", help_text="IANA 時區，例如 Europe/Berlin")
    date_precision = models.CharField(max_length=10, choices=DatePrecision.choices, default=DatePrecision.DAY)
    schedule_status = models.CharField(
        max_length=20, choices=ScheduleStatus.choices, default=ScheduleStatus.SCHEDULED,
    )
    # 預留：目前沒有客觀分級標準，可留空
    importance = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text="1–10，可留空（尚無客觀標準，預留）",
    )

    is_online = models.BooleanField(default=False)
    venue = models.CharField(max_length=200, blank=True)
    city = models.CharField(max_length=100, blank=True)
    country_code = models.CharField(max_length=2, blank=True, help_text="ISO-3166 alpha-2，例如 DE")
    region = models.ForeignKey(
        Region, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="events",
    )
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    url = models.URLField(max_length=500, blank=True)
    image = models.ImageField(upload_to=event_image_upload, blank=True)

    # 最後編輯者（審核紀錄會快照這個）
    content_edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    content_edited_at = models.DateTimeField(null=True, blank=True)
    # 草稿快照（Event + 子表）的雜湊，由 events.review.refresh_content_hash() 維護。
    # 存成欄位是為了讓列表的審核狀態篩選能用 SQL 比對公開版／審核紀錄。
    content_hash = models.CharField(max_length=64, blank=True, editable=False)

    class Meta:
        ordering = ["start_date"]
        permissions = [
            ("review_event", "Can approve/reject/unpublish events"),
        ]
        constraints = [
            models.CheckConstraint(
                check=Q(end_date__isnull=True) | Q(end_date__gte=models.F("start_date")),
                name="events_event_end_after_start",
            ),
        ]
        indexes = [
            models.Index(fields=["start_date"]),
        ]

    def __str__(self):
        return f"{self.title} ({self.start_date})" if self.start_date else self.title

    def clean(self):
        super().clean()
        error = subtype_error(self.event_type, self.event_subtype)
        if error:
            raise ValidationError({"event_subtype": error})

    def save(self, *args, **kwargs):
        if not self.slug and self.title:
            self.slug = build_unique_event_slug(self)
        super().save(*args, **kwargs)


# 固定路由（見 events/web_urls.py）佔用的路徑，活動不能取這些 slug
RESERVED_SLUGS = {"upcoming", "map", "search"}


def build_unique_event_slug(event) -> str:
    """
    `<標題>-<年>`。撞名時加 UUID 前綴而非計數器，理由同 game/slugs.py：
    本機與 VPS 兩個資料庫的插入順序不同，計數器會算出不同 slug。
    """
    from game.slugs import slugify_title

    base = slugify_title(event.title) or "event"
    if base in RESERVED_SLUGS:
        base = f"{base}-event"
    if event.start_date:
        year = str(event.start_date.year)
        if not base.endswith(year):
            base = f"{base}-{year}"
    base = base[:200]
    taken = Event.objects.exclude(pk=event.pk)
    if not taken.filter(slug=base).exists():
        return base
    return f"{base}-{str(event.id)[:8]}"


class EventMilestone(TimeStampedModel):
    """活動內的子日期：報名截止、作品提交、結果公布、各地區發售日等。"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="milestones")
    milestone_type = models.CharField(max_length=30, choices=MilestoneType.choices)
    label = models.CharField(max_length=200, blank=True, help_text="留空就用類型名稱")
    date = models.DateField()
    time = models.TimeField(null=True, blank=True)
    date_precision = models.CharField(max_length=10, choices=DatePrecision.choices, default=DatePrecision.DAY)
    region = models.ForeignKey(
        Region, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
        help_text="只適用某地區時填，例如美版/歐版發售日不同",
    )
    sort_order = models.SmallIntegerField(default=0)

    class Meta:
        ordering = ["date", "sort_order"]
        indexes = [models.Index(fields=["event", "date"])]

    def __str__(self):
        return f"{self.label or self.get_milestone_type_display()} ({self.date})"


class EventTranslation(TimeStampedModel):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="translations")
    language = models.ForeignKey(Tribe, on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=200)
    summary = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "language"], name="events_translation_event_lang_uq"),
        ]

    def __str__(self):
        return f"{self.title} [{self.language_id}]"


class EventGame(TimeStampedModel):
    """活動和遊戲/版本的關聯。刻意做成實體表而非 M2M：M2M 變更不會動 updated_at。"""

    class Role(models.TextChoices):
        RELEASE = "release", "發售"
        PREVIEW = "preview", "首次展出"
        TOURNAMENT_TITLE = "tournament_title", "比賽項目"
        AWARD_NOMINEE = "award_nominee", "獎項入圍"
        AWARD_WINNER = "award_winner", "獎項得主"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="game_links")
    game = models.ForeignKey(
        "game.Game", null=True, blank=True,
        on_delete=models.CASCADE, related_name="event_links",
    )
    edition = models.ForeignKey(
        "game.Edition", null=True, blank=True,
        on_delete=models.CASCADE, related_name="event_links",
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=Q(game__isnull=False) | Q(edition__isnull=False),
                name="events_eventgame_game_or_edition",
            ),
        ]

    def __str__(self):
        return f"{self.event_id} → {self.edition_id or self.game_id} ({self.role})"


class EventEntity(TimeStampedModel):
    class Role(models.TextChoices):
        ORGANIZER = "organizer", "主辦"
        EXHIBITOR = "exhibitor", "參展"
        SPONSOR = "sponsor", "贊助"
        PUBLISHER = "publisher", "發行"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="entity_links")
    entity = models.ForeignKey("game.Entity", on_delete=models.CASCADE, related_name="event_links")
    role = models.CharField(max_length=20, choices=Role.choices)

    class Meta:
        verbose_name_plural = "event entities"
        constraints = [
            models.UniqueConstraint(fields=["event", "entity", "role"], name="events_evententity_uq"),
        ]

    def __str__(self):
        return f"{self.entity} ({self.role})"


class EventReview(TimeStampedModel):
    """審核紀錄（只增不改，只在本機，不同步）。結構照 game.FlowchartReview。"""

    class Action(models.TextChoices):
        SUBMITTED = "submitted", "送審"
        WITHDRAWN = "withdrawn", "收回送審"
        APPROVED = "approved", "核准發布"
        REJECTED = "rejected", "退回"
        UNPUBLISHED = "unpublished", "下架"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="reviews")
    action = models.CharField(max_length=20, choices=Action.choices, db_index=True)
    content_hash = models.CharField(max_length=64, blank=True)
    content = models.JSONField(null=True, blank=True, default=None)
    comment = models.TextField(blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="event_review_actions",
    )
    last_editor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["event", "-created_at"])]

    def __str__(self):
        return f"EventReview[{self.action}] {self.event_id}"


# ─── 發布表（同步到 VPS，前台只讀這裡） ────────────

class EventPublicationQuerySet(models.QuerySet):
    def live(self):
        return self.filter(is_live=True)


class EventPublication(TimeStampedModel):
    """
    核准當下的快照。只有 events/review.py 會寫這張表。

    id 的值 = Event.id，但刻意不建 FK：VPS 上沒有草稿資料。
    content 存完整快照（翻譯、series、entities、games 摘要）；月曆查詢要用的
    欄位另外反正規化成實體欄位，才能建 index。
    """
    id = models.UUIDField(primary_key=True, editable=False, help_text="= Event.id")
    content = models.JSONField(default=dict)
    content_hash = models.CharField(max_length=64)

    event_type = models.CharField(max_length=20, choices=EventType.choices)
    event_subtype = models.CharField(max_length=20, choices=EventSubtype.choices, blank=True, default="")
    slug = models.SlugField(max_length=220, unique=True, null=True, blank=True, allow_unicode=True)
    # 沒有 start_date 的活動只靠 EventMilestonePublication 出現在月曆上
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    date_precision = models.CharField(max_length=10, choices=DatePrecision.choices, default=DatePrecision.DAY)
    schedule_status = models.CharField(max_length=20, choices=ScheduleStatus.choices)
    importance = models.PositiveSmallIntegerField(null=True, blank=True)
    country_code = models.CharField(max_length=2, blank=True)
    is_online = models.BooleanField(default=False)
    series_slug = models.CharField(max_length=220, blank=True, db_index=True)
    # 遊戲頁反查「相關活動」：game_ids__contains=[game.id]
    game_ids = ArrayField(models.UUIDField(), default=list, blank=True)

    # 下架設 False 而不刪列：updated_at 會動，delta sync 才能把下架傳到 VPS
    is_live = models.BooleanField(default=True, db_index=True)
    # 存帳號名稱字串而非 User FK：VPS 上 User id 對不上
    approved_by_name = models.CharField(max_length=150, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    objects = EventPublicationQuerySet.as_manager()

    class Meta:
        indexes = [
            models.Index(fields=["is_live", "start_date"], name="events_pub_live_start_idx"),
            models.Index(fields=["is_live", "event_type", "start_date"], name="events_pub_live_type_idx"),
            models.Index(fields=["is_live", "country_code", "start_date"], name="events_pub_live_cc_idx"),
            GinIndex(fields=["game_ids"], name="events_pub_game_ids_gin"),
        ]

    def __str__(self):
        title = (self.content or {}).get("title", "")
        return f"EventPublication {title or self.id} ({'live' if self.is_live else 'withdrawn'})"


class EventMilestonePublication(TimeStampedModel):
    """
    id = EventMilestone.id。重新核准時，草稿裡已刪除的 milestone 改 is_live=False，不刪列。
    月曆查詢要同時確認 publication__is_live。
    """
    id = models.UUIDField(primary_key=True, editable=False, help_text="= EventMilestone.id")
    publication = models.ForeignKey(EventPublication, on_delete=models.CASCADE, related_name="milestones")
    milestone_type = models.CharField(max_length=30, choices=MilestoneType.choices)
    label = models.CharField(max_length=200, blank=True)
    date = models.DateField()
    time = models.TimeField(null=True, blank=True)
    date_precision = models.CharField(max_length=10, choices=DatePrecision.choices, default=DatePrecision.DAY)
    region_code = models.CharField(max_length=20, blank=True)
    is_live = models.BooleanField(default=True)

    class Meta:
        ordering = ["date"]
        indexes = [models.Index(fields=["is_live", "date"], name="events_mspub_live_date_idx")]

    def __str__(self):
        return f"{self.label or self.get_milestone_type_display()} ({self.date})"


class EventBookmark(models.Model):
    """會員收藏（只在 VPS 由登入會員產生；匿名訪客不寫任何資料）。"""
    member = models.ForeignKey("member.Member", on_delete=models.CASCADE, related_name="event_bookmarks")
    publication = models.ForeignKey(EventPublication, on_delete=models.CASCADE, related_name="bookmarks")
    remind_days_before = models.PositiveSmallIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["member", "publication"], name="events_bookmark_member_pub_uq"),
        ]
