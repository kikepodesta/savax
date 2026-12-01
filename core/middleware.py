from django.conf import settings
from django.utils import translation


class LanguageMiddleware:
    """Activate the visitor's chosen language (cookie), else the browser's, else the default.

    Tenant-scoped views call :func:`activate_company_language` so a business's clients see the
    business's country language unless they picked one explicitly.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        cookie = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
        request.language_from_cookie = bool(cookie and translation.check_for_language(cookie))
        language = translation.get_language_from_request(request)
        translation.activate(language)
        request.LANGUAGE_CODE = translation.get_language()
        response = self.get_response(request)
        response.headers.setdefault("Content-Language", translation.get_language())
        translation.deactivate()
        return response


def activate_company_language(request, company) -> None:
    if getattr(request, "language_from_cookie", False):
        return
    translation.activate(company.language)
    request.LANGUAGE_CODE = translation.get_language()
