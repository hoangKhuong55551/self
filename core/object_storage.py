"""
Lưu file tải lên trong một bucket S3 (DJANGO_FILE_STORAGE=s3). Xem phần so sánh ở đầu core/storage.py.

Để riêng một file vì boto3 khá nặng: chỉ nạp khi thật sự dùng bucket, bản chạy bằng đĩa hoặc database không tốn RAM.
"""
from django.conf import settings
from django.utils.deconstruct import deconstructible
from storages.backends.s3 import S3Storage


@deconstructible
class ObjectStorage(S3Storage):
    """
    File trong bucket S3. Bucket để ở chế độ riêng tư hoàn toàn: trình duyệt không bao giờ nhận link thẳng tới
    bucket, mọi file đều đi qua view của Django (file công khai qua /media/..., file riêng tư qua view có kiểm
    tra quyền), nên luật "ai được xem gì" và Content-Security-Policy giữ nguyên như khi lưu trên đĩa.

    private=True: nằm dưới thư mục private/ và không có URL.
    """

    def __init__(self, private=False):
        self.private = private
        super().__init__(
            bucket_name=settings.S3_BUCKET,
            endpoint_url=settings.S3_ENDPOINT_URL or None,
            access_key=settings.S3_ACCESS_KEY_ID,
            secret_key=settings.S3_SECRET_ACCESS_KEY,
            region_name=settings.S3_REGION,
            location='private' if private else 'public',
            default_acl=None,            # R2 và Supabase không có ACL từng file; quyền do bucket quyết định
            file_overwrite=False,        # trùng tên thì thêm đuôi ngẫu nhiên, không ghi đè file của người khác
            querystring_auth=False,
            signature_version='s3v4',
            addressing_style='path',     # https://máy-chủ/bucket/file: cách duy nhất mọi dịch vụ kể trên đều nhận
        )

    def url(self, name, parameters=None, expire=None, http_method=None):
        if self.private:
            raise ValueError('File riêng tư không có URL công khai.')
        return settings.MEDIA_URL + str(name).replace('\\', '/')
