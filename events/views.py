"""
前台活動月曆與詳情頁。

全部用 GET 參數（month / view / type），不寫 session、不設 cookie（零 cookie 原則）。
"""

import datetime as dt

from django.conf import settings
from django.http import Http404
from django.shortcuts import render
from django.urls import Resolver404, resolve, reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from urllib.parse import parse_qsl, urlencode, urlsplit

from stats.utils import log_page_visit

from . import formatting as fmt
from . import selectors as sel
from .structured_data import event_jsonld


# 這些參數會讓同一個活動頁變出無窮多個網址（每頁又都有「上一個 / 下一個」連結），
# 爬蟲沿著日期一路爬，到訪數就會被灌水（2026-12 單日 6.5 萬）。帶了其中任何一個
# 就不計入到訪；type / sub 是真人正常的篩選操作，照算。
_DATE_NAV_PARAMS = ("start", "month", "days", "months")


def _log_events_visit(request):
    if any(p in request.GET for p in _DATE_NAV_PARAMS):
        return
    log_page_visit(request, "events")


VIEWS = ("grid", "list")
MAX_YEARS_AWAY = 5


def _parse_month(value, today):
    """'2027-03' → (2027, 3)。不合法或離今天超過 MAX_YEARS_AWAY 年就回當月。"""
    try:
        y, m = (int(x) for x in (value or "").split("-"))
        dt.date(y, m, 1)
    except (ValueError, TypeError):
        return today.year, today.month
    if abs(y - today.year) > MAX_YEARS_AWAY:
        return today.year, today.month
    return y, m


def _type_filters(url, selected):
    """[(大類, 網址)]，第一筆是「全部」。只有「全部」加至多一種大類時回空清單（不需要篩選列）。"""
    types = sel.available_types(selected)
    if len(types) < 2:
        return []
    # 換大類時一併清掉子類，因為子類只屬於原本的大類
    return [("", url(type="", sub=""))] + [(t, url(type=t, sub="")) for t in types]


def _subtype_filters(url, event_type, selected_sub):
    """選了有子類的大類時，才有第二排：[(子類, 網址)]，第一筆「全部」只取消子類。少於兩種子類就不顯示。"""
    subs = sel.available_subtypes(event_type, selected_sub)
    if len(subs) < 2:
        return []
    return [("", url(sub=""))] + [(s, url(sub=s)) for s in subs]


def _read_type(request):
    """從網址讀 (大類, 子類)。不合法的值視為沒選；子類必須屬於大類。"""
    event_type = request.GET.get("type") if request.GET.get("type") in sel.EVENT_TYPES else ""
    event_subtype = sel.valid_subtype(event_type, request.GET.get("sub", ""))
    return event_type, event_subtype


def _shift(year, month, delta):
    idx = year * 12 + (month - 1) + delta
    return idx // 12, idx % 12 + 1


def calendar_view(request):
    today = timezone.localdate()
    year, month = _parse_month(request.GET.get("month"), today)
    view = request.GET.get("view") if request.GET.get("view") in VIEWS else ""
    event_type, event_subtype = _read_type(request)
    lang = request.lang

    data = sel.month_items(year, month, lang, event_type=event_type or None, today=today,
                           event_subtype=event_subtype or None)
    base = reverse("events:calendar")

    def url(**overrides):
        params = {"month": f"{year:04d}-{month:02d}", "view": view, "type": event_type, "sub": event_subtype}
        params.update(overrides)
        query = urlencode({k: v for k, v in params.items() if v})
        return f"{base}?{query}" if query else base

    py, pm = _shift(year, month, -1)
    ny, nm = _shift(year, month, 1)
    # 前後超出可瀏覽範圍就不給連結（_parse_month 也會擋）
    prev_url = url(month=f"{py:04d}-{pm:02d}") if abs(py - today.year) <= MAX_YEARS_AWAY else ""
    next_url = url(month=f"{ny:04d}-{nm:02d}") if abs(ny - today.year) <= MAX_YEARS_AWAY else ""

    _log_events_visit(request)
    # 切換語言時帶著目前的月份與篩選（沒有明確指定月份就不帶，新語言頁一樣是當月）
    request.lang_switch_query = urlencode({k: v for k, v in {
        "month": f"{year:04d}-{month:02d}" if "month" in request.GET else "",
        "view": view, "type": event_type, "sub": event_subtype,
    }.items() if v})

    is_current = (year, month) == (today.year, today.month)
    context = {
        "data": data,
        "month_title": fmt.month_title(year, month, lang),
        "weekdays": fmt.weekdays(lang),
        # 「活動名・報名截止」的分隔：中日文用全形・，其他語言用 ·
        "ms_sep": "・" if lang in ("zh", "ja") else " · ",
        "view": view,
        "event_type": event_type,
        "event_subtype": event_subtype,
        "subtype_filters": _subtype_filters(url, event_type, event_subtype),
        "prev_url": prev_url,
        "next_url": next_url,
        "today_url": "" if is_current else url(month=""),
        "grid_url": url(view="grid"),
        "list_url": url(view="list"),
        "type_filters": _type_filters(url, event_type),
        # canonical 只帶月份：版面與篩選是同一份內容的不同呈現
        "canonical": settings.SITE_URL + (base if is_current and "month" not in request.GET
                                          else f"{base}?month={year:04d}-{month:02d}"),
        "noindex": bool(view or event_type or event_subtype),
    }
    return render(request, "events/calendar.html", context)


def upcoming_view(request):
    """從今天起往後看，不限單月。範圍 ?months=6|12|24，預設 6。"""
    today = timezone.localdate()
    lang = request.lang
    try:
        months = int(request.GET.get("months", sel.UPCOMING_MONTHS[0]))
    except ValueError:
        months = sel.UPCOMING_MONTHS[0]
    if months not in sel.UPCOMING_MONTHS:
        months = sel.UPCOMING_MONTHS[0]
    event_type, event_subtype = _read_type(request)

    data = sel.upcoming_items(lang, today=today, months=months, event_type=event_type or None,
                              event_subtype=event_subtype or None)
    base = reverse("events:upcoming")

    def url(**overrides):
        params = {"months": months if months != sel.UPCOMING_MONTHS[0] else "", "type": event_type, "sub": event_subtype}
        params.update(overrides)
        query = urlencode({k: v for k, v in params.items() if v})
        return f"{base}?{query}" if query else base

    later = [m for m in sel.UPCOMING_MONTHS if m > months]
    _log_events_visit(request)
    request.lang_switch_query = urlencode({k: v for k, v in {
        "months": months if months != sel.UPCOMING_MONTHS[0] else "",
        "type": event_type, "sub": event_subtype,
    }.items() if v})
    context = {
        "data": data,
        "month_groups": [(fmt.month_title(y, m, lang), items) for y, m, items in data.months],
        "months": months,
        "event_type": event_type,
        "event_subtype": event_subtype,
        "type_filters": _type_filters(url, event_type),
        "subtype_filters": _subtype_filters(url, event_type, event_subtype),
        "more_url": url(months=later[0]) if later else "",
        "calendar_url": reverse("events:calendar"),
        "ms_sep": "・" if lang in ("zh", "ja") else " · ",
        "canonical": settings.SITE_URL + base,
        # 範圍與篩選只是同一份內容的不同切法
        "noindex": bool(event_type or event_subtype or months != sel.UPCOMING_MONTHS[0]),
    }
    return render(request, "events/upcoming.html", context)


def search_view(request):
    """關鍵字搜尋已發布活動（不限日期，已結束的排後面）。只用 GET ?q=，不寫 session。"""
    query = " ".join(request.GET.get("q", "").split())[:sel.SEARCH_MAX_LEN]
    too_short = bool(query) and len(query) < sel.SEARCH_MIN_LEN
    upcoming, past, truncated = ([], [], False) if (not query or too_short) else sel.search_items(query, request.lang)
    context = {
        "q": query,
        "too_short": too_short,
        "upcoming": upcoming,
        "past": past,
        "truncated": truncated,
        "max_results": sel.SEARCH_MAX_RESULTS,
        "calendar_url": reverse("events:calendar"),
        "ms_sep": "・" if request.lang in ("zh", "ja") else " · ",
        "canonical": settings.SITE_URL + reverse("events:search"),
        "noindex": True,
    }
    request.lang_switch_query = urlencode({"q": query}) if query else ""
    return render(request, "events/search.html", context)


def _parse_start(value, today):
    """'2027-03-15' → date。不合法或離今天超過 MAX_YEARS_AWAY 年就回今天。"""
    try:
        d = dt.date.fromisoformat(value or "")
    except ValueError:
        return today
    return d if abs(d.year - today.year) <= MAX_YEARS_AWAY else today


# 地圖圖釘的圖示（與 partials/type_icon.html 一致）；同一點混了多種大類時用中性的「mixed」
_PIN_ICONS = {
    "convention": "fa-regular fa-calendar-days", "contest": "fa-solid fa-trophy",
    "training": "fa-solid fa-book-open", "product": "fa-solid fa-box-open",
    "award": "fa-solid fa-award", "other": "fa-solid fa-ticket",
    "mixed": "fa-solid fa-layer-group",
}


def _pin_style(items):
    types = {i.event_type for i in items}
    t = types.pop() if len(types) == 1 else "mixed"
    return {"type": t, "icon": _PIN_ICONS.get(t, _PIN_ICONS["other"])}


def map_view(request):
    """地圖：從 start（預設今天）起 days（7/14/30，預設 30）天內的活動。"""
    import json

    today = timezone.localdate()
    lang = request.lang
    start = _parse_start(request.GET.get("start"), today)
    try:
        days = int(request.GET.get("days", sel.MAP_DEFAULT_DAYS))
    except ValueError:
        days = sel.MAP_DEFAULT_DAYS
    if days not in sel.MAP_DAYS:
        days = sel.MAP_DEFAULT_DAYS
    end = start + dt.timedelta(days=days - 1)
    event_type, event_subtype = _read_type(request)

    items = sel.range_items(start, end, lang, event_type=event_type or None,
                            event_subtype=event_subtype or None)
    points, unlocated = sel.map_points(items)
    base = reverse("events:map")
    start_param = start.isoformat() if start != today else ""
    days_param = days if days != sel.MAP_DEFAULT_DAYS else ""

    def url(**overrides):
        params = {"start": start_param, "days": days_param, "type": event_type, "sub": event_subtype}
        params.update(overrides)
        query = urlencode({k: v for k, v in params.items() if v})
        return f"{base}?{query}" if query else base

    def shifted(delta):
        d = start + dt.timedelta(days=delta)
        if abs(d.year - today.year) > MAX_YEARS_AWAY:
            return ""
        return url(start="" if d == today else d.isoformat())

    _log_events_visit(request)
    request.lang_switch_query = urlencode({k: v for k, v in {
        "start": start_param, "days": days_param, "type": event_type, "sub": event_subtype,
    }.items() if v})

    pin_types = [_pin_style(p["items"])["type"] for p in points]
    context = {
        "items": items,
        "points": points,
        # 圖例：只列這張地圖上實際出現的圖釘類型（依大類順序），再加「混合」與「約略位置」
        "legend_types": [t for t in sel.EVENT_TYPES if t in pin_types],
        "legend_mixed": "mixed" in pin_types,
        "legend_approx": any(p["approx"] for p in points),
        "legend_sample": next((t for t in pin_types if t != "mixed"), "other"),
        "unlocated": unlocated,
        "points_json": [
            {"id": p["id"], "lat": p["lat"], "lng": p["lng"], "approx": p["approx"], "n": len(p["items"]),
             **_pin_style(p["items"])}
            for p in points
        ],
        "start": start,
        "end": end,
        "range_text": fmt.range_text(start, end, lang),
        "days": days,
        "day_options": [(n, url(days=n if n != sel.MAP_DEFAULT_DAYS else "")) for n in sel.MAP_DAYS],
        "event_type": event_type,
        "event_subtype": event_subtype,
        "type_filters": _type_filters(url, event_type),
        "subtype_filters": _subtype_filters(url, event_type, event_subtype),
        "prev_url": shifted(-days),
        "next_url": shifted(days),
        "today_url": url(start="") if start != today else "",
        "calendar_url": reverse("events:calendar"),
        "ms_sep": "・" if lang in ("zh", "ja") else " · ",
        "style_url": settings.EVENTS_MAP_STYLE_URL,
        "canonical": settings.SITE_URL + base,
        "noindex": bool(request.GET),
    }
    return render(request, "events/map.html", context)


# 從哪一頁點進詳情頁，「回到…」就回哪一頁。只認這兩個 view，查詢參數也只留已知的幾個。
_BACK_VIEWS = {"events:calendar": "calendar", "events:upcoming": "upcoming", "events:map": "map"}
_BACK_KINDS = {kind: view_name for view_name, kind in _BACK_VIEWS.items()}
_BACK_PARAMS = ("month", "view", "type", "sub", "months", "start", "days")


def _clean_params(pairs):
    return [(k, v) for k, v in pairs if k in _BACK_PARAMS and len(v) <= 20]


def _back_link(request, anchor):
    """
    詳情頁的「回到…」連結：(網址, "calendar" | "upcoming", 參數清單, 是否為使用者實際來源)。

    靠瀏覽器帶的 Referer 還原使用者原本看的月份與篩選，不用在網址上加參數，
    所以不會多出一堆內容相同的詳情頁網址、也不用 cookie／session。
    唯一的例外是切換語言：切換後的 Referer 是上一個語言的詳情頁，已經看不出原本從哪來，
    所以語言選單的連結會帶 ?from=calendar|upcoming 加上同一組參數（見 lang_switch_query），
    這裡優先採用。canonical 只看路徑，帶參數的網址不會被當成另一頁。

    Referer 與 from 都不是可信輸入：Referer 必須是本站、語言前綴與目前頁面相同、而且解析得出是
    月曆或即將到來頁；參數只留白名單並重新編碼，路徑一律用目前語言重新組。
    任何一項不符（直接開連結、瀏覽器擋掉 Referer…）就退回該活動所在月份的月曆。
    """
    kind = request.GET.get("from")
    if kind in _BACK_KINDS:
        params = _clean_params(request.GET.items())
        path = reverse(_BACK_KINDS[kind])
        return (f"{path}?{urlencode(params)}" if params else path), kind, params, True

    referer = request.META.get("HTTP_REFERER", "")
    if referer and url_has_allowed_host_and_scheme(referer, allowed_hosts={request.get_host()},
                                                   require_https=request.is_secure()):
        parts = urlsplit(referer)
        try:
            view_name = resolve(parts.path).view_name
        except Resolver404:
            view_name = None
        if view_name in _BACK_VIEWS:
            params = _clean_params(parse_qsl(parts.query))
            path = reverse(view_name)            # 用目前語言重新組路徑，不直接沿用 Referer 的字串
            return (f"{path}?{urlencode(params)}" if params else path), _BACK_VIEWS[view_name], params, True

    url = reverse("events:calendar")
    if anchor:
        url += f"?month={anchor.year:04d}-{anchor.month:02d}"
    return url, "calendar", [], False


def event_detail(request, slug):
    pub = sel.live_publication(slug)
    if pub is None:
        raise Http404
    lang = request.lang
    c = pub.content or {}
    title, summary = sel.localized(c, lang)

    start = fmt.parse_iso_date(c.get("start_date"))
    end = fmt.parse_iso_date(c.get("end_date"))
    if pub.date_precision == "day":
        date_text = fmt.range_text(start, end, lang)
    else:
        date_text = fmt.period_text(start or end, pub.date_precision, lang)

    page_url = settings.SITE_URL + request.path
    image_url = settings.SITE_URL + settings.MEDIA_URL + c["image"] if c.get("image") else ""
    anchor = start or end
    back_url, back_kind, back_params, explicit_back = _back_link(request, anchor)
    # 切換語言後維持「回到哪一頁」：只有使用者確實從月曆／即將到來點進來時才帶（退回的預設值不用帶）
    request.lang_switch_query = urlencode([("from", back_kind), *back_params]) if explicit_back else ""

    from game.models import Entity
    entity_ids = [e["entity_id"] for e in c.get("entities", [])]
    entity_urls = {str(pk): w for pk, w in Entity.objects.filter(pk__in=entity_ids).exclude(website__isnull=True)
                   .exclude(website="").values_list("pk", "website")} if entity_ids else {}
    node = event_jsonld(pub, page_url, title, summary, image_url or None, entity_urls)
    context = {
        "pub": pub,
        "c": c,
        "title": title,
        "summary": summary,
        "date_text": date_text,
        "start_time": fmt.parse_iso_time(c.get("start_time")),
        "end_time": fmt.parse_iso_time(c.get("end_time")),
        "location": sel.location_text(c, lang),
        "image_url": image_url,
        "milestones": sel.detail_milestones(pub, lang, today=timezone.localdate()),
        "games": sel.detail_games(c),
        "entities": sel.detail_entities(c, entity_urls),
        "series_name": c.get("display", {}).get("series_name", ""),
        "type_key": f"events.type.{pub.event_type}",
        "subtype_key": f"events.subtype.{pub.event_subtype}" if pub.event_subtype else "",
        "status_key": f"events.status.{pub.schedule_status}",
        "show_status": pub.schedule_status in ("cancelled", "postponed", "tentative"),
        "back_url": back_url,
        "back_kind": back_kind,
        "jsonld_nodes": [node] if node else [],
    }
    return render(request, "events/event_detail.html", context)
