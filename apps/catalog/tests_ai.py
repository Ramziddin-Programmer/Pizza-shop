"""3-bosqich: ta'm teglari va AI tavsiya tizimi."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation

from apps.orders.models import Order, OrderItem

from .models import Category, Favorite, Product, ProductReview, ProductSize, RecipeItem, Tag
from .recommend import recommend
from .tagging import auto_tag, tags_for

User = get_user_model()


class TaggingTests(TestCase):
    def test_rules_use_name_category_recipe_not_common_description(self):
        common = "Filling: onion, tomato, mushrooms, cheese, olives"
        self.assertEqual(tags_for(["Go'shtli", "Мясная"], [common], ["meat"], ["Xamir", "Pomidor sousi", "Motsarella", "Pepperoni"]), {"meat"})
        self.assertEqual(tags_for(["Diablo"], ["achchiq qalampir, tovuq"], ["meat"], []), {"meat", "spicy", "chicken"})
        self.assertIn("cheese", tags_for(["4 Cheese"], ["mozzarella, parmesan, cheddar, dor blue"], ["vegetarian"], []))
        # "помидор" ichidagi "мид" — dengiz mahsuloti emas
        self.assertNotIn("seafood", tags_for(["Italyan"], ["лук, помидоры, сыр"], [], []))

    def test_auto_tag_keeps_manual_tags(self):
        cat = Category.objects.create(slug="meat", name_uz="Go'shtli", name_en="Meat")
        p = Product.objects.create(slug="x", name_uz="Pepperoni", name_en="Pepperoni", category=cat, image="p.webp")
        manual = Product.objects.create(slug="y", name_uz="Maxsus", name_en="Special", category=cat, image="p.webp")
        veg = Tag.objects.create(slug="custom", name="Custom")
        manual.tags.add(veg)
        auto_tag(Product, Tag, RecipeItem)
        self.assertEqual(set(p.tags.values_list("slug", flat=True)), {"meat"})
        self.assertEqual(list(manual.tags.values_list("slug", flat=True)), ["custom"])
        self.assertEqual(Tag.objects.count(), 8)  # 7 ta standart + custom


class RecommendationTests(TestCase):
    def setUp(self):
        translation.activate("en")
        self.cat = Category.objects.create(slug="pizza", name_uz="Pitsa", name_en="Pizza")
        # 7 ta standart teg data-migratsiyada yaratiladi (catalog/0006)
        self.tags = {s: Tag.objects.get(slug=s) for s in ("meat", "spicy", "cheese", "veggie")}

        def pizza(slug, name, tags, popular=False, price=80000):
            p = Product.objects.create(slug=slug, name_uz=name, name_en=name, category=self.cat, image="p.webp", is_popular=popular)
            ProductSize.objects.create(product=p, size_cm=28, price=Decimal(price), is_default=True)
            p.tags.add(*[self.tags[t] for t in tags])
            return p

        self.pepperoni = pizza("pep", "Pepperoni", ["meat"])
        self.diablo = pizza("diablo", "Diablo", ["meat", "spicy"])
        self.cheese = pizza("cheese", "Four Cheese", ["cheese"])
        self.veggie = pizza("veg", "Garden", ["veggie"], popular=True)
        self.drink = Product.objects.create(slug="cola", name_uz="Cola", name_en="Cola", category=self.cat, image="c.webp")
        ProductSize.objects.create(product=self.drink, label="0.5 L", price=Decimal(10000), is_default=True)
        self.user = User.objects.create_user("ali", password="x", first_name="Ali")

    def order(self, product, qty=1, days_ago=0, status=Order.Status.DELIVERED, user=None):
        o = Order.objects.create(user=user or self.user, customer_name="Ali", phone="+998901112233", total=1, status=status)
        Order.objects.filter(pk=o.pk).update(created_at=timezone.now() - timedelta(days=days_ago))
        OrderItem.objects.create(order=o, product=product, product_name=product.name, size_label="28 sm", base_price=1, quantity=qty)
        return o

    def test_new_customer_gets_bestseller(self):
        other = User.objects.create_user("b", password="x")
        self.order(self.cheese, qty=5, user=other)
        rec = recommend(self.user)
        self.assertEqual((rec.kind, rec.product), ("popular", self.cheese))
        self.assertEqual(recommend(None).product, self.cheese)  # mehmon ham
        self.assertIn("Four Cheese", rec.text)

    def test_no_sales_falls_back_to_most_popular_flag(self):
        self.assertEqual(recommend(None).product, self.veggie)

    def test_meat_lover_gets_similar_unseen_pizza(self):
        self.order(self.pepperoni, qty=3)
        rec = recommend(self.user)
        self.assertEqual((rec.kind, rec.product), ("personal", self.diablo))
        self.assertEqual(rec.favorite, self.pepperoni)
        self.assertEqual([t.slug for t in rec.tags], ["meat"])
        self.assertIn("Pepperoni", rec.text)
        self.assertIn("Diablo", rec.text)
        self.assertNotEqual(rec.product, self.drink)  # ichimlik emas, pitsa

    def test_already_ordered_pizza_is_penalised(self):
        self.order(self.pepperoni, qty=5)
        self.order(self.diablo, qty=4)
        rec = recommend(self.user)
        # Ikkala go'shtli pitsani ham olgan — kam olingan / yangi variant tanlanadi, sevimlisi emas
        self.assertNotEqual(rec.product, self.pepperoni)

    def test_cancelled_orders_ignored_and_recent_orders_weigh_more(self):
        self.order(self.cheese, qty=10, status=Order.Status.CANCELLED)
        self.order(self.cheese, qty=2, days_ago=400)
        self.order(self.pepperoni, qty=1, days_ago=1)
        rec = recommend(self.user)
        self.assertEqual(rec.favorite, self.pepperoni)
        self.assertEqual(rec.product, self.diablo)

    def test_favorites_and_bad_reviews_shape_taste(self):
        Favorite.objects.create(user=self.user, product=self.diablo)
        rec = recommend(self.user)
        self.assertEqual(rec.kind, "personal")
        self.assertEqual(rec.product, self.pepperoni)  # sevimlisi — Diablo, unga o'xshash: Pepperoni
        o = self.order(self.pepperoni)
        ProductReview.objects.create(user=self.user, product=self.pepperoni, order=o, rating=1)
        self.assertNotEqual(recommend(self.user).product, self.pepperoni)

    def test_unavailable_pizza_is_never_recommended(self):
        self.order(self.pepperoni, qty=3)
        self.diablo.is_available = False
        self.diablo.save()
        self.assertNotEqual(recommend(self.user).product, self.diablo)

    def test_api_and_home_block(self):
        self.order(self.pepperoni, qty=2)
        self.client.force_login(self.user)
        data = self.client.get(reverse("catalog:recommendation")).json()["recommendation"]
        self.assertEqual(data["name"], "Diablo")
        self.assertEqual(data["cartItem"]["productId"], self.diablo.pk)
        self.assertEqual(data["cartItem"]["qty"], 1)
        home = self.client.get(reverse("core:home"))
        self.assertContains(home, 'id="ai-recommendation"')
        self.assertContains(home, "aiRecommendation")
        self.client.logout()
        self.assertEqual(self.client.get(reverse("catalog:recommendation")).json()["recommendation"]["kind"], "popular")

    def test_bot_text(self):
        from bot import texts

        self.order(self.pepperoni, qty=2)
        msg = texts.recommendation(recommend(self.user).to_public())
        self.assertIn("AI tavsiyasi", msg)
        self.assertIn("Diablo", msg)
        self.assertIn("Bozor xiti", texts.recommendation(recommend(None).to_public()))
