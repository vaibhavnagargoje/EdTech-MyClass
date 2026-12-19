from django.db import migrations


class Migration(migrations.Migration):
    """Notes no longer hold videos. 0006 moved every video to a lecture."""

    dependencies = [
        ('course_delivery', '0006_videos_become_lectures'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='courseresource',
            name='resource_type',
        ),
        migrations.RemoveField(
            model_name='courseresource',
            name='thumbnail',
        ),
        migrations.RemoveField(
            model_name='courseresource',
            name='video_url',
        ),
    ]
