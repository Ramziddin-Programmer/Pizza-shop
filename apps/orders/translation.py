from modeltranslation.translator import TranslationOptions, register

from .models import PromoCode


@register(PromoCode)
class PromoCodeTR(TranslationOptions):
    fields = ("description",)
