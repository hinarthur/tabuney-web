from django.urls import reverse
from django.http import HttpResponseRedirect

class SubdomainMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().split(':')[0]  # 去掉端口號，只取域名部分
        if host == 'tablejourney.tabuney.local':
            # 如果是子域名，重新導向到 tablejourney 路徑
            if not request.path.startswith('/tablejourney/'):
                return HttpResponseRedirect('/tablejourney' + request.path)
        return self.get_response(request)


def _rss_mb():
    """目前程序的常駐記憶體（MB）；非 Linux（沒有 /proc）回 None。"""
    try:
        with open('/proc/self/status') as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


class MemoryWatchMiddleware:
    """
    單一請求讓 worker 記憶體漲超過 MEMWATCH_MB（預設 50MB）時記一筆 warning，
    用來找出是哪個 URL 把 VPS 吃爆（看 `docker logs django_app 2>&1 | grep memwatch`，
    log 走 stderr，沒有 2>&1 的話 grep 會漏掉）。
    只量測、不改變任何行為；讀 /proc 一次約數十微秒。
    """

    def __init__(self, get_response):
        import logging
        import os

        self.get_response = get_response
        self.threshold = int(os.getenv('MEMWATCH_MB', 50))
        self.logger = logging.getLogger('memwatch')
        # 每個 worker 第一個請求會首次載入模板與模組（實測 +90MB），不是問題，不記
        self.warmed_up = False

    def __call__(self, request):
        before = _rss_mb()
        response = self.get_response(request)
        if not self.warmed_up:
            self.warmed_up = True
        elif before is not None:
            after = _rss_mb()
            if after is not None and after - before >= self.threshold:
                self.logger.warning(
                    'memwatch +%dMB (%d→%dMB) %s %s',
                    after - before, before, after, request.method, request.get_full_path(),
                )
        return response


class ContentSecurityPolicyMiddleware:
    """送出 Content-Security-Policy header（基礎版，只含不會擋到現有功能的指令）。

    刻意不設 script-src / style-src / img-src / connect-src：站上大量使用 inline
    script、onclick、Google Fonts / GSI / CDN，貿然加會直接弄壞頁面。要往嚴格走，
    先改用 settings.CSP_REPORT_ONLY_POLICY 觀察一陣子再收斂（見下）。

    也刻意不設 form-action：Chrome 會把它套用到表單送出後的轉址目標，allauth 的
    Google 登入是 POST 後 302 到 accounts.google.com，會被擋。

    - frame-ancestors：不讓別人把本站嵌進 iframe（與 XFrameOptionsMiddleware 一致，
      這是 CSP 版本，新瀏覽器以它為準）。
    - base-uri：擋掉注入 <base> 改寫相對網址。
    - object-src 'none'：不允許 <object>/<embed>/<applet>。
    """

    def __init__(self, get_response):
        from django.conf import settings
        self.get_response = get_response
        self.policy = getattr(settings, 'CSP_POLICY', '')
        self.report_only = getattr(settings, 'CSP_REPORT_ONLY_POLICY', '')

    def __call__(self, request):
        response = self.get_response(request)
        if self.policy and 'Content-Security-Policy' not in response:
            response['Content-Security-Policy'] = self.policy
        if self.report_only and 'Content-Security-Policy-Report-Only' not in response:
            response['Content-Security-Policy-Report-Only'] = self.report_only
        return response
