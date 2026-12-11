"""
產生 events/country_names.py：ISO-3166 國家代碼 → 站上 6 種語言的國家名稱。

只在本機跑：PyICU 只在 requirements.dev.txt（VPS 的精簡集沒有，它還要系統 ICU 函式庫）。
產生的檔案是純 Python dict，VPS 執行時只查表，不需要 PyICU。
ICU 升級或想更新名稱時重跑一次即可。
"""

import pprint
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

# 站上語言 → ICU locale。站上的 zh 是繁體。
ICU_LOCALES = {"en": "en", "zh": "zh_Hant", "ja": "ja", "de": "de", "fr": "fr", "es": "es"}

OUTPUT = Path(__file__).resolve().parents[2] / "country_names.py"


class Command(BaseCommand):
    help = "用 PyICU 產生 events/country_names.py（國家代碼 → 各語言名稱）。只在本機跑。"

    def handle(self, *args, **opts):
        try:
            import icu
        except ImportError:
            raise CommandError("需要 PyICU（只在 requirements.dev.txt），請在本機容器執行。")

        site_langs = [code for code, _ in settings.LANGUAGES]
        missing = set(site_langs) - set(ICU_LOCALES)
        if missing:
            raise CommandError(f"ICU_LOCALES 缺少語言：{sorted(missing)}")

        codes = sorted(c for c in icu.Locale.getISOCountries() if len(c) == 2)
        table = {}
        for cc in codes:
            region = icu.Locale("", cc)
            names = {lang: region.getDisplayCountry(icu.Locale(ICU_LOCALES[lang])) for lang in site_langs}
            # ICU 沒有名稱時會回代碼本身，這種就不收
            if names["en"] and names["en"] != cc:
                table[cc] = names

        header = (
            '"""\n'
            "ISO-3166 國家代碼 → 站上各語言的國家名稱。\n\n"
            "由 `python manage.py build_country_names` 用 PyICU 產生，不要手改；\n"
            "要調整名稱請改產生器或重跑。VPS 只查這張表，不需要 PyICU。\n"
            '"""\n\n'
        )
        body = "COUNTRY_NAMES = " + pprint.pformat(table, width=120, sort_dicts=True) + "\n"
        OUTPUT.write_text(header + body, encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"寫入 {len(table)} 個國家到 {OUTPUT}"))
