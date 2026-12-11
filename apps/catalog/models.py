from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Min

from apps.accounts.models import user_fk
from apps.core.models import TimeStampedModel


class Category(models.Model):
    """Menyu kategoriyalari: Meat, Vegetarian, Sea products, Mushroom, Drinks..."""

    name = models.CharField("Nomi", max_length=60)
    slug = models.SlugField(unique=True, help_text="Saytdagi filtr uchun (masalan: meat)")
    emoji = models.CharField("Emoji (bot uchun)", max_length=8, blank=True)
    sort_order = models.PositiveSmallIntegerField("Tartib", default=0)
    is_active = models.BooleanField("Faol", default=True)

    class Meta:
        verbose_name = "Kategoriya"
        verbose_name_plural = "Kategoriyalar"
        ordering = ("sort_order", "name")

    def __str__(self):
        return self.name


class Ingredient(models.Model):
    """
    Masalliq. Ikki vazifasi bor:
      - qo'shimcha masalliq ("+ Ingredients"): narxi bilan kartochkada chiqadi (Product.allowed_ingredients);
      - ombordagi qoldiq — HAR FILIALDA ALOHIDA (IngredientStock): retseptlar (RecipeItem) orqali oshpaz buyurtmani
        tayyorlay boshlaganda o'sha filial omboridan kamayadi, tugasa — u ishlatiladigan taomlar shu filialda
        avtomatik stop-listga tushadi (BranchProductStop, apps/catalog/inventory.py).
    is_available — qo'lda (Super Admin) butun tarmoq bo'yicha stop-list; ombor unga tegmaydi.
    """

    class Unit(models.TextChoices):
        GRAM = "g", "g"
        ML = "ml", "ml"
        PIECE = "pcs", "dona"

    name = models.CharField("Nomi", max_length=60, unique=True)
    price = models.DecimalField("Narxi (qo'shimcha sifatida)", max_digits=12, decimal_places=2, default=0)
    unit = models.CharField("O'lchov birligi", max_length=3, choices=Unit.choices, default=Unit.GRAM)
    extra_portion = models.DecimalField(
        "Qo'shimcha porsiya", max_digits=10, decimal_places=2, default=0,
        help_text="Mijoz \"+ Ingredients\" dan qo'shganda qoldiqdan shuncha ayriladi.",
    )
    image = models.ImageField("Rasm", upload_to="ingredients/", blank=True)
    is_available = models.BooleanField("Mavjud", default=True, help_text="O'chirilsa — stop-listda.")
    sort_order = models.PositiveSmallIntegerField("Tartib", default=0)

    class Meta:
        verbose_name = "Qo'shimcha masalliq"
        verbose_name_plural = "Qo'shimcha masalliqlar"
        ordering = ("sort_order", "name")

    def __str__(self):
        return f"{self.name} (+{self.price})"


class Tag(models.Model):
    """Ta'm / masalliq tegi: go'shtli, achchiq, pishloqli... AI tavsiya mijozning yoqtirgan teglarini shular orqali topadi."""

    slug = models.SlugField(unique=True)
    name = models.CharField("Nomi", max_length=40)
    emoji = models.CharField("Emoji", max_length=8, blank=True)
    sort_order = models.PositiveSmallIntegerField("Tartib", default=0)

    class Meta:
        verbose_name = "Ta'm tegi"
        verbose_name_plural = "Ta'm teglari"
        ordering = ("sort_order", "name")

    def __str__(self):
        return f"{self.emoji} {self.name}".strip()


class ProductQuerySet(models.QuerySet):
    def published(self):
        """Saytda ko'rinadiganlar (stop-listdagilar ham ko'rinadi, lekin "Mavjud emas" bo'lib)."""
        return self.filter(is_active=True, category__is_active=True)

    def orderable(self):
        """Hozir buyurtma qilish mumkin bo'lganlar."""
        return self.published().filter(is_available=True)

    def with_min_price(self):
        return self.annotate(min_price=Min("sizes__price"))


class Product(TimeStampedModel):
    """Taom (pitsa, fri, ichimlik...)."""

    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products", verbose_name="Kategoriya")
    extra_categories = models.ManyToManyField(
        Category, blank=True, related_name="extra_products", verbose_name="Qo'shimcha kategoriyalar",
        help_text="Taom bir nechta filtrda ko'rinishi uchun (masalan: Mushroom + Vegetarian).",
    )
    name = models.CharField("Nomi", max_length=100)
    slug = models.SlugField(unique=True)
    description = models.CharField("Tarkibi", max_length=255, blank=True, help_text="Filling: onion, tomato, cheese...")
    image = models.ImageField("Rasm (WebP tavsiya)", upload_to="products/")
    allowed_ingredients = models.ManyToManyField(
        Ingredient, blank=True, related_name="products", verbose_name="Qo'shsa bo'ladigan masalliqlar"
    )
    tags = models.ManyToManyField(Tag, blank=True, related_name="products", verbose_name="Ta'm teglari")

    is_active = models.BooleanField("Saytda ko'rinsin", default=True)
    is_available = models.BooleanField(
        "Mavjud", default=True, help_text="O'chirilsa — STOP-LIST: taom ko'rinadi, lekin buyurtma qilib bo'lmaydi."
    )
    is_popular = models.BooleanField("Most Popular", default=False)
    allow_half = models.BooleanField(
        "Yarim-yarim bo'ladi", default=True,
        help_text="Pitsa: mijoz uni boshqa pitsa bilan yarim-yarim (½ + ½) qilib buyurtma bera oladi.",
    )
    sort_order = models.PositiveSmallIntegerField("Tartib", default=0)

    objects = ProductQuerySet.as_manager()

    class Meta:
        verbose_name = "Taom"
        verbose_name_plural = "Taomlar"
        ordering = ("sort_order", "name")

    def __str__(self):
        return self.name

    @property
    def default_size(self):
        sizes = list(self.sizes.all())
        return next((s for s in sizes if s.is_default), sizes[0] if sizes else None)

    @property
    def is_pizza(self) -> bool:
        return any(s.size_cm for s in self.sizes.all())

    @property
    def is_combo(self) -> bool:
        return bool(self.combo_items.all())

    def combo_lines(self) -> list[str]:
        """Kombo tarkibi matn ko'rinishida: ["Pepperoni 28 sm", "2 × Coca-Cola 0.5 L"]."""
        lines = []
        for ci in self.combo_items.all():
            size = ci.size if ci.size_id else ci.item.default_size
            name = f"{ci.item.name} {size.display_name if size else ''}".strip()
            lines.append(f"{ci.quantity} × {name}" if ci.quantity > 1 else name)
        return lines


class ProductSize(models.Model):
    """
    Taomning o'lcham/variant bo'yicha narxi.
    Pitsalar: 22 / 28 / 33 sm. Pitsa bo'lmagan taomlar uchun bitta variant (size_cm bo'sh, label "Standart" yoki "0.5 L").
    """

    class Size(models.IntegerChoices):
        SMALL = 22, "22 sm"
        MEDIUM = 28, "28 sm"
        LARGE = 33, "33 sm"

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="sizes", verbose_name="Taom")
    size_cm = models.PositiveSmallIntegerField("O'lcham (sm)", choices=Size.choices, null=True, blank=True)
    label = models.CharField("Yorliq", max_length=30, blank=True, help_text="Pitsa bo'lmasa: Standart, 0.5 L ...")
    price = models.DecimalField("Narxi", max_digits=12, decimal_places=2)
    weight_g = models.PositiveIntegerField("Og'irligi (g)", null=True, blank=True)
    is_default = models.BooleanField("Standart tanlov", default=False)

    class Meta:
        verbose_name = "O'lcham va narx"
        verbose_name_plural = "O'lchamlar va narxlar"
        ordering = ("product", "size_cm", "price")
        constraints = [
            models.UniqueConstraint(fields=["product", "size_cm"], name="unique_product_size"),
        ]

    def __str__(self):
        return f"{self.product.name} — {self.display_name}"

    @property
    def display_name(self):
        return self.get_size_cm_display() if self.size_cm else (self.label or "Standart")


class ComboItem(models.Model):
    """
    Kombo (to'plam) tarkibi: "Duo = 2 pitsa 28 sm + 2 ichimlik". Kombo — oddiy taom (Product) bo'lib, narxi o'zining
    ProductSize'ida; bu jadval faqat tarkibni beradi: oshxona nima tayyorlashni ko'radi, ombor qoldig'i
    shu taomlarning retseptlari bo'yicha ayriladi (apps/catalog/inventory.py).
    """

    combo = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="combo_items", verbose_name="Kombo")
    item = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="in_combos", verbose_name="Taom")
    size = models.ForeignKey(
        ProductSize, on_delete=models.PROTECT, null=True, blank=True, related_name="+", verbose_name="O'lcham",
        help_text="Bo'sh — taomning standart o'lchami.",
    )
    quantity = models.PositiveSmallIntegerField("Soni", default=1, validators=[MinValueValidator(1), MaxValueValidator(20)])
    sort_order = models.PositiveSmallIntegerField("Tartib", default=0)

    class Meta:
        verbose_name = "Kombo tarkibi"
        verbose_name_plural = "Kombo tarkibi"
        ordering = ("sort_order", "pk")

    def __str__(self):
        return f"{self.combo} ← {self.quantity} × {self.item}"

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.combo_id and self.combo_id == self.item_id:
            raise ValidationError("Kombo o'zini o'z ichiga ololmaydi.")
        if self.size_id and self.item_id and self.size.product_id != self.item_id:
            raise ValidationError({"size": "Bu o'lcham tanlangan taomga tegishli emas."})


class Favorite(models.Model):
    """Mijozning sevimli taomlari (kartochkadagi yurakcha)."""

    user = user_fk(related_name="favorites", verbose_name="Mijoz", null=False)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="favorited_by", verbose_name="Taom")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Sevimli taom"
        verbose_name_plural = "Sevimli taomlar"
        ordering = ("-created_at",)
        constraints = [models.UniqueConstraint(fields=["user", "product"], name="unique_favorite")]

    def __str__(self):
        return f"{self.user} ♥ {self.product}"


class ProductReview(models.Model):
    """
    Yetkazilgan buyurtmadagi taomga sharh: 1–5 yulduz, izoh, rasm.
    Admin tasdiqlagandan keyin (is_approved) kartochkada ko'rinadi.
    """

    user = user_fk(related_name="reviews", verbose_name="Mijoz", null=False)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews", verbose_name="Taom")
    order = models.ForeignKey("orders.Order", on_delete=models.CASCADE, related_name="reviews", verbose_name="Buyurtma")
    rating = models.PositiveSmallIntegerField("Baho", validators=[MinValueValidator(1), MaxValueValidator(5)])
    text = models.TextField("Izoh", max_length=1000, blank=True)
    photo = models.ImageField("Rasm", upload_to="reviews/", blank=True)
    is_approved = models.BooleanField("Tasdiqlangan", default=False, db_index=True)
    created_at = models.DateTimeField("Vaqti", auto_now_add=True)

    class Meta:
        verbose_name = "Sharh"
        verbose_name_plural = "Sharhlar"
        ordering = ("-created_at",)
        constraints = [models.UniqueConstraint(fields=["order", "product"], name="unique_review_per_order_product")]

    def __str__(self):
        return f"{self.product} — {self.rating}★ ({self.user})"


class RecipeItem(models.Model):
    """Retsept: taomning bitta porsiyasiga ketadigan masalliq. size bo'sh — barcha o'lchamlar uchun."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="recipe", verbose_name="Taom")
    size = models.ForeignKey(
        ProductSize, on_delete=models.CASCADE, null=True, blank=True, related_name="recipe", verbose_name="O'lcham",
        help_text="Bo'sh — barcha o'lchamlar. O'lchamga alohida qator bo'lsa, o'sha ustun turadi.",
    )
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name="recipe_items", verbose_name="Masalliq")
    quantity = models.DecimalField("Miqdori", max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])

    class Meta:
        verbose_name = "Retsept qatori"
        verbose_name_plural = "Retsept"
        constraints = [models.UniqueConstraint(fields=["product", "size", "ingredient"], name="unique_recipe_item")]

    def __str__(self):
        return f"{self.product} · {self.ingredient.name} {self.quantity} {self.ingredient.unit}"


class IngredientStock(models.Model):
    """
    Filial omboridagi masalliq qoldig'i. Qator yo'q — shu filialda qoldiq hisoblanmaydi.
    Oshpaz buyurtmani tayyorlay boshlaganda retsept bo'yicha kamayadi (masalan, pitsaga 300 g pomidor → −300 g).
    """

    branch = models.ForeignKey("branches.Branch", on_delete=models.CASCADE, related_name="ingredient_stocks", verbose_name="Filial")
    ingredient = models.ForeignKey(Ingredient, on_delete=models.CASCADE, related_name="stocks", verbose_name="Masalliq")
    stock = models.DecimalField(
        "Qoldiq", max_digits=12, decimal_places=2, default=0,
        help_text="0 ga tushsa masalliq va uni ishlatadigan taomlar shu filialda stop-listga tushadi.",
    )
    low_stock_threshold = models.DecimalField("Kam qoldi chegarasi", max_digits=12, decimal_places=2, default=0)
    updated_at = models.DateTimeField("Yangilangan", auto_now=True)

    class Meta:
        verbose_name = "Filial ombori: qoldiq"
        verbose_name_plural = "Filial ombori: qoldiqlar"
        ordering = ("branch", "ingredient__name")
        constraints = [models.UniqueConstraint(fields=["branch", "ingredient"], name="unique_branch_ingredient_stock")]

    def __str__(self):
        return f"{self.branch} · {self.ingredient.name}: {self.stock:g} {self.ingredient.unit}"

    @property
    def state(self) -> str:
        if self.stock <= 0:
            return "out"
        return "low" if self.stock <= self.low_stock_threshold else "ok"


class BranchProductStopQuerySet(models.QuerySet):
    def active(self, now=None):
        """Amaldagilari: muddatsiz yoki muddati hali o'tmagan (muddati o'tgan qo'lda stop — hisobga olinmaydi)."""
        from django.utils import timezone

        return self.filter(models.Q(until__isnull=True) | models.Q(until__gt=now or timezone.now()))

    def expired(self, now=None):
        from django.utils import timezone

        return self.filter(until__isnull=False, until__lte=now or timezone.now())


class BranchProductStop(models.Model):
    """
    Shu filialda stop-listdagi taom.
    manual=False — masalliq tugagani uchun avtomatik; kirim qilinganda o'zi o'chadi.
    manual=True — menejer qo'lda to'xtatgan ("Menyu va narxlar" bo'limi): sababi va muddati bilan
    (until — masalan, kun oxirigacha; bo'sh — qo'lda qaytarilguncha).
    """

    branch = models.ForeignKey("branches.Branch", on_delete=models.CASCADE, related_name="product_stops", verbose_name="Filial")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="branch_stops", verbose_name="Taom")
    manual = models.BooleanField("Qo'lda", default=False, help_text="Menejer qo'lda to'xtatgan — ombor kirimi uni qaytarmaydi.")
    reason = models.CharField("Sababi", max_length=120, blank=True)
    until = models.DateTimeField("Qachongacha", null=True, blank=True, help_text="Bo'sh — qo'lda qaytarilguncha.")
    created_by = models.ForeignKey(
        "accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Kim to'xtatdi",
    )

    objects = BranchProductStopQuerySet.as_manager()
    created_at = models.DateTimeField("Qachondan", auto_now_add=True)

    class Meta:
        verbose_name = "Filial stop-listi"
        verbose_name_plural = "Filial stop-listi"
        constraints = [models.UniqueConstraint(fields=["branch", "product"], name="unique_branch_product_stop")]

    def __str__(self):
        return f"{self.branch} · {self.product}"
