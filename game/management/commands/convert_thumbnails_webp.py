import io
import os

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from django.utils import timezone

from game.models import Edition


def to_webp_bytes(img, source_format):
    """原尺寸轉 WebP，不縮放。

    PNG 用 lossless（像素完全相同，通常還更小）；JPEG 等本來就有損的用 quality 85（同匯入流程）。
    保留透明度與 ICC，不像後台 resize 動作那樣把透明壓成白底。
    """
    from PIL import Image

    icc = img.info.get('icc_profile')
    if img.mode == 'CMYK':
        img = img.convert('RGB')
    elif img.mode == 'P':
        img = img.convert('RGBA' if 'transparency' in img.info else 'RGB')
    elif img.mode not in ('RGB', 'RGBA'):
        img = img.convert('RGBA' if 'A' in img.mode else 'RGB')

    out = io.BytesIO()
    kwargs = {'method': 6, 'icc_profile': icc}
    if source_format == 'PNG':
        kwargs['lossless'] = True
    else:
        kwargs['quality'] = 85
    img.save(out, format='WEBP', **kwargs)
    return out.getvalue()


class Command(BaseCommand):
    help = (
        'Convert non-WebP Edition thumbnails to WebP at their original size. '
        'Dry-run by default; pass --apply to write files and update the DB.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true',
                            help='Actually convert (default is a dry run that only reports)')
        parser.add_argument('--delete-old', action='store_true',
                            help='With --apply: delete the old file after a successful conversion '
                                 '(otherwise it stays on disk and is picked up by cleanup_thumbnails)')
        parser.add_argument('--limit', type=int, default=0,
                            help='Process at most N editions (0 = all)')

    def handle(self, *args, **options):
        from PIL import Image

        apply = options['apply']
        delete_old = options['delete_old']
        limit = options['limit']

        qs = Edition.objects.exclude(thumbnail='').order_by('pk')
        total = qs.count()
        todo = [e for e in qs.only('pk', 'thumbnail') if not e.thumbnail.name.lower().endswith('.webp')]
        already = total - len(todo)
        if limit:
            todo = todo[:limit]

        mode = 'APPLY' if apply else 'DRY RUN'
        self.stdout.write(f'[{mode}] editions with thumbnail: {total}, already WebP: {already}, '
                          f'to convert: {len(todo)}')

        ok = skipped = failed = 0
        old_total = new_total = 0

        for e in todo:
            name = e.thumbnail.name
            try:
                if not default_storage.exists(name):
                    raise FileNotFoundError('file missing on disk')
                with default_storage.open(name, 'rb') as f:
                    raw = f.read()
                with Image.open(io.BytesIO(raw)) as img:
                    if getattr(img, 'is_animated', False):
                        skipped += 1
                        self.stdout.write(f'  skip (animated): {name}')
                        continue
                    if img.format == 'WEBP':
                        # 內容已是 WebP 只是副檔名不對：原樣改名，不重新編碼（零畫質損失）
                        data = raw
                    elif img.format in ('JPEG', 'PNG', 'GIF', 'BMP'):
                        img.load()
                        data = to_webp_bytes(img, img.format)
                    else:
                        raise ValueError(f'unsupported format {img.format!r}')
                old_total += len(raw)
                new_total += len(data)
                self.stdout.write(f'  {name}: {len(raw) // 1024} KB -> {len(data) // 1024} KB')

                if not apply:
                    ok += 1
                    continue

                new_name = default_storage.save(os.path.splitext(name)[0] + '.webp', ContentFile(data))
                # update() 繞過 save()，auto_now 不會自動更新，所以手動帶 updated_at：
                # delta sync 只送 updated_at > 上次同步的記錄，不更新的話 VPS 的 DB 路徑
                # 不會換，仍指向舊檔（新 .webp 檔案雖會因 mtime 被送去，但沒人引用）。
                Edition.objects.filter(pk=e.pk).update(thumbnail=new_name, updated_at=timezone.now())
                if delete_old:
                    default_storage.delete(name)
                ok += 1
            except Exception as exc:
                failed += 1
                self.stdout.write(self.style.ERROR(f'  FAILED {name}: {exc}'))

        saved = old_total - new_total
        pct = (saved / old_total * 100) if old_total else 0
        verb = 'converted' if apply else 'would convert'
        self.stdout.write(self.style.SUCCESS(
            f'{verb}: {ok}, skipped: {skipped}, failed: {failed}; '
            f'{old_total // 1024} KB -> {new_total // 1024} KB (saves {saved // 1024} KB, {pct:.0f}%)'
        ))
        if not apply:
            self.stdout.write('Dry run only — nothing written. Re-run with --apply to convert.')
