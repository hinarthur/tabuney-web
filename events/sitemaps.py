from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from .models import EventPublication


class EventSitemap(Sitemap):
    """
    已發布活動的詳情頁 × 每種語言。

    只收 is_live 的發布快照（草稿與已下架的不收）。月曆頁與即將到來頁是固定頁面，
    放在 home.sitemaps.StaticViewSitemap。

    i18n 會把 queryset 展開成 list，所以只取 location / lastmod 用到的欄位。
    """

    protocol = "https"
    changefreq = "weekly"
    priority = 0.6
    limit = 2000
    i18n = True
    alternates = True
    x_default = True

    def items(self):
        return (
            EventPublication.objects.live()
            .exclude(slug__isnull=True).exclude(slug="")
            .only("id", "slug", "updated_at")
            .order_by("id")
        )

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return reverse("events:detail", kwargs={"slug": obj.slug})
