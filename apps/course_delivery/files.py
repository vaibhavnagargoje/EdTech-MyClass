"""What kind of file a lesson has, which decides how its page shows the file."""
import os

VIDEO_TYPES = ['mp4', 'webm', 'm4v']
IMAGE_TYPES = ['jpg', 'jpeg', 'png', 'gif', 'webp']


def file_kind(name):
    """How a lesson file is shown: 'video', 'pdf', 'image' or 'other'."""
    ending = os.path.splitext(name or '')[1][1:].lower()
    if ending in VIDEO_TYPES:
        return 'video'
    if ending == 'pdf':
        return 'pdf'
    return 'image' if ending in IMAGE_TYPES else 'other'
