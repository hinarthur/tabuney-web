"""
活動詳情頁的 schema.org Event 節點。

Google 對 Event 的硬性要求是 name、startDate、location；缺任何一個，整個節點會被判
無效、在 Search Console 留下錯誤。所以沒有開始日、日期精度不到「日」、或沒有地點
（也不是線上）時，乾脆不輸出，比輸出一個無效節點好。
"""

from .models import DatePrecision

_STATUS = {
    "scheduled": "https://schema.org/EventScheduled",
    "tentative": "https://schema.org/EventScheduled",
    "postponed": "https://schema.org/EventPostponed",
    "cancelled": "https://schema.org/EventCancelled",
}


def _dt(date_iso, time_iso):
    if not date_iso:
        return None
    return f"{date_iso}T{time_iso}" if time_iso else date_iso


def event_jsonld(pub, page_url, title, summary, image_url=None, entity_urls=None):
    c = pub.content or {}
    if not c.get("start_date") or pub.date_precision != DatePrecision.DAY:
        return None

    if pub.is_online:
        location = {"@type": "VirtualLocation", "url": c.get("url") or page_url}
        mode = "https://schema.org/OnlineEventAttendanceMode"
    elif c.get("venue") or c.get("city"):
        address = {"@type": "PostalAddress"}
        if c.get("city"):
            address["addressLocality"] = c["city"]
        if c.get("country_code"):
            address["addressCountry"] = c["country_code"].strip().upper()  # schema.org 用 ISO 代碼，不用全名
        location = {"@type": "Place", "name": c.get("venue") or c.get("city"), "address": address}
        mode = "https://schema.org/OfflineEventAttendanceMode"
    else:
        return None

    node = {
        "@type": "Event",
        "@id": f"{page_url}#event",
        "name": title,
        "url": page_url,
        "startDate": _dt(c.get("start_date"), c.get("start_time")),
        "eventStatus": _STATUS.get(pub.schedule_status, _STATUS["scheduled"]),
        "eventAttendanceMode": mode,
        "location": location,
    }
    end = _dt(c.get("end_date"), c.get("end_time"))
    if not end:
        # 中間休館的展會：結束日留空、每個開放日各寫一筆子日期。Google 要有結束日才知道這是跨多天，
        # 所以取最後一個開放日。
        open_days = [m["date"] for m in c.get("milestones", [])
                     if m.get("milestone_type") == "open_day" and m.get("date") and m["date"] > c["start_date"]]
        if open_days:
            end = max(open_days)
    if end:
        node["endDate"] = end
    if summary:
        node["description"] = summary
    if image_url:
        node["image"] = [image_url]

    names = c.get("display", {}).get("entities", {})
    urls = entity_urls or {}
    organizers = []
    for e in c.get("entities", []):
        name = names.get(e.get("entity_id"))
        if e.get("role") == "organizer" and name:
            org = {"@type": "Organization", "name": name}
            url = urls.get(str(e["entity_id"]))
            if url:  # Google 建議欄位：主辦者自己的網站（不是活動頁）
                org["url"] = url
            organizers.append(org)
    if organizers:
        node["organizer"] = organizers
    return node
