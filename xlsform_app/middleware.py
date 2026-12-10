from django.conf import settings
from django.shortcuts import render

from .views import UploadFileForm, too_large_message

# Room for the multipart framing around the file in the request body.
BODY_OVERHEAD = 64 * 1024


class UploadSizeLimitMiddleware:
    """Refuse an oversized upload without parsing or storing any of it.

    Listed after CsrfViewMiddleware, so its response still gets the CSRF
    cookie, but this runs before that middleware's process_view, which is what
    first parses the request body. A request without Content-Length has no
    body as far as Django is concerned, so checking the header is enough.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            length = int(request.META.get('CONTENT_LENGTH') or 0)
        except ValueError:
            length = 0
        if length > settings.MAX_UPLOAD_SIZE + BODY_OVERHEAD:
            self.discard_body(request, length)
            return render(request, 'upload.html', {
                'form': UploadFileForm(),
                'error': 'Error: ' + too_large_message(),
                'result': True,
            }, status=413)
        return self.get_response(request)

    @staticmethod
    def discard_body(request, length):
        """Read and drop a moderately oversized body.

        Answering without reading the body resets the connection, and a proxy
        then reports a gateway error in place of our message. Far larger
        bodies are not worth a worker's time: those are left unread.
        """
        if length > 4 * settings.MAX_UPLOAD_SIZE:
            return
        try:
            while request.read(64 * 1024):
                pass
        except OSError:
            pass


class ContentSecurityPolicyMiddleware:
    """Send the site's Content-Security-Policy, unless the view set its own."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault('Content-Security-Policy', settings.CONTENT_SECURITY_POLICY)
        return response
