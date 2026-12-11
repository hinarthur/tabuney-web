from django.core.management.base import BaseCommand

from events.ui_strings import STRINGS
from translation.models import Translation, Tribe


class Command(BaseCommand):
    help = "把活動頁（events.*）的 UI 文案寫進 Translation 表。只補缺的 key，不覆蓋已被編輯的值。"

    def handle(self, *args, **opts):
        tribes = {t.language: t for t in Tribe.objects.exclude(language__isnull=True)}
        created = 0
        missing = set()
        for key, values in STRINGS.items():
            for lang, value in values.items():
                tribe = tribes.get(lang)
                if tribe is None:
                    missing.add(lang)
                    continue
                _, new = Translation.objects.get_or_create(tribe=tribe, key=key, defaults={"value": value})
                created += new
        for lang in sorted(missing):
            self.stderr.write(f"略過 {lang}：找不到對應的 Tribe")
        self.stdout.write(self.style.SUCCESS(f"新增 {created} 筆"))
