"""
活動審核發布。

Event 與子表（milestone、翻譯、遊戲、公司）是只在本機的草稿；對外公開的是
super admin 核准當下寫進 EventPublication / EventMilestonePublication 的快照。
這個模組是唯一會寫發布表的地方，作法比照 game/flowchart_review.py：
  - 送審／收回：events.change_event（staff）
  - 核准／退回／下架：events.review_event（super admin；superuser 天生具備）

規則：
  - 核准綁定內容雜湊：審核頁看到的版本若在送出前被改過，核准會被拒絕
  - 下架設 is_live=False，不刪列（delta sync 才傳得到 VPS）
  - 重新核准時，草稿已刪除的 milestone 對應的 EventMilestonePublication 改 is_live=False
  - 每個動作寫一筆 EventReview（只增不改，不同步）
"""

import hashlib
import json

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .models import (
    RESERVED_SLUGS, DatePrecision, EventEntity, EventGame, EventMilestonePublication,
    EventPublication, EventReview, MilestoneType, Event, is_milestone_only, subtype_error,
)

EDIT_PERM = "events.change_event"
REVIEW_PERM = "events.review_event"


class ReviewError(Exception):
    """審核動作因內容狀態不成立而失敗（不是權限問題）。訊息直接顯示給使用者。"""


def can_review(user) -> bool:
    return bool(user and user.is_active and user.has_perm(REVIEW_PERM))


def can_edit(user) -> bool:
    return bool(user and user.is_active and user.has_perm(EDIT_PERM))


# ─── 快照 ──────────────────────────────────────────

def _iso(v):
    return v.isoformat() if v is not None else None


def build_snapshot(event) -> dict:
    """
    把草稿（Event + 子表）組成可 JSON 化的快照。

    "display" 底下是給人看的名稱（遊戲名、公司名、系列名），不算進雜湊：
    別的表改名不該讓已發布的活動變成「有修改」。
    """
    translations = sorted(
        (
            {
                "language": t.language.language or str(t.language_id),
                "title": t.title,
                "summary": t.summary,
            }
            for t in event.translations.select_related("language")
        ),
        key=lambda d: d["language"],
    )
    milestones = sorted(
        (
            {
                "id": str(m.id),
                "milestone_type": m.milestone_type,
                "label": m.label,
                "date": _iso(m.date),
                "time": _iso(m.time),
                "date_precision": m.date_precision,
                "region": m.region.code if m.region_id else "",
                "sort_order": m.sort_order,
            }
            for m in event.milestones.select_related("region")
        ),
        key=lambda d: (d["date"], d["sort_order"], d["id"]),
    )
    game_links = list(event.game_links.select_related("game", "edition__game"))
    games = sorted(
        (
            {
                "game_id": str(l.game_id) if l.game_id else None,
                "edition_id": str(l.edition_id) if l.edition_id else None,
                "role": l.role,
                "note": l.note,
            }
            for l in game_links
        ),
        key=lambda d: (d["role"], d["game_id"] or "", d["edition_id"] or ""),
    )
    entity_links = list(event.entity_links.select_related("entity"))
    entities = sorted(
        ({"entity_id": str(l.entity_id), "role": l.role} for l in entity_links),
        key=lambda d: (d["role"], d["entity_id"]),
    )

    display = {
        "series_name": event.series.name if event.series_id else "",
        "series_slug": event.series.slug if event.series_id else "",
        "games": {str(l.game_id): l.game.canonical_name for l in game_links if l.game_id},
        "editions": {
            str(l.edition_id): {
                "name": l.edition.name or l.edition.game.canonical_name,
                "slug": l.edition.slug or "",
                "game_id": str(l.edition.game_id),
            }
            for l in game_links if l.edition_id
        },
        "entities": {str(l.entity_id): l.entity.name for l in entity_links},
    }

    return {
        "event_type": event.event_type,
        "event_subtype": event.event_subtype,
        "title": event.title,
        "summary": event.summary,
        "language": event.language.language if event.language_id else "",
        "slug": event.slug or "",
        "start_date": _iso(event.start_date),
        "end_date": _iso(event.end_date),
        "start_time": _iso(event.start_time),
        "end_time": _iso(event.end_time),
        "timezone": event.timezone,
        "date_precision": event.date_precision,
        "schedule_status": event.schedule_status,
        "importance": event.importance,
        "is_online": event.is_online,
        "venue": event.venue,
        "city": event.city,
        "country_code": event.country_code,
        "region": event.region.code if event.region_id else "",
        "latitude": str(event.latitude) if event.latitude is not None else None,
        "longitude": str(event.longitude) if event.longitude is not None else None,
        "url": event.url,
        "image": event.image.name if event.image else "",
        "series_id": str(event.series_id) if event.series_id else None,
        "translations": translations,
        "milestones": milestones,
        "games": games,
        "entities": entities,
        "display": display,
    }


def snapshot_hash(snapshot) -> str:
    core = {k: v for k, v in snapshot.items() if k != "display"}
    # event_subtype 是後來才加的欄位：留空時不算進雜湊，這樣在它出現之前就已發布的活動
    # 雜湊不變，不會全部變成「已發布・有修改」。填了子類才算內容有變。
    if not core.get("event_subtype"):
        core.pop("event_subtype", None)
    raw = json.dumps(core, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def refresh_content_hash(event) -> str:
    """
    重算草稿雜湊並存回 Event.content_hash。admin 存完 inline 之後、以及每個審核
    動作在鎖內都會呼叫，所以就算有人繞過 admin 改子表，審核時用的也是最新雜湊。
    用 queryset.update：不動 updated_at（Event 不同步，但避免無謂的「已修改」）。
    """
    digest = snapshot_hash(build_snapshot(event))
    if digest != event.content_hash:
        Event.objects.filter(pk=event.pk).update(content_hash=digest)
        event.content_hash = digest
    return digest


# ─── 狀態 ──────────────────────────────────────────

class State:
    DRAFT = "draft"                         # 從未上線（或已下架）且沒有待審
    PENDING = "pending"                     # 目前這一版已送審
    REJECTED = "rejected"                   # 目前這一版被退回
    LIVE = "live"                           # 草稿與公開版相同
    LIVE_WITH_CHANGES = "live_with_changes" # 已公開，但草稿有尚未核准的修改


STATE_LABELS = {
    State.DRAFT: "草稿",
    State.PENDING: "待審",
    State.REJECTED: "退回",
    State.LIVE: "已發布",
    State.LIVE_WITH_CHANGES: "已發布・有修改",
}


def get_publication(event):
    return EventPublication.objects.filter(pk=event.pk).first()


def latest_review(event):
    return event.reviews.order_by("-created_at").first()


def review_state(event, latest=None, pub=None) -> str:
    """以 event.content_hash 判斷；呼叫前若子表可能被改過，先 refresh_content_hash()。"""
    pub = pub if pub is not None else get_publication(event)
    if pub and pub.is_live and pub.content_hash == event.content_hash:
        return State.LIVE
    latest = latest if latest is not None else latest_review(event)
    if latest and latest.content_hash == event.content_hash:
        if latest.action == EventReview.Action.SUBMITTED:
            return State.PENDING
        if latest.action == EventReview.Action.REJECTED:
            return State.REJECTED
    if pub and pub.is_live:
        return State.LIVE_WITH_CHANGES
    return State.DRAFT


def annotate_review_state(queryset):
    """
    在 queryset 上加 _latest_action / _latest_hash / _pub_live / _pub_hash，
    供列表篩選與待審計數用 SQL 判斷狀態（判準與 review_state() 一致）。
    EventPublication 與 Event 之間沒有 FK，所以用 Subquery 以 pk 對上。

    一律 Coalesce 成非 NULL：沒有公開版／審核紀錄時 Subquery 是 NULL，SQL 三值邏輯下
    exclude(NOT (NULL AND ...)) 會把那一列一起排除掉，待審的活動就消失了。
    """
    from django.db.models import BooleanField, CharField, OuterRef, Subquery, Value
    from django.db.models.functions import Coalesce

    latest = EventReview.objects.filter(event=OuterRef("pk")).order_by("-created_at")
    pub = EventPublication.objects.filter(pk=OuterRef("pk"))
    empty = Value("", output_field=CharField())
    return queryset.annotate(
        _latest_action=Coalesce(Subquery(latest.values("action")[:1]), empty),
        _latest_hash=Coalesce(Subquery(latest.values("content_hash")[:1]), empty),
        _pub_live=Coalesce(Subquery(pub.values("is_live")[:1]), Value(False, output_field=BooleanField())),
        _pub_hash=Coalesce(Subquery(pub.values("content_hash")[:1]), empty),
    )


def filter_by_state(queryset, state):
    from django.db.models import F, Q

    qs = annotate_review_state(queryset)
    live = Q(_pub_live=True)
    live_same = live & Q(_pub_hash=F("content_hash"))
    latest_is_current = Q(_latest_hash=F("content_hash"))
    submitted = latest_is_current & Q(_latest_action=EventReview.Action.SUBMITTED)
    rejected = latest_is_current & Q(_latest_action=EventReview.Action.REJECTED)

    if state == State.LIVE:
        return qs.filter(live_same)
    qs = qs.exclude(live_same)
    if state == State.PENDING:
        return qs.filter(submitted)
    if state == State.REJECTED:
        return qs.filter(rejected)
    qs = qs.exclude(submitted).exclude(rejected)
    if state == State.LIVE_WITH_CHANGES:
        return qs.filter(live)
    if state == State.DRAFT:
        return qs.exclude(live)
    return queryset


def pending_review_queryset():
    """目前待審的活動（後台首頁待辦色塊用）。"""
    return filter_by_state(Event.objects.all(), State.PENDING)


# ─── 動作 ──────────────────────────────────────────

def _locked(event):
    """鎖住這筆活動、重新讀一次並重算雜湊，避免和 admin 存檔交錯。"""
    event = Event.objects.select_for_update().get(pk=event.pk)
    refresh_content_hash(event)
    return event


def _log(event, action, actor, comment="", content=None):
    return EventReview.objects.create(
        event=event,
        action=action,
        content_hash=event.content_hash,
        content=content,
        comment=comment,
        actor=actor,
        last_editor_id=event.content_edited_by_id,
    )


def _check_expected(event, expected_hash):
    if not expected_hash or expected_hash != event.content_hash:
        raise ReviewError("活動在你檢視之後被修改過，請重新載入審核頁確認最新內容後再操作。")


def validate_for_publish(event) -> list:
    """發布前的內容檢查，回傳問題清單（空清單＝可發布）。"""
    problems = []
    if not (event.title or "").strip():
        problems.append("沒有標題。")
    subtype_problem = subtype_error(event.event_type, event.event_subtype)
    if subtype_problem:
        problems.append(subtype_problem)
    if not event.slug:
        problems.append("沒有 slug。")
    elif event.slug in RESERVED_SLUGS:
        problems.append(f"slug「{event.slug}」是系統保留的網址，請改一個。")
    elif EventPublication.objects.filter(slug=event.slug).exclude(pk=event.pk).exists():
        problems.append(f"slug「{event.slug}」已被另一筆活動的公開版使用，請改 slug 或先重新核准那一筆。")
    if event.start_date and event.end_date and event.end_date < event.start_date:
        problems.append("結束日早於開始日。")
    if not event.start_date and not event.end_date and not event.milestones.exists():
        problems.append("沒有開始日、結束日，也沒有任何子日期：月曆上不會出現在任何一天。請至少填一個日期。")
    for link in event.game_links.all():
        if not link.game_id and not link.edition_id:
            problems.append("有一筆相關遊戲沒有指定遊戲或版本。")
            break
    return problems


def publish_warnings(event) -> list:
    """不會擋下核准、但審核者應該知道的事。"""
    warnings = []
    if not is_milestone_only(event.event_type):
        return warnings
    milestone_dates = {m.date for m in event.milestones.all()}
    if not milestone_dates:
        warnings.append(
            "展會以外的活動，在月曆上預設只標出子日期（報名截止、作品提交、頒獎日、發售日等）。"
            "目前沒有任何子日期，所以會退回顯示整段期間；請填入重點日子，月曆才會只標出那幾天。"
        )
        return warnings
    # 有子日期時月曆不畫整段期間，所以開始日／結束日本身若沒有對應的子日期，那一天就不會出現。
    # 日期精度不是「日」的，開始日只是期間的第一天，不需要對應。
    if event.date_precision == DatePrecision.DAY:
        missing = sorted({d for d in (event.start_date, event.end_date) if d and d not in milestone_dates})
        if missing:
            days = "、".join(d.isoformat() for d in missing)
            warnings.append(
                f"活動的{'開始日／結束日' if len(missing) > 1 else '開始日或結束日'} {days} 沒有對應的子日期：這類活動在月曆上只標子日期，"
                "所以這一天不會出現。請把它也加一筆子日期（例如開放報名、頒獎日、發售），"
                "或確認不顯示這一天是你要的。"
            )
    return warnings


def submit(event, user, comment=""):
    if not can_edit(user):
        raise PermissionDenied("沒有編輯活動的權限")
    with transaction.atomic():
        event = _locked(event)
        pub = get_publication(event)
        if pub and pub.is_live and pub.content_hash == event.content_hash:
            raise ReviewError("目前內容與公開版相同，不需要送審。")
        if review_state(event, pub=pub) == State.PENDING:
            raise ReviewError("這一版已經在待審中。")
        return _log(event, EventReview.Action.SUBMITTED, user, comment)


def withdraw(event, user, comment=""):
    """staff 收回送審。只有「目前這一版正在待審」時才成立。"""
    if not can_edit(user):
        raise PermissionDenied("沒有編輯活動的權限")
    with transaction.atomic():
        event = _locked(event)
        if review_state(event) != State.PENDING:
            raise ReviewError("這筆活動目前沒有待審的送審，可能已被審核或已收回。")
        return _log(event, EventReview.Action.WITHDRAWN, user, comment)


def _game_ids(snapshot) -> list:
    ids = {g["game_id"] for g in snapshot["games"] if g["game_id"]}
    ids |= {e["game_id"] for e in snapshot["display"]["editions"].values()}
    return sorted(ids)


def approve(event, reviewer, expected_hash, comment=""):
    if not can_review(reviewer):
        raise PermissionDenied("沒有審核活動的權限")
    with transaction.atomic():
        event = _locked(event)
        _check_expected(event, expected_hash)
        problems = validate_for_publish(event)
        if problems:
            raise ReviewError("無法發布：" + " ".join(problems))

        snapshot = build_snapshot(event)
        now = timezone.now()
        pub, _ = EventPublication.objects.update_or_create(
            pk=event.pk,
            defaults=dict(
                content=snapshot,
                content_hash=event.content_hash,
                event_type=event.event_type,
                event_subtype=event.event_subtype,
                slug=event.slug,
                start_date=event.start_date,
                end_date=event.end_date,
                date_precision=event.date_precision,
                schedule_status=event.schedule_status,
                importance=event.importance,
                country_code=event.country_code,
                is_online=event.is_online,
                series_slug=snapshot["display"]["series_slug"],
                game_ids=_game_ids(snapshot),
                is_live=True,
                approved_by_name=reviewer.get_username(),
                approved_at=now,
            ),
        )

        live_ids = []
        for m in snapshot["milestones"]:
            EventMilestonePublication.objects.update_or_create(
                pk=m["id"],
                defaults=dict(
                    publication=pub,
                    milestone_type=m["milestone_type"],
                    label=m["label"],
                    date=m["date"],
                    time=m["time"],
                    date_precision=m["date_precision"],
                    region_code=m["region"],
                    is_live=True,
                ),
            )
            live_ids.append(m["id"])
        # 草稿裡刪掉的 milestone：不刪列，改 is_live=False（delta sync 才傳得到 VPS）。
        # 逐筆 save 而非 queryset.update：update 不會動 auto_now 的 updated_at。
        for gone in pub.milestones.filter(is_live=True).exclude(pk__in=live_ids):
            gone.is_live = False
            gone.save(update_fields=["is_live", "updated_at"])

        return _log(event, EventReview.Action.APPROVED, reviewer, comment, snapshot)


def reject(event, reviewer, expected_hash, comment=""):
    if not can_review(reviewer):
        raise PermissionDenied("沒有審核活動的權限")
    with transaction.atomic():
        event = _locked(event)
        _check_expected(event, expected_hash)
        return _log(event, EventReview.Action.REJECTED, reviewer, comment, build_snapshot(event))


def unpublish(event, reviewer, comment=""):
    if not can_review(reviewer):
        raise PermissionDenied("沒有審核活動的權限")
    with transaction.atomic():
        event = _locked(event)
        pub = get_publication(event)
        if not pub or not pub.is_live:
            raise ReviewError("這筆活動目前沒有公開。")
        pub.is_live = False
        pub.save(update_fields=["is_live", "updated_at"])
        return _log(event, EventReview.Action.UNPUBLISHED, reviewer, comment)


# ─── 審核頁用的差異 ─────────────────────────────────

SCALAR_FIELDS = [
    ("event_type", "大類"), ("event_subtype", "子類"), ("title", "標題"), ("summary", "簡介"), ("language", "原文語言"),
    ("slug", "Slug"), ("start_date", "開始日"), ("end_date", "結束日"),
    ("start_time", "開始時間"), ("end_time", "結束時間"), ("timezone", "時區"),
    ("date_precision", "日期精度"), ("schedule_status", "活動狀態"), ("importance", "重要度"),
    ("is_online", "線上"), ("venue", "場館"), ("city", "城市"), ("country_code", "國家"),
    ("region", "地區"), ("latitude", "緯度"), ("longitude", "經度"),
    ("url", "網址"), ("image", "圖片"),
]

_MILESTONE_LABELS = dict(MilestoneType.choices)
_PRECISION_LABELS = dict(DatePrecision.choices)
_GAME_ROLE_LABELS = dict(EventGame.Role.choices)
_ENTITY_ROLE_LABELS = dict(EventEntity.Role.choices)


def _fmt_scalar(snapshot, key):
    if not snapshot:
        return ""
    if key == "series":
        return snapshot["display"]["series_name"]
    v = snapshot.get(key)
    if v is None or v == "":
        return ""
    return str(v)


def _lines(snapshot, section):
    if not snapshot:
        return []
    d = snapshot["display"]
    out = []
    for item in snapshot[section]:
        if section == "translations":
            out.append(f"[{item['language']}] {item['title']} — {item['summary']}")
        elif section == "milestones":
            when = item["date"] + (f" {item['time']}" if item["time"] else "")
            if item["date_precision"] != DatePrecision.DAY:
                when += f"（精度：{_PRECISION_LABELS.get(item['date_precision'])}）"
            text = f"{when} {_MILESTONE_LABELS.get(item['milestone_type'], item['milestone_type'])}"
            if item["label"]:
                text += f" / {item['label']}"
            if item["region"]:
                text += f" [{item['region']}]"
            out.append(text)
        elif section == "games":
            if item["edition_id"]:
                name = d["editions"].get(item["edition_id"], {}).get("name", item["edition_id"])
            else:
                name = d["games"].get(item["game_id"], item["game_id"])
            text = f"{_GAME_ROLE_LABELS.get(item['role'], item['role'])}：{name}"
            if item["note"]:
                text += f" — {item['note']}"
            out.append(text)
        elif section == "entities":
            name = d["entities"].get(item["entity_id"], item["entity_id"])
            out.append(f"{_ENTITY_ROLE_LABELS.get(item['role'], item['role'])}：{name}")
    return out


SECTIONS = [
    ("milestones", "子日期"), ("translations", "翻譯"),
    ("games", "相關遊戲"), ("entities", "相關公司"),
]


def snapshot_diff(live, draft):
    """
    審核頁用：欄位逐一並排（live 可為 None＝首次發布），子表以「一行一筆」比對新增／刪除。
    回傳 {"fields": [(label, live, draft, changed)], "sections": [(label, added, removed, unchanged)]}
    """
    fields = []
    for key, label in [*SCALAR_FIELDS[:1], ("series", "系列"), *SCALAR_FIELDS[1:]]:
        old, new = _fmt_scalar(live, key), _fmt_scalar(draft, key)
        fields.append((label, old, new, live is not None and old != new))
    sections = []
    for key, label in SECTIONS:
        old, new = _lines(live, key), _lines(draft, key)
        old_set, new_set = set(old), set(new)
        sections.append((
            label,
            [t for t in new if t not in old_set],
            [t for t in old if t not in new_set],
            [t for t in new if t in old_set],
        ))
    return {"fields": fields, "sections": sections}
