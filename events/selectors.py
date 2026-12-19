"""
前台查詢。只讀發布表（EventPublication / EventMilestonePublication），不碰草稿：
VPS 上沒有草稿資料，本機的草稿也還沒審。
"""

import calendar
import datetime as dt
import unicodedata
from dataclasses import dataclass, field

from django.db.models import Exists, OuterRef, Q
from django.db.models.functions import Coalesce
from django.urls import reverse

from . import formatting as fmt
from .country_names import COUNTRY_NAMES
from .models import (
    SPAN_EVENT_TYPES, SUBTYPE_PARENT, SUBTYPES, DatePrecision, EventMilestonePublication, EventPublication,
    EventType,
)

DAY = DatePrecision.DAY
# 日期未定的項目同一天開始時，期間短的排前面（2027 Q1 在 2027 全年之前）
PRECISION_RANK = {"day": 0, "month": 1, "quarter": 2, "year": 3}
EVENT_TYPES = [value for value, _ in EventType.choices]      # 大類


# ─── 文字 ──────────────────────────────────────────

def localized(content, lang):
    """(title, summary)：有該語言的譯文就用譯文，沒有就用原文。"""
    for tr in content.get("translations", []):
        if tr.get("language") == lang and tr.get("title"):
            return tr["title"], tr.get("summary") or content.get("summary", "")
    return content.get("title", ""), content.get("summary", "")


def country_name(code, lang):
    """國家代碼 → 該語言的全名（表由 build_country_names 產生）。查不到就回代碼本身。"""
    code = (code or "").strip().upper()
    if not code:
        return ""
    names = COUNTRY_NAMES.get(code)
    return (names.get(lang) or names.get("en")) if names else code


def location_text(content, lang):
    parts = [content.get("venue"), content.get("city"), country_name(content.get("country_code"), lang)]
    return ", ".join(p for p in parts if p)


def detail_url(pub):
    return reverse("events:detail", kwargs={"slug": pub.slug}) if pub.slug else ""


def available_types(selected=""):
    """
    篩選列要顯示的類型：目前有已發布活動的，依 EVENT_TYPES 的順序。
    以全站為準而非當月：否則選項會隨翻月跳動，也分不出「沒有這種活動」和「這個月沒有」。
    網址上已選的類型一律保留，不然使用者會看不到自己目前篩的是什麼。
    """
    present = set(EventPublication.objects.live().values_list("event_type", flat=True).distinct())
    if selected:
        present.add(selected)
    return [t for t in EVENT_TYPES if t in present]


def available_subtypes(event_type, selected=""):
    """某大類底下，目前有已發布活動的子類（依 SUBTYPES 的順序）。規則同 available_types。"""
    order = [s.value for s in SUBTYPES.get(event_type, [])]
    if not order:
        return []
    present = set(
        EventPublication.objects.live().filter(event_type=event_type)
        .exclude(event_subtype="").values_list("event_subtype", flat=True).distinct()
    )
    if selected:
        present.add(selected)
    return [s for s in order if s in present]


def valid_subtype(event_type, event_subtype):
    """篩選用：子類必須屬於所選的大類，否則視為沒選。"""
    return event_subtype if event_subtype and SUBTYPE_PARENT.get(event_subtype) == event_type else ""


def _hide_long_spans(pubs):
    """
    展會以外的大類（SPAN_EVENT_TYPES 以外）只靠子日期出現在月曆上，活動本身不畫整段期間。
    但只在「確實有子日期可以顯示」時才隱藏：沒有任何發布中的子日期的活動維持原樣，
    不然它會整個從月曆消失、又沒人知道為什麼。
    """
    has_milestones = Exists(
        EventMilestonePublication.objects.filter(publication=OuterRef("pk"), is_live=True)
    )
    return pubs.annotate(_has_ms=has_milestones).exclude(
        ~Q(event_type__in=SPAN_EVENT_TYPES) & Q(_has_ms=True)
    )


def _is_single_day(item):
    """活動只有一天：只填一端、或開始日＝結束日。"""
    return (item.start or item.end) == (item.end or item.start)


def _drop_same_day_milestones(event_items, milestone_items):
    """
    單日活動當天，同一筆活動的子日期不再重複列出：頒獎典禮那天又有一個「結果公布」，
    畫面上會是同一件事出現兩條。活動那一條有類型、地點，所以留活動；子日期在詳情頁的
    時間軸仍然看得到。多日活動不套用：期間內某天的截止日是另一件事，兩條都有意義。
    """
    single = {i.pub.id: i.start or i.end for i in event_items if _is_single_day(i)}
    return [m for m in milestone_items if single.get(m.pub.id) != m.start]


def _filter_type(pubs, milestones, event_type, event_subtype):
    if event_type:
        pubs = pubs.filter(event_type=event_type)
        milestones = milestones.filter(publication__event_type=event_type)
    if event_subtype:
        pubs = pubs.filter(event_subtype=event_subtype)
        milestones = milestones.filter(publication__event_subtype=event_subtype)
    return pubs, milestones


# ─── 月曆項目 ──────────────────────────────────────

@dataclass
class Item:
    kind: str                     # "event" | "milestone"
    pub: EventPublication
    title: str
    url: str
    event_type: str
    schedule_status: str
    event_subtype: str = ""
    location: str = ""
    is_online: bool = False
    start: dt.date = None         # 活動：區間起點（可能只有一端）；子日期：當天
    end: dt.date = None
    milestone_type: str = ""
    milestone_label: str = ""     # staff 自訂的顯示文字（原文），空的就用類型名稱
    date_text: str = ""           # 清單用的日期文字

    @property
    def type_key(self):
        """標籤用最具體的：有子類就用子類，否則用大類。"""
        if self.event_subtype:
            return f"events.subtype.{self.event_subtype}"
        return f"events.type.{self.event_type}"

    @property
    def status_key(self):
        return f"events.status.{self.schedule_status}"

    @property
    def milestone_key(self):
        return f"events.milestone.{self.milestone_type}"

    @property
    def is_cancelled(self):
        return self.schedule_status == "cancelled"

    @property
    def show_status(self):
        return self.schedule_status in ("cancelled", "postponed", "tentative")


def _event_item(pub, lang):
    title, _ = localized(pub.content, lang)
    return Item(
        kind="event", pub=pub, title=title, url=detail_url(pub),
        event_type=pub.event_type, event_subtype=pub.event_subtype, schedule_status=pub.schedule_status,
        location=location_text(pub.content, lang), is_online=pub.is_online,
        start=pub.start_date, end=pub.end_date,
    )


def _milestone_item(ms, lang):
    pub = ms.publication
    title, _ = localized(pub.content, lang)
    return Item(
        kind="milestone", pub=pub, title=title, url=detail_url(pub),
        event_type=pub.event_type, event_subtype=pub.event_subtype, schedule_status=pub.schedule_status,
        start=ms.date, end=None,
        milestone_type=ms.milestone_type, milestone_label=ms.label,
    )


@dataclass
class Day:
    date: dt.date
    in_month: bool
    is_today: bool
    items: list = field(default_factory=list)

    MAX_VISIBLE = 3

    @property
    def visible(self):
        return self.items[: self.MAX_VISIBLE]

    @property
    def overflow(self):
        return self.items[self.MAX_VISIBLE:]


@dataclass
class MonthData:
    year: int
    month: int
    weeks: list           # [[Day x7], ...]，週一開始
    agenda: list          # [(date, [Item...])]，清單版：活動只出現在當月第一天
    undated: list         # [Item...]，日期精度不到「日」
    is_empty: bool


def _month_bounds(year, month):
    first = dt.date(year, month, 1)
    last = dt.date(year, month, calendar.monthrange(year, month)[1])
    return first, last


def month_items(year, month, lang, event_type=None, today=None, event_subtype=None):
    today = today or dt.date.today()
    first, last = _month_bounds(year, month)

    pubs = EventPublication.objects.live()
    milestones = (
        EventMilestonePublication.objects
        .filter(is_live=True, publication__is_live=True)
        .select_related("publication")
    )
    pubs, milestones = _filter_type(pubs, milestones, event_type, event_subtype)

    # 沒有開始日的活動用結束日當單日，反之亦然
    pubs = _hide_long_spans(
        pubs.annotate(_s=Coalesce("start_date", "end_date"), _e=Coalesce("end_date", "start_date"))
    )

    dated_events = [
        _event_item(p, lang)
        for p in pubs.filter(date_precision=DAY, _s__lte=last, _e__gte=first).order_by("_s", "id")
    ]
    dated_ms = [
        _milestone_item(m, lang)
        for m in milestones.filter(date_precision=DAY, date__range=(first, last)).order_by("date", "id")
    ]
    dated_ms = _drop_same_day_milestones(dated_events, dated_ms)

    # 日期未定：精度 month/quarter/year，期間涵蓋本月就列出。anchor 最早可能在一年前（year 精度）。
    year_ago = first.replace(year=first.year - 1)
    undated = []
    for p in sorted(pubs.exclude(date_precision=DAY).filter(_s__gt=year_ago, _s__lte=last).order_by("_s", "id"),
                    key=lambda p: (p._s, PRECISION_RANK[p.date_precision])):
        if (year, month) in fmt.period_months(p._s, p.date_precision):
            item = _event_item(p, lang)
            item.date_text = fmt.period_text(p._s, p.date_precision, lang)
            undated.append(item)
    for m in sorted(milestones.exclude(date_precision=DAY).filter(date__gt=year_ago, date__lte=last).order_by("date", "id"),
                    key=lambda m: (m.date, PRECISION_RANK[m.date_precision])):
        if (year, month) in fmt.period_months(m.date, m.date_precision):
            item = _milestone_item(m, lang)
            item.date_text = fmt.period_text(m.date, m.date_precision, lang)
            undated.append(item)

    # 月曆格：活動畫在區間內的每一天；同一天先列活動再列子日期
    weeks = []
    by_date = {}
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        row = []
        for d in week:
            day = Day(date=d, in_month=(d.month == month), is_today=(d == today))
            by_date[d] = day
            row.append(day)
        weeks.append(row)
    for item in dated_events:
        s = item.start or item.end
        e = item.end or item.start
        d = max(s, first)
        while d <= min(e, last):
            by_date[d].items.append(item)
            d += dt.timedelta(days=1)
    for item in dated_ms:
        by_date[item.start].items.append(item)

    # 清單：活動只放在當月的第一天（不要一個四天的展會連續出現四次），附上完整區間
    agenda_map = {}
    for item in dated_events:
        item.date_text = fmt.range_text(item.start, item.end, lang)
        agenda_map.setdefault(max(item.start or item.end, first), []).append(item)
    for item in dated_ms:
        item.date_text = fmt.day_text(item.start, lang)
        agenda_map.setdefault(item.start, []).append(item)
    agenda = sorted(agenda_map.items())

    return MonthData(
        year=year, month=month, weeks=weeks, agenda=agenda, undated=undated,
        is_empty=not (dated_events or dated_ms or undated),
    )


# ─── 即將到來 ──────────────────────────────────────

UPCOMING_MONTHS = (6, 12, 24)


@dataclass
class UpcomingData:
    ongoing: list         # 已經開始、還沒結束的活動
    months: list          # [(year, month, [Item...])]，依月份，活動放在開始日所在的月份
    undated: list         # 日期精度不到「日」、期間還沒過完的項目
    is_empty: bool
    horizon_end: dt.date


def _horizon_end(today, months):
    """今天所在月份起算 months 個月的最後一天（months=6 → 含本月共 6 個日曆月）。"""
    y, m0 = divmod(today.year * 12 + (today.month - 1) + months, 12)
    return dt.date(y, m0 + 1, 1) - dt.timedelta(days=1)


def upcoming_items(lang, today=None, months=6, event_type=None, event_subtype=None):
    today = today or dt.date.today()
    end = _horizon_end(today, months)

    pubs = EventPublication.objects.live()
    milestones = (
        EventMilestonePublication.objects
        .filter(is_live=True, publication__is_live=True)
        .select_related("publication")
    )
    pubs, milestones = _filter_type(pubs, milestones, event_type, event_subtype)
    pubs = _hide_long_spans(
        pubs.annotate(_s=Coalesce("start_date", "end_date"), _e=Coalesce("end_date", "start_date"))
    )

    ongoing, dated = [], []
    for p in pubs.filter(date_precision=DAY, _e__gte=today, _s__lte=end).order_by("_s", "id"):
        item = _event_item(p, lang)
        item.date_text = fmt.range_text(item.start, item.end, lang)
        (ongoing if p._s < today else dated).append((p._s, 0, item))
    for m in milestones.filter(date_precision=DAY, date__range=(today, end)).order_by("date", "id"):
        item = _milestone_item(m, lang)
        item.date_text = fmt.day_text(m.date, lang)
        dated.append((m.date, 1, item))     # 同一天活動排在子日期前面
    # 單日活動當天的同筆子日期不重複列出（理由見 _drop_same_day_milestones）
    single = {i.pub.id: d for d, rank, i in dated if rank == 0 and _is_single_day(i)}
    dated = [t for t in dated if not (t[1] == 1 and single.get(t[2].pub.id) == t[0])]
    dated.sort(key=lambda t: (t[0], t[1]))

    grouped = {}
    for d, _, item in dated:
        grouped.setdefault((d.year, d.month), []).append(item)

    # 日期未定：期間（月／季／年）的最後一個月還沒過完，而且第一個月在範圍內
    now_ym, end_ym = (today.year, today.month), (end.year, end.month)
    year_ago = today.replace(year=today.year - 1)
    undated = []
    for p in pubs.exclude(date_precision=DAY).filter(_s__gt=year_ago, _s__lte=end).order_by("_s", "id"):
        span = fmt.period_months(p._s, p.date_precision)
        if span and span[-1] >= now_ym and span[0] <= end_ym:
            item = _event_item(p, lang)
            item.date_text = fmt.period_text(p._s, p.date_precision, lang)
            undated.append((p._s, PRECISION_RANK[p.date_precision], item))
    for m in milestones.exclude(date_precision=DAY).filter(date__gt=year_ago, date__lte=end).order_by("date", "id"):
        span = fmt.period_months(m.date, m.date_precision)
        if span and span[-1] >= now_ym and span[0] <= end_ym:
            item = _milestone_item(m, lang)
            item.date_text = fmt.period_text(m.date, m.date_precision, lang)
            undated.append((m.date, PRECISION_RANK[m.date_precision], item))
    undated.sort(key=lambda t: (t[0], t[1]))

    return UpcomingData(
        ongoing=[i for _, _, i in ongoing],
        months=[(y, m, items) for (y, m), items in sorted(grouped.items())],
        undated=[i for _, _, i in undated],
        is_empty=not (ongoing or grouped or undated),
        horizon_end=end,
    )


# ─── 地圖 ──────────────────────────────────────────

MAP_DAYS = (7, 14, 30)      # 地圖可選的範圍天數；上限刻意限制，點太多也看不清楚
MAP_DEFAULT_DAYS = 30


def range_items(start, end, lang, event_type=None, event_subtype=None):
    """
    [start, end]（含）內的所有項目，依日期排序，日期未定的排最後：
    日精度的活動（含已開始仍在進行的）、日精度的子日期、以及期間與範圍有交集的月／季／年精度項目。
    規則與 month_items / upcoming_items 一致（類型篩選、比賽與募資只靠子日期、單日活動當天的子日期去重）。
    """
    pubs = EventPublication.objects.live()
    milestones = (
        EventMilestonePublication.objects
        .filter(is_live=True, publication__is_live=True)
        .select_related("publication")
    )
    pubs, milestones = _filter_type(pubs, milestones, event_type, event_subtype)
    pubs = _hide_long_spans(
        pubs.annotate(_s=Coalesce("start_date", "end_date"), _e=Coalesce("end_date", "start_date"))
    )

    events = []
    for p in pubs.filter(date_precision=DAY, _s__lte=end, _e__gte=start).order_by("_s", "id"):
        item = _event_item(p, lang)
        item.date_text = fmt.range_text(item.start, item.end, lang)
        events.append(item)
    ms_items = []
    for m in milestones.filter(date_precision=DAY, date__range=(start, end)).order_by("date", "id"):
        item = _milestone_item(m, lang)
        item.date_text = fmt.day_text(m.date, lang)
        ms_items.append(item)
    ms_items = _drop_same_day_milestones(events, ms_items)
    dated = sorted(
        [(i.start or i.end, 0, i) for i in events] + [(i.start, 1, i) for i in ms_items],
        key=lambda t: (t[0], t[1]),
    )

    # 日期未定：期間涵蓋的月份與範圍涵蓋的月份有交集
    range_months = set()
    d = start.replace(day=1)
    while d <= end:
        range_months.add((d.year, d.month))
        d = (d + dt.timedelta(days=32)).replace(day=1)
    year_ago = start.replace(year=start.year - 1)
    undated = []
    for p in pubs.exclude(date_precision=DAY).filter(_s__gt=year_ago, _s__lte=end).order_by("_s", "id"):
        if range_months & set(fmt.period_months(p._s, p.date_precision)):
            item = _event_item(p, lang)
            item.date_text = fmt.period_text(p._s, p.date_precision, lang)
            undated.append((p._s, PRECISION_RANK[p.date_precision], item))
    for m in milestones.exclude(date_precision=DAY).filter(date__gt=year_ago, date__lte=end).order_by("date", "id"):
        if range_months & set(fmt.period_months(m.date, m.date_precision)):
            item = _milestone_item(m, lang)
            item.date_text = fmt.period_text(m.date, m.date_precision, lang)
            undated.append((m.date, PRECISION_RANK[m.date_precision], item))
    undated.sort(key=lambda t: (t[0], t[1]))
    return [i for _, _, i in dated] + [i for _, _, i in undated]


# ─── 搜尋 ──────────────────────────────────────────

SEARCH_MIN_LEN = 2
SEARCH_MAX_LEN = 100
SEARCH_MAX_RESULTS = 100


def _fold(text):
    """比對用：轉小寫、去掉重音（Düsseldorf ≈ dusseldorf），查詢與內容用同一個函式處理。"""
    text = unicodedata.normalize("NFKD", str(text or "")).casefold()
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _search_haystack(content):
    """可被搜尋的文字：各語言標題與簡介、場地城市國家、相關公司、遊戲／版本、系列。"""
    d = content.get("display", {})
    parts = [content.get("title"), content.get("summary"), content.get("venue"), content.get("city"),
             d.get("series_name")]
    for tr in content.get("translations", []):
        parts += [tr.get("title"), tr.get("summary")]
    code = (content.get("country_code") or "").strip().upper()
    if code:
        parts += list(COUNTRY_NAMES.get(code, {}).values()) or [code]
    parts += d.get("entities", {}).values()
    parts += d.get("games", {}).values()
    parts += [ed.get("name") for ed in d.get("editions", {}).values()]
    return _fold(" ".join(p for p in parts if p))


def _search_is_past(pub, today):
    last = pub.end_date or pub.start_date
    if not last:
        return False
    if pub.date_precision != DAY:
        y, m = fmt.period_months(pub.start_date or pub.end_date, pub.date_precision)[-1]
        last = dt.date(y, m, calendar.monthrange(y, m)[1])
    return last < today


def search_items(query, lang, today=None):
    """
    已發布活動的關鍵字搜尋（空白分隔的每個詞都要出現，AND）。回傳 (upcoming, past, truncated)：
    還沒結束的依開始日由近到遠，已結束的由近到遠；兩組合計最多 SEARCH_MAX_RESULTS 筆。
    活動數量不大，直接在 Python 比對。
    """
    today = today or dt.date.today()
    tokens = [t for t in _fold(query).split() if t]
    if not tokens:
        return [], [], False
    upcoming, past = [], []
    for p in EventPublication.objects.live():
        hay = _search_haystack(p.content or {})
        if not all(t in hay for t in tokens):
            continue
        item = _event_item(p, lang)
        if p.date_precision == DAY:
            item.date_text = fmt.range_text(item.start, item.end, lang)
        else:
            item.date_text = fmt.period_text(p.start_date or p.end_date, p.date_precision, lang)
        key = (p.start_date or p.end_date or dt.date.max, PRECISION_RANK[p.date_precision])
        (past if _search_is_past(p, today) else upcoming).append((key, item))
    upcoming.sort(key=lambda t: t[0])
    past.sort(key=lambda t: t[0], reverse=True)
    upcoming = [i for _, i in upcoming]
    past = [i for _, i in past]
    truncated = len(upcoming) + len(past) > SEARCH_MAX_RESULTS
    upcoming = upcoming[:SEARCH_MAX_RESULTS]
    return upcoming, past[:SEARCH_MAX_RESULTS - len(upcoming)], truncated


def locate(content):
    """
    活動在地圖上的位置：(緯度, 經度, 是否約略) 或 None。
    有經緯度就用精確位置；否則退回國家中心點，再不行用 region（ISO-3166 alpha-3）對應的國家。
    """
    from .country_centroids import CENTROIDS, REGION_TO_COUNTRY

    try:
        lat, lng = float(content.get("latitude")), float(content.get("longitude"))
        if -90 <= lat <= 90 and -180 <= lng <= 180:
            return lat, lng, False
    except (TypeError, ValueError):
        pass
    for code in ((content.get("country_code") or "").strip().upper(),
                 REGION_TO_COUNTRY.get((content.get("region") or "").strip().upper(), "")):
        if code in CENTROIDS:
            lat, lng = CENTROIDS[code]
            return lat, lng, True
    return None


def map_points(items):
    """
    把項目放上地圖：座標相同的合併成一個點（同一場館、或同一國家的約略位置）。
    回傳 (points, unlocated)；point = {"id", "lat", "lng", "approx", "items"}。
    純線上或完全沒有地點資料的項目進 unlocated。
    """
    points, order, unlocated = {}, [], []
    for item in items:
        loc = locate(item.pub.content or {})
        if loc is None:
            unlocated.append(item)
            continue
        lat, lng, approx = loc
        key = (round(lat, 4), round(lng, 4), approx)
        if key not in points:
            points[key] = {"id": f"p{len(order)}", "lat": lat, "lng": lng, "approx": approx, "items": []}
            order.append(key)
        points[key]["items"].append(item)
    return [points[k] for k in order], unlocated


# ─── 詳情頁 ────────────────────────────────────────

def live_publication(slug):
    return EventPublication.objects.live().filter(slug=slug).first()


def detail_milestones(pub, lang, today=None):
    """詳情頁的子日期時間軸。只列發布中的，日期精度照各自的格式。"""
    today = today or dt.date.today()
    rows = []
    for m in pub.milestones.filter(is_live=True).order_by("date", "id"):
        rows.append({
            "key": f"events.milestone.{m.milestone_type}",
            "label": m.label,
            "date_text": fmt.period_text(m.date, m.date_precision, lang),
            "time": m.time,
            "region": m.region_code,
            "is_past": m.date < today if m.date_precision == DAY else False,
        })
    return rows


def detail_games(content):
    """[(角色 key, 名稱, 版本 slug 或 "")]：有版本的連到版本頁，只有遊戲的顯示純文字。"""
    d = content.get("display", {})
    rows = []
    for g in content.get("games", []):
        if g.get("edition_id"):
            ed = d.get("editions", {}).get(g["edition_id"], {})
            rows.append((f"events.game_role.{g['role']}", ed.get("name", ""), ed.get("slug", ""), g.get("note", "")))
        else:
            rows.append((f"events.game_role.{g['role']}", d.get("games", {}).get(g.get("game_id"), ""), "", g.get("note", "")))
    return [r for r in rows if r[1]]


def detail_entities(content, urls=None):
    """[(角色 key, 名稱, 官網 URL 或 "")]；官網由呼叫端即時查 Entity.website（快照裡沒存）。"""
    d = content.get("display", {}).get("entities", {})
    urls = urls or {}
    return [
        (f"events.entity_role.{e['role']}", d.get(e["entity_id"], ""), urls.get(str(e["entity_id"]), ""))
        for e in content.get("entities", [])
        if d.get(e["entity_id"])
    ]
