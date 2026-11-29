import datetime

from django.db import migrations, models


def year_to_date(apps, schema_editor):
    """Hồ sơ cũ chỉ có năm sinh: lấy ngày 1/1 của năm đó (người dùng sửa lại được ở form Đo chỉ số)."""
    BodyProfile = apps.get_model('finance', 'BodyProfile')
    for profile in BodyProfile.objects.all():
        year = min(max(profile.birth_year, 1900), 9999)
        profile.birth_date = datetime.date(year, 1, 1)
        profile.save(update_fields=['birth_date'])


def date_to_year(apps, schema_editor):
    BodyProfile = apps.get_model('finance', 'BodyProfile')
    for profile in BodyProfile.objects.exclude(birth_date=None):
        profile.birth_year = profile.birth_date.year
        profile.save(update_fields=['birth_year'])


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0009_bodyprofile_bodymeasurement'),
    ]

    operations = [
        migrations.AddField(
            model_name='bodyprofile',
            name='birth_date',
            field=models.DateField(blank=True, null=True),
        ),
        # Có giá trị mặc định để chiều lùi (tạo lại cột birth_year rồi điền từ birth_date) chạy được
        migrations.AlterField(
            model_name='bodyprofile',
            name='birth_year',
            field=models.PositiveSmallIntegerField(default=2000),
        ),
        migrations.RunPython(year_to_date, date_to_year),
        migrations.RemoveField(
            model_name='bodyprofile',
            name='birth_year',
        ),
    ]
