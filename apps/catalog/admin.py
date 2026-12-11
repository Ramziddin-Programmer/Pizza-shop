from django.contrib import admin
from modeltranslation.admin import TranslationAdmin, TranslationTabularInline

from apps.audit.mixins import AuditedAdminMixin

from .inventory import refresh_availability
from .models import (
    BranchProductStop, Category, ComboItem, Favorite, Ingredient, IngredientStock, Product, ProductReview, ProductSize,
    RecipeItem, Tag,
)


@admin.register(Category)
class CategoryAdmin(AuditedAdminMixin, TranslationAdmin):
    list_display = ("name", "slug", "emoji", "sort_order", "is_active")
    list_editable = ("sort_order", "is_active")
    prepopulated_fields = {"slug": ("name_en",)}


class IngredientStockInline(admin.TabularInline):
    """Har filial omboridagi qoldiq (kundalik kirim / inventarizatsiya — /dashboard/inventory/)."""

    model = IngredientStock
    extra = 0
    fields = ("branch", "stock", "low_stock_threshold")


@admin.register(Ingredient)
class IngredientAdmin(AuditedAdminMixin, TranslationAdmin):
    list_display = ("name", "price", "unit", "extra_portion", "is_available", "sort_order")
    list_filter = ("is_available", "unit")
    search_fields = ("name_uz", "name_ru", "name_en")
    inlines = [IngredientStockInline]

    def save_formset(self, request, form, formset, change):
        super().save_formset(request, form, formset, change)
        for branch_id in {s.branch_id for s in form.instance.stocks.all()}:
            refresh_availability(branch_id)  # qoldiq o'zgardi → filial stop-listi yangilanadi


@admin.register(IngredientStock)
class IngredientStockAdmin(AuditedAdminMixin, admin.ModelAdmin):
    list_display = ("ingredient", "branch", "stock", "low_stock_threshold", "updated_at")
    list_filter = ("branch",)
    search_fields = ("ingredient__name",)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        refresh_availability(obj.branch_id)


@admin.register(BranchProductStop)
class BranchProductStopAdmin(admin.ModelAdmin):
    list_display = ("product", "branch", "manual", "reason", "until", "created_by", "created_at")
    list_filter = ("branch", "manual")


class ProductSizeInline(TranslationTabularInline):
    model = ProductSize
    extra = 0
    fields = ("size_cm", "label", "price", "weight_g", "is_default")


class RecipeItemInline(admin.TabularInline):
    model = RecipeItem
    extra = 1
    fields = ("ingredient", "quantity", "size")
    autocomplete_fields = ("ingredient",)

    def get_formset(self, request, obj=None, **kwargs):
        formset = super().get_formset(request, obj, **kwargs)
        if obj is not None:
            formset.form.base_fields["size"].queryset = obj.sizes.all()
        return formset


class ComboItemInline(admin.TabularInline):
    """Kombo bo'lsa — tarkibi (masalan: 2 × Pepperoni 28 sm + 2 × Cola). Narx — yuqoridagi "O'lcham va narx" da."""

    model = ComboItem
    fk_name = "combo"
    extra = 0
    fields = ("item", "size", "quantity", "sort_order")
    autocomplete_fields = ("item",)
    verbose_name_plural = "Kombo tarkibi (faqat kombo/to'plam bo'lsa to'ldiring)"


@admin.register(Product)
class ProductAdmin(AuditedAdminMixin, TranslationAdmin):
    list_display = ("name", "category", "is_active", "is_available", "is_popular", "sort_order")
    list_filter = ("category", "is_active", "is_available", "is_popular", "tags")
    search_fields = ("name_uz", "name_ru", "name_en", "slug")
    prepopulated_fields = {"slug": ("name_en",)}
    filter_horizontal = ("extra_categories", "allowed_ingredients", "tags")
    inlines = [ProductSizeInline, RecipeItemInline, ComboItemInline]


@admin.register(ProductReview)
class ProductReviewAdmin(AuditedAdminMixin, admin.ModelAdmin):
    list_display = ("product", "user", "rating", "is_approved", "created_at")
    list_editable = ("is_approved",)
    list_filter = ("is_approved", "rating", "product")
    search_fields = ("text", "product__name")
    raw_id_fields = ("user", "order")
    actions = ("approve",)

    @admin.action(description="Tanlanganlarni tasdiqlash")
    def approve(self, request, queryset):
        queryset.update(is_approved=True)


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    list_display = ("user", "product", "created_at")
    raw_id_fields = ("user",)


@admin.register(Tag)
class TagAdmin(TranslationAdmin):
    list_display = ("name", "emoji", "slug", "sort_order")
    list_editable = ("sort_order",)
    prepopulated_fields = {"slug": ("name_en",)}
