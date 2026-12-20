"""
Chép file đang nằm trong database (DJANGO_FILE_STORAGE=db) sang bucket S3.

Cách chuyển, web không phải ngừng:
  1. Đặt các biến DJANGO_S3_* (web vẫn để DJANGO_FILE_STORAGE=db).
  2. python manage.py move_files_to_object_storage          → chép, chạy lại bao nhiêu lần cũng được
  3. Đổi DJANGO_FILE_STORAGE=s3 rồi deploy.
  4. python manage.py move_files_to_object_storage --delete → chép nốt file mới phát sinh, rồi xoá bản trong database
"""
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError

from core.models import StoredFile


class Command(BaseCommand):
    help = 'Chép file lưu trong database sang bucket S3 (giữ nguyên tên file).'

    def add_arguments(self, parser):
        parser.add_argument('--delete', action='store_true',
                            help='Xoá bản trong database sau khi đã chắc chắn file nằm trong bucket.')
        parser.add_argument('--dry-run', action='store_true', help='Chỉ đếm, không chép và không xoá.')

    def handle(self, *args, **options):
        if not settings.S3_CONFIGURED:
            raise CommandError('Chưa đặt DJANGO_S3_BUCKET, DJANGO_S3_ACCESS_KEY_ID và DJANGO_S3_SECRET_ACCESS_KEY.')
        if options['delete'] and settings.FILE_STORAGE != 's3':
            # Web còn đọc file từ database: xoá lúc này là mất ảnh trên web
            raise CommandError('Chỉ dùng --delete sau khi đã đổi DJANGO_FILE_STORAGE=s3.')
        from core.object_storage import ObjectStorage

        stores = {False: ObjectStorage(), True: ObjectStorage(private=True)}
        copied = skipped = deleted = size = 0
        # Chỉ lấy khoá trước, nội dung đọc từng file một: không kéo cả kho ảnh vào RAM
        for pk in list(StoredFile.objects.order_by('pk').values_list('pk', flat=True)):
            row = StoredFile.objects.filter(pk=pk).first()
            if row is None:
                continue
            store = stores[row.is_private]
            data = bytes(row.content)
            if store.exists(row.name) and store.size(row.name) == len(data):
                skipped += 1
            elif options['dry_run']:
                copied += 1
                size += len(data)
                continue
            else:
                # _save: ghi đúng tên này (save() sẽ đổi tên khi thấy trùng, làm database trỏ sai file)
                store._save(row.name, ContentFile(data, name=row.name))
                if store.size(row.name) != len(data):
                    raise CommandError(f'{row.name}: bản trong bucket không khớp kích thước, dừng lại.')
                copied += 1
                size += len(data)
            if options['delete'] and not options['dry_run']:
                row.delete()
                deleted += 1
        verb = 'Sẽ chép' if options['dry_run'] else 'Đã chép'
        self.stdout.write(self.style.SUCCESS(
            f'{verb} {copied} file ({size / 1024 / 1024:.1f} MB), {skipped} file đã có sẵn trong bucket, '
            f'xoá {deleted} bản trong database.'))
