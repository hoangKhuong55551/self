"""
Chuyển ảnh của bài viết từ cột Post.image sang bảng PostImage (một bài nhiều ảnh) và dựng bảng hashtag
cho các bài đã có. Chỉ chép tên file: file ảnh nằm nguyên chỗ cũ trong kho lưu trữ.
"""
import re

from django.db import migrations

TAG = re.compile(r'(?<![\w&#])#(\w{2,50})')


def forwards(apps, schema_editor):
    Post = apps.get_model('social', 'Post')
    PostImage = apps.get_model('social', 'PostImage')
    PostTag = apps.get_model('social', 'PostTag')
    images, tags = [], []
    for post_id, name, body in Post.objects.values_list('id', 'image', 'body').iterator():
        if name:
            images.append(PostImage(post_id=post_id, image=name, position=0))
        seen = []
        for tag in TAG.findall(body or ''):
            tag = tag.casefold()
            if not tag.isdigit() and tag not in seen:
                seen.append(tag)
        tags.extend(PostTag(post_id=post_id, tag=tag) for tag in seen[:10])
    PostImage.objects.bulk_create(images, batch_size=500)
    PostTag.objects.bulk_create(tags, batch_size=500)


def backwards(apps, schema_editor):
    Post = apps.get_model('social', 'Post')
    PostImage = apps.get_model('social', 'PostImage')
    done = set()
    for post_id, name in PostImage.objects.order_by('position', 'id').values_list('post_id', 'image'):
        if post_id not in done:   # cột cũ chỉ giữ được một ảnh: lấy ảnh đầu
            done.add(post_id)
            Post.objects.filter(pk=post_id).update(image=name)


class Migration(migrations.Migration):

    dependencies = [
        ('social', '0005_social_upgrades'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
