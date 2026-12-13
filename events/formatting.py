"""
月曆與詳情頁的日期文字。

刻意自己寫而不用 Django 的 date filter：站上的 zh 不是 Django 的 locale（它要 zh-hans），
落不到中文格式；各語言的寫法也就幾種，直接列出來比較可預期。
"""

import datetime as dt

MONTHS = {
    "en": ["January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November", "December"],
    "de": ["Januar", "Februar", "März", "April", "Mai", "Juni",
           "Juli", "August", "September", "Oktober", "November", "Dezember"],
    "fr": ["janvier", "février", "mars", "avril", "mai", "juin",
           "juillet", "août", "septembre", "octobre", "novembre", "décembre"],
    "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio",
           "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"],
}
MONTHS_SHORT = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
}

# 週一開始
WEEKDAYS = {
    "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "zh": ["一", "二", "三", "四", "五", "六", "日"],
    "ja": ["月", "火", "水", "木", "金", "土", "日"],
    "de": ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"],
    "fr": ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"],
    "es": ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"],
}

_CJK = ("zh", "ja")


def _lang(lang):
    return lang if lang in WEEKDAYS else "en"


def weekdays(lang):
    return WEEKDAYS[_lang(lang)]


def month_title(year, month, lang):
    lang = _lang(lang)
    if lang in _CJK:
        return f"{year}年{month}月"
    name = MONTHS[lang][month - 1]
    if lang == "es":
        return f"{name} de {year}"
    return f"{name} {year}"


def day_text(d, lang, with_year=True):
    """單日。"""
    lang = _lang(lang)
    if lang in _CJK:
        return f"{d.year}年{d.month}月{d.day}日" if with_year else f"{d.month}月{d.day}日"
    if lang == "en":
        s = f"{MONTHS_SHORT['en'][d.month - 1]} {d.day}"
        return f"{s}, {d.year}" if with_year else s
    name = MONTHS[lang][d.month - 1]
    if lang == "de":
        s = f"{d.day}. {name}"
    elif lang == "es":
        s = f"{d.day} de {name}"
    else:  # fr
        s = f"{d.day} {name}"
    if not with_year:
        return s
    return f"{s} de {d.year}" if lang == "es" else f"{s} {d.year}"


def range_text(start, end, lang):
    """日期區間；任一端可為 None（只知道開始或只知道結束）。"""
    if start and end and end != start:
        same_year = start.year == end.year
        if _lang(lang) in _CJK:
            # 中日文年份習慣放最前面：2027年1月15日 – 17日／2027年1月15日 – 2月2日
            if not same_year:
                return f"{day_text(start, lang)} – {day_text(end, lang)}"
            if start.month == end.month:
                return f"{day_text(start, lang)} – {end.day}日"
            return f"{day_text(start, lang)} – {day_text(end, lang, with_year=False)}"
        return f"{day_text(start, lang, with_year=not same_year)} – {day_text(end, lang)}"
    d = start or end
    return day_text(d, lang) if d else ""


def period_text(anchor, precision, lang):
    """日期精度不到「日」時的顯示：2027年3月／2027 Q1／2027。anchor 是該期間第一天。"""
    lang = _lang(lang)
    if anchor is None:
        return ""
    if precision == "month":
        return month_title(anchor.year, anchor.month, lang)
    if precision == "quarter":
        q = (anchor.month - 1) // 3 + 1
        return f"{anchor.year}年 Q{q}" if lang in _CJK else f"Q{q} {anchor.year}"
    if precision == "year":
        return f"{anchor.year}年" if lang in _CJK else str(anchor.year)
    return day_text(anchor, lang)


def period_months(anchor, precision):
    """日期精度涵蓋的 (year, month) 清單：month→1 個月、quarter→3 個月、year→12 個月。"""
    if anchor is None:
        return []
    if precision == "year":
        return [(anchor.year, m) for m in range(1, 13)]
    first = anchor.month
    if precision == "quarter":
        first = (anchor.month - 1) // 3 * 3 + 1
        return [(anchor.year, m) for m in range(first, first + 3)]
    return [(anchor.year, anchor.month)]


def parse_iso_date(value):
    return dt.date.fromisoformat(value) if value else None


def parse_iso_time(value):
    return dt.time.fromisoformat(value) if value else None
