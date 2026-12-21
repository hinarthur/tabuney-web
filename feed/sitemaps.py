from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from feed.models import Work


class WorkSitemap(Sitemap):
    """Feed 文章頁。文章是每天進的，changefreq 用 daily。"""

    # 站台一律走 HTTPS。不指定的話 sitemap 會沿用請求的 scheme，
    # 一旦反向代理的 header 沒設好就會產出 http:// 的網址。
    protocol = "https"

    changefreq = "daily"
    priority = 0.5
    limit = 2000
    # 只提交英文網址：文章內文是 RSS 原文，各語言版內容完全相同，
    # Google 會把 /fr/ /de/ ... 歸併到英文版（Search Console 的「Google 選了不同 canonical」）。
    # i18n=False 時不展開 queryset，所以 .only() 與 limit 仍是讓每頁輕量的關鍵。
    i18n = False

    def items(self):
        # 不取 content（整篇文章 HTML），否則每次都把整張表的全文載進 worker。
        return Work.objects.only("id", "publishdate").order_by("-publishdate", "id")

    def lastmod(self, obj):
        return obj.publishdate

    def location(self, obj):
        # i18n=False 不會切語言，reverse 拿到的就是無前綴的英文網址。
        return reverse("feed:detail", kwargs={"pk": obj.pk})
