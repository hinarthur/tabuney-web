"""
活動的網頁路由（給人看的 HTML），掛在 i18n_patterns 底下。

`<str:slug>` 不能寫成 `<slug:slug>`：內建 slug converter 只吃 ASCII，中日文 slug 會 404。
"""

from django.urls import path

from . import views

app_name = "events"

urlpatterns = [
    path("events/", views.calendar_view, name="calendar"),
    # 固定路由要排在 <str:slug> 前面，否則會被當成一個活動的 slug（models.RESERVED_SLUGS 擋掉同名活動）
    path("events/upcoming/", views.upcoming_view, name="upcoming"),
    path("events/map/", views.map_view, name="map"),
    path("events/search/", views.search_view, name="search"),
    path("events/<str:slug>/", views.event_detail, name="detail"),
]
