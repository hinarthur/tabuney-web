import os
import re

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from game.models import FlowchartPublication, RulebookFlowchart

# 流程圖編輯器的「Cover」按鈕會把縮圖的完整網址寫進節點 data.imageUrl（不是動態引用
# Edition），縮圖轉成 WebP 後這些網址就指向已不存在的舊檔。
URL_RE = re.compile(r'(edition_thumbnails/[^"\\\s?#]+?)\.(jpe?g|png|gif|bmp)(?![A-Za-z0-9])', re.IGNORECASE)

# (model, 要處理的 JSON 欄位)
TARGETS = [
    (RulebookFlowchart, ['react_flow_json', 'adjusted_json', 'intermediate_json']),
    (FlowchartPublication, ['content']),
]


def _webp_exists(stem):
    return os.path.exists(os.path.join(settings.MEDIA_ROOT, stem + '.webp'))


def rewrite(value, stats):
    """遞迴改寫 JSON 內所有字串；只有「對應的 .webp 確實存在」才改。"""
    if isinstance(value, str):
        def sub(m):
            stem = m.group(1)
            if _webp_exists(stem):
                stats['replaced'] += 1
                return stem + '.webp'
            stats['unresolved'].add(m.group(0))
            return m.group(0)
        return URL_RE.sub(sub, value)
    if isinstance(value, list):
        return [rewrite(v, stats) for v in value]
    if isinstance(value, dict):
        return {k: rewrite(v, stats) for k, v in value.items()}
    return value


class Command(BaseCommand):
    help = (
        'Rewrite old edition_thumbnails/*.jpg|png URLs inside flowchart JSON to their .webp '
        'counterparts. Dry-run by default; pass --apply to write.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true',
                            help='Actually update the DB (default is a dry run)')

    def handle(self, *args, **options):
        apply = options['apply']
        now = timezone.now()
        total_rows = 0
        unresolved_all = set()

        for Model, fields in TARGETS:
            changed_rows = 0
            replaced = 0
            for obj in Model.objects.all().iterator():
                updates = {}
                for f in fields:
                    old = getattr(obj, f)
                    if not old:
                        continue
                    stats = {'replaced': 0, 'unresolved': set()}
                    new = rewrite(old, stats)
                    unresolved_all |= stats['unresolved']
                    if stats['replaced']:
                        updates[f] = new
                        replaced += stats['replaced']
                if updates:
                    changed_rows += 1
                    if apply:
                        # update() 繞過 save()（auto_now 不會跑），手動帶 updated_at，
                        # delta sync 才會把變更送到 VPS。
                        Model.objects.filter(pk=obj.pk).update(updated_at=now, **updates)
            total_rows += changed_rows
            self.stdout.write(f'{Model.__name__}: rows to change {changed_rows}, urls rewritten {replaced}')

        for u in sorted(unresolved_all):
            self.stdout.write(self.style.WARNING(f'  no .webp for: {u}'))
        verb = 'updated' if apply else 'would update'
        self.stdout.write(self.style.SUCCESS(f'{verb} {total_rows} row(s)'))
        if not apply:
            self.stdout.write('Dry run only — nothing written. Re-run with --apply.')
