from modeltranslation.translator import TranslationOptions, register

from .models import Event, LegalPage, SiteSettings


@register(Event)
class EventTR(TranslationOptions):
    fields = ("title", "short_text", "description")


@register(SiteSettings)
class SiteSettingsTR(TranslationOptions):
    fields = ("address",)


@register(LegalPage)
class LegalPageTR(TranslationOptions):
    fields = ("title", "body")
