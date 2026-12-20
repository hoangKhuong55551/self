"""Lưu file trong bucket S3 (DJANGO_FILE_STORAGE=s3). Bucket ở đây là bản giả trong bộ nhớ của moto."""
import io
import unittest

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings

try:
    import boto3
    from moto import mock_aws
except ImportError:  # moto chỉ cài khi phát triển / trên CI
    mock_aws = None

S3 = dict(S3_BUCKET='lifeos-test', S3_ENDPOINT_URL='', S3_ACCESS_KEY_ID='test-key', S3_SECRET_ACCESS_KEY='test-secret',
          S3_REGION='us-east-1', S3_CONFIGURED=True)
BUCKET_STORAGES = {'default': {'BACKEND': 'core.object_storage.ObjectStorage'},
                   'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}}


@unittest.skipIf(mock_aws is None, 'cần moto: pip install "moto[s3]"')
@override_settings(**S3)
class BucketCase(TestCase):
    def setUp(self):
        self.mock = mock_aws()
        self.mock.start()
        self.addCleanup(self.mock.stop)
        self.client_s3 = boto3.client('s3', region_name='us-east-1', aws_access_key_id='test-key',
                                      aws_secret_access_key='test-secret')
        self.client_s3.create_bucket(Bucket='lifeos-test')

    def keys(self):
        return sorted(o['Key'] for o in self.client_s3.list_objects_v2(Bucket='lifeos-test').get('Contents', []))


class ObjectStorageTests(BucketCase):
    def test_save_open_delete_roundtrip(self):
        from core.object_storage import ObjectStorage
        store = ObjectStorage()
        name = store.save('avatars/a.png', SimpleUploadedFile('a.png', b'PNGDATA', content_type='image/png'))
        name2 = store.save('avatars/a.png', SimpleUploadedFile('a.png', b'OTHER'))
        self.assertEqual(name, 'avatars/a.png')
        self.assertNotEqual(name, name2)   # trùng tên: không ghi đè file cũ
        self.assertEqual(store.open(name).read(), b'PNGDATA')
        self.assertEqual(store.size(name), 7)
        self.assertEqual(store.url(name), '/media/avatars/a.png')
        store.delete(name)
        self.assertFalse(store.exists(name))
        self.assertEqual(self.keys(), ['public/' + name2])

    def test_public_and_private_files_live_apart(self):
        from core.object_storage import ObjectStorage
        ObjectStorage(private=True).save('receipts/1/x.jpg', SimpleUploadedFile('x.jpg', b'SECRET'))
        self.assertEqual(self.keys(), ['private/receipts/1/x.jpg'])
        self.assertFalse(ObjectStorage().exists('receipts/1/x.jpg'))
        with self.assertRaises(ValueError):
            ObjectStorage(private=True).url('receipts/1/x.jpg')

    @override_settings(STORAGES=BUCKET_STORAGES)
    def test_media_view_serves_public_files_only(self):
        from core.object_storage import ObjectStorage
        from core.views_deploy import s3_media
        ObjectStorage(private=True).save('receipts/1/x.jpg', SimpleUploadedFile('x.jpg', b'SECRET'))
        ObjectStorage().save('avatars/ok.png', SimpleUploadedFile('ok.png', b'PUBLIC', content_type='image/png'))
        rf = RequestFactory()
        resp = s3_media(rf.get('/'), 'avatars/ok.png')
        self.assertEqual((resp.status_code, b''.join(resp.streaming_content), resp['Content-Type']),
                         (200, b'PUBLIC', 'image/png'))
        for name in ('receipts/1/x.jpg', '../private/receipts/1/x.jpg', 'avatars/missing.png'):
            with self.assertRaises(Http404, msg=name):
                s3_media(rf.get('/'), name)

    @override_settings(FILE_STORAGE='s3')
    def test_private_uploads_go_to_the_bucket(self):
        from core.object_storage import ObjectStorage
        from finance.models import private_storage
        store = private_storage()
        self.assertIsInstance(store, ObjectStorage)
        self.assertTrue(store.private)


class MoveFilesTests(BucketCase):
    def run_cmd(self, *args):
        out = io.StringIO()
        call_command('move_files_to_object_storage', *args, stdout=out)
        return out.getvalue()

    def setUp(self):
        super().setUp()
        from core.storage import DatabaseStorage
        DatabaseStorage().save('avatars/a.png', SimpleUploadedFile('a.png', b'AVATAR', content_type='image/png'))
        DatabaseStorage(private=True).save('receipts/1/r.jpg', SimpleUploadedFile('r.jpg', b'RECEIPT'))

    def test_copies_files_under_the_same_names(self):
        from core.models import StoredFile
        from core.object_storage import ObjectStorage
        self.assertIn('Sẽ chép 2 file', self.run_cmd('--dry-run'))
        self.assertEqual(self.keys(), [])
        self.assertIn('Đã chép 2 file', self.run_cmd())
        self.assertEqual(self.keys(), ['private/receipts/1/r.jpg', 'public/avatars/a.png'])
        self.assertEqual(ObjectStorage(private=True).open('receipts/1/r.jpg').read(), b'RECEIPT')
        self.assertEqual(self.client_s3.head_object(Bucket='lifeos-test', Key='public/avatars/a.png')['ContentType'],
                         'image/png')
        # Chạy lại: không chép trùng, bản trong database vẫn còn vì web chưa chuyển sang s3
        self.assertIn('Đã chép 0 file (0.0 MB), 2 file đã có sẵn', self.run_cmd())
        self.assertEqual(StoredFile.objects.count(), 2)

    def test_delete_only_after_the_site_reads_from_the_bucket(self):
        from core.models import StoredFile
        with self.assertRaises(CommandError):
            self.run_cmd('--delete')
        self.assertEqual(StoredFile.objects.count(), 2)
        with override_settings(FILE_STORAGE='s3'):
            self.assertIn('xoá 2 bản trong database', self.run_cmd('--delete'))
        self.assertEqual(StoredFile.objects.count(), 0)
        self.assertEqual(len(self.keys()), 2)

    @override_settings(S3_CONFIGURED=False)
    def test_refuses_without_bucket_settings(self):
        with self.assertRaises(CommandError):
            self.run_cmd()
