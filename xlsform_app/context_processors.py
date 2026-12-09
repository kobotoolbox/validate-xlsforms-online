import json

from django.conf import settings


def deployment(request):
    """Expose deployment-specific branding, legal links and analytics."""
    token = settings.CLOUDFLARE_ANALYTICS_TOKEN
    return {
        'enketo_url': settings.ENKETO_URL,
        'site_title': settings.SITE_TITLE,
        'terms_of_service_url': settings.TERMS_OF_SERVICE_URL,
        'privacy_policy_url': settings.PRIVACY_POLICY_URL,
        'cloudflare_beacon': json.dumps({'token': token}) if token else '',
    }
