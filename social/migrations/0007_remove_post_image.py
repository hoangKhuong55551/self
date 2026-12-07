from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('social', '0006_move_post_images_and_tags'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='post',
            name='image',
        ),
    ]
