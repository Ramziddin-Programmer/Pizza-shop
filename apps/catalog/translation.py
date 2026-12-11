"""django-modeltranslation: taom matnlari 3 tilda (name_uz, name_ru, name_en). Kodda oddiy `product.name` ishlatiladi."""
from modeltranslation.translator import TranslationOptions, register

from .models import Category, Ingredient, Product, ProductSize, Tag


@register(Category)
class CategoryTR(TranslationOptions):
    fields = ("name",)


@register(Ingredient)
class IngredientTR(TranslationOptions):
    fields = ("name",)


@register(Product)
class ProductTR(TranslationOptions):
    fields = ("name", "description")


@register(ProductSize)
class ProductSizeTR(TranslationOptions):
    fields = ("label",)


@register(Tag)
class TagTR(TranslationOptions):
    fields = ("name",)
