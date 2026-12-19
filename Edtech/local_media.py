"""Uploaded files on your own computer. In production the web server (Nginx) sends them."""
import re

from django.conf import settings
from django.views.static import serve


def serve_media(request, path):
    """
    Like Django's own view, and it can also start in the middle of a file.
    Without that, a video cannot be skipped ahead while developing.
    """
    response = serve(request, path, document_root=settings.MEDIA_ROOT)
    wanted = re.fullmatch(r'bytes=(\d+)-', request.headers.get('Range', ''))
    if wanted and response.status_code == 200:
        start, size = int(wanted[1]), int(response['Content-Length'])
        if start < size:
            response.file_to_stream.seek(start)
            response.status_code = 206
            response['Content-Length'] = size - start
            response['Content-Range'] = f'bytes {start}-{size - 1}/{size}'
    return response
