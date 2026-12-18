"""
Edition 的 SEO 網址 slug 產生邏輯。

slug 形式為 `<遊戲名>[-<語言碼>]-<發行年>`，例如 `catan-2019`、`catan-zh-2019`，
只含英數與連字號（細節見 build_edition_slug_base）。

刻意的設計決定：撞名時先加 Edition 名稱，仍撞才用 UUID 前綴，而不是 `-2`/`-3` 計數器 — 本地與 VPS 是兩個獨立資料庫，
插入順序不同，計數器會讓同一個 edition 在兩邊算出不同 slug。
UUID 前綴是該列的純函數，兩邊必然一致。
"""

from django.utils.text import slugify

# ASCII 結果短於這個長度就視為「被砍太兇」，換下一個來源。
# 例如「島 A」的 ASCII 結果是 "a"，顯然不該拿來當網址。
_MIN_ASCII_LEN = 3


def slugify_title(raw: str) -> str:
    """
    優先產出 ASCII slug，必要時才保留 unicode。

    拉丁變音符號（café、fürstenfeld）轉成 ASCII 比較乾淨 —— unicode slug 在
    連結裡會變成 caf%C3%A9-... 這種樣子。但中日文標題經 ASCII slugify 會變成
    空字串，那種情況就必須保留 unicode。
    """
    raw = (raw or "").strip()
    ascii_slug = slugify(raw)
    if len(ascii_slug) >= _MIN_ASCII_LEN:
        return ascii_slug

    unicode_slug = slugify(raw, allow_unicode=True)
    if len(unicode_slug) > len(ascii_slug):
        return unicode_slug
    return ascii_slug


def build_edition_slug_base(edition) -> str:
    """
    算出 slug 的基底（未處理唯一性）。形式：`<遊戲名>[-<語言碼>]-<發行年>`，只含英數與連字號。

    一律以 Game 名為基底，而不是 Edition.name —— 後者常是 "Deluxe Edition"、在地語言標題
    之類，拿來當網址既無辨識度又會讓不同遊戲的 slug 長得一樣。非英文版本加語言碼
    （如 `-zh`、`-de`）以區分同一款遊戲的各語言版。
    Game 名轉 ASCII 後太短（例如純中日文名）時，退而用 Edition.name 的 ASCII 結果，
    再不行就用固定字樣，不會產生 unicode slug。
    """
    game_name = ""
    if edition.game_id:
        game_name = (edition.game.canonical_name or "").strip()

    base = ""
    for raw in (game_name, (edition.name or "").strip()):
        candidate = slugify(raw)
        if len(candidate) >= _MIN_ASCII_LEN:
            base = candidate
            break
    base = base or "edition"

    lang = ""
    tribe = getattr(edition, "language", None) if edition.language_id else None
    if tribe is not None and tribe.language:
        lang = slugify(tribe.language)
    if lang and lang != "en":
        base = f"{base}-{lang}"

    if edition.release_year:
        base = f"{base}-{edition.release_year}"
    return base[:200]


def build_unique_edition_slug(edition) -> str:
    """算出一個在 Edition.slug 與 EditionSlugAlias.slug 之間都唯一的 slug。"""
    from game.models import Edition, EditionSlugAlias

    base = build_edition_slug_base(edition)

    def taken(candidate):
        if Edition.objects.filter(slug=candidate).exclude(pk=edition.pk).exists():
            return True
        return EditionSlugAlias.objects.filter(slug=candidate).exclude(
            edition_id=edition.pk
        ).exists()

    if not taken(base):
        return base

    # 撞名：先加 Edition 名稱（只取英數部分；純中日文名稱沒有英數就跳過）
    name_part = slugify((edition.name or "").strip())
    if name_part:
        candidate = f"{base}-{name_part}"[:220]
        if not taken(candidate):
            return candidate

    candidate = f"{base}-{str(edition.pk)[:6]}"[:220]
    if not taken(candidate):
        return candidate

    return f"{base}-{edition.pk}"[:220]
