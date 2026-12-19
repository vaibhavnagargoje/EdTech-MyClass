"""
A video used to be a "study material". Now every video is a lecture, so each of
them becomes a lecture without a date. It keeps its module, text, picture, who
can see it and who finished it.
"""
from django.db import migrations

VIDEO_ENDINGS = ('mp4', 'webm', 'm4v')
READ_ON_THE_WEBSITE = ('pdf', 'jpg', 'jpeg', 'png', 'gif', 'webp')


def ending(name):
    return name.rsplit('.', 1)[-1].lower() if '.' in name else ''


def move_videos(apps, schema_editor):
    Note = apps.get_model('course_delivery', 'CourseResource')
    Lecture = apps.get_model('course_delivery', 'CourseSession')

    for note in Note.objects.all():
        file_name = note.file_upload.name if note.file_upload else ''
        is_video_file = ending(file_name) in VIDEO_ENDINGS

        if note.video_url or is_video_file:
            lecture = Lecture.objects.create(
                product_id=note.product_id,
                module_id=note.module_id,
                title=note.title,
                description=note.content,
                thumbnail=note.thumbnail.name if note.thumbnail else '',
                recording_url=note.video_url or None,
                recording_file=file_name if is_video_file else '',
                is_public=note.is_public,
                display_order=note.display_order,
            )
            # Keep the day it was added: lectures without a date are sorted by it.
            Lecture.objects.filter(pk=lecture.pk).update(created_at=note.created_at)
            lecture.specific_users.set(note.specific_users.all())
            lecture.completed_by.set(note.completed_by.all())

            if not file_name or is_video_file:
                note.delete()
                continue
            # It also had a file to read. That stays, as a note of the new lecture.
            note.session_id = lecture.pk
            note.video_url = None
            note.content = ''
            note.save(update_fields=['session', 'video_url', 'content'])

        if file_name and ending(file_name) not in READ_ON_THE_WEBSITE:
            # A zip or a Word file cannot be read on the website, so students keep the download.
            Note.objects.filter(pk=note.pk).update(allow_download=True)


class Migration(migrations.Migration):

    dependencies = [
        ('course_delivery', '0005_lectures'),
    ]

    operations = [
        migrations.RunPython(move_videos, migrations.RunPython.noop),
    ]
