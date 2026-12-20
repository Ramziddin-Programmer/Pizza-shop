from django.conf import settings
from django.contrib.auth import get_user_model


class UserLanguageMiddleware:
    """
    Kirgan foydalanuvchi saytda tilni almashtirsa, `user.language` ham yangilanadi —
    bot va Telegram xabarlari ham shu tilda boradi.
    """

    LANGS = {code for code, _ in settings.LANGUAGES}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        lang = getattr(request, "LANGUAGE_CODE", None)
        if (
            request.method == "GET"
            and user is not None
            and user.is_authenticated
            and lang in self.LANGS
            and user.language != lang
            and response.get("Content-Type", "").startswith("text/html")
            and not request.path.startswith("/" + settings.ADMIN_URL)
        ):
            # request.user — SimpleLazyObject, shuning uchun model to'g'ridan-to'g'ri olinadi
            get_user_model().objects.filter(pk=user.pk).update(language=lang)
            user.language = lang
        return response


class ForcePasswordChangeMiddleware:
    """
    Vaqtinchalik (1 martalik) parol bilan kirgan xodim yangi shaxsiy parol o'rnatmaguncha hech qayerga o'ta olmaydi:
    sahifalar → "Yangi parol o'rnatish" sahifasiga yo'naltiriladi, API → 403 JSON.
    """

    ALLOWED_VIEWS = {
        "accounts:password_change",
        "accounts:logout",
        "accounts:staff_logout",
        # Boshqa hisob bilan kirish (masalan, menejer vaqtinchalik paroli bilan qolgan qurilmada Super Admin kirishi)
        "accounts:staff_login",
        "accounts:login",
        "javascript-catalog",
        "set_language",
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated or not getattr(user, "must_change_password", False):
            return None
        match = request.resolver_match
        if (match and match.view_name in self.ALLOWED_VIEWS) or request.path.startswith(("/media/", "/static/")):
            return None
        from django.http import JsonResponse
        from django.shortcuts import redirect
        from django.urls import reverse
        from django.utils.translation import gettext as _

        url = reverse("accounts:password_change")
        wants_json = (
            request.path.startswith(("/api/", "/auth/"))
            or "/feed/" in request.path or "/action/" in request.path or "/location/" in request.path
            or "application/json" in request.headers.get("Accept", "")
            or request.content_type == "application/json"
        )
        if wants_json:
            return JsonResponse(
                {"ok": False, "error": _("Set a new personal password first."), "redirect": url}, status=403
            )
        return redirect(url)
