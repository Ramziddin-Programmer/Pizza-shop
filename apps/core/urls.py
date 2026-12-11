from django.urls import path

from django.views.decorators.clickjacking import xframe_options_exempt

from .events import event_request_view
from .models import LegalPage
from .views import HomeView, LegalPageView

app_name = "core"

urlpatterns = [
    path("", HomeView.as_view(), name="home"),
    # Telegram Mini App kirish nuqtasi (.env: WEBAPP_URL=https://<domen>/webapp/).
    # Telegram Web (web.telegram.org) uni iframe ichida ochadi — shu sahifa uchun X-Frame-Options o'chirilgan.
    path("api/events/request/", event_request_view, name="event_request"),
    path("oferta/", LegalPageView.as_view(kind=LegalPage.Kind.OFFER), name="offer"),
    path("maxfiylik/", LegalPageView.as_view(kind=LegalPage.Kind.PRIVACY), name="privacy"),
    path("webapp/", xframe_options_exempt(HomeView.as_view(extra_context={"is_webapp": True})), name="webapp"),
]
