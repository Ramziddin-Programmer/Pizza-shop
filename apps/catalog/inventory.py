"""
Masalliqlar qoldig'i — HAR FILIALDA ALOHIDA (IngredientStock) va avtomatik stop-list (BranchProductStop).

  - Retsept (RecipeItem): taomning bitta porsiyasiga ketadigan masalliq, masalan "Pepperoni 28 sm — pomidor 300 g".
  - Oshpaz buyurtmani tayyorlay boshlaganda (Order → "Tayyorlanmoqda" yoki undan keyingi holat) retsept bo'yicha
    masalliqlar BUYURTMA FILIALI omboridan ayriladi — faqat bir marta (Order.stock_deducted).
  - Masalliq tugasa (qoldiq ≤ 0): uni retseptida ishlatadigan taomlar SHU FILIALDA stop-listga tushadi,
    filial xodimlariga Telegram xabari boradi (har masalliq uchun bir marta — tugagan paytda).
  - Kirim (restock) / inventarizatsiyadan keyin filial stop-listi qayta hisoblanadi: masalliqlari yetarli taomlar
    menyuga o'zi qaytadi. Qo'lda (Product.is_available / Ingredient.is_available) qo'yilgan stop-listga tegilmaydi.
  - Buyurtma berishda (checkout_problem) filial qoldig'i — hali tayyorlanmagan buyurtmalarga "band" qilingani
    ayirilgan holda — tekshiriladi: yetmasa buyurtma qabul qilinmaydi (qoldiqdan ortiq sotilmaydi).
"""
import logging
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)
ZERO = Decimal(0)


# ---------------------------------------------------------------- Retsept bo'yicha sarf

def _consumption(rows) -> dict:
    """
    rows: [(product_id, size_id | None, half_product_id | None, half_size_id | None, qty, extra_ids)]
    → {ingredient_id: miqdor}. Yarim-yarim — har yarmining retseptidan 0.5 porsiya; kombo — tarkibidagi taomlar.
    """
    from .models import ComboItem, Ingredient, ProductSize, RecipeItem

    top_ids = {r[0] for r in rows if r[0]}
    combos = defaultdict(list)
    for ci in ComboItem.objects.filter(combo_id__in=top_ids):
        combos[ci.combo_id].append(ci)
    product_ids = set(top_ids) | {r[2] for r in rows if r[2]} | {ci.item_id for cis in combos.values() for ci in cis}
    default_size = {}
    for s in sorted(ProductSize.objects.filter(product_id__in=product_ids), key=lambda x: (not x.is_default, x.size_cm or 0, x.pk)):
        default_size.setdefault(s.product_id, s.pk)

    portions = []  # (taom, o'lcham, porsiya soni)
    for product_id, size_id, half_id, half_size_id, qty, _extras in rows:
        if not product_id:
            continue
        if combos.get(product_id):
            for ci in combos[product_id]:
                portions.append((ci.item_id, ci.size_id or default_size.get(ci.item_id), Decimal(qty * ci.quantity)))
        elif half_id:
            half = Decimal(qty) / 2
            portions.append((product_id, size_id, half))
            portions.append((half_id, half_size_id, half))
        else:
            portions.append((product_id, size_id, Decimal(qty)))

    recipe = defaultdict(list)
    for r in RecipeItem.objects.filter(product_id__in=product_ids):
        recipe[r.product_id].append(r)
    need = defaultdict(lambda: ZERO)
    for product_id, size_id, count in portions:
        lines = recipe.get(product_id, [])
        specific = {r.ingredient_id for r in lines if r.size_id and r.size_id == size_id}
        for r in lines:
            if r.size_id is None and r.ingredient_id in specific:
                continue  # o'lchamga alohida qator ustun turadi
            if r.size_id is not None and r.size_id != size_id:
                continue
            need[r.ingredient_id] += r.quantity * count

    extra_ids = {x for r in rows for x in r[5]}
    extra_portion = dict(Ingredient.objects.filter(pk__in=extra_ids).values_list("pk", "extra_portion"))
    for _p, _s, _h, _hs, qty, extras in rows:
        for x in extras:
            if extra_portion.get(x):
                need[x] += extra_portion[x] * qty
    return dict(need)


def order_consumption(order) -> dict:
    """{ingredient_id: miqdor} — buyurtmadagi barcha taomlar (retsept) va qo'shimcha masalliqlar bo'yicha."""
    from .models import ProductSize

    items = list(order.items.all())
    ids = {i.product_id for i in items if i.product_id} | {i.half_product_id for i in items if i.half_product_id}
    by_label = {(s.product_id, s.display_name): s.pk for s in ProductSize.objects.filter(product_id__in=ids)}
    rows = [
        (
            i.product_id,
            by_label.get((i.product_id, i.size_label)),
            i.half_product_id,
            by_label.get((i.half_product_id, i.size_label)) if i.half_product_id else None,
            i.quantity,
            [x.get("id") for x in (i.extras or []) if x.get("id")],
        )
        for i in items
    ]
    return _consumption(rows)


def lines_consumption(lines) -> dict:
    """Savatcha qatorlari (apps.orders.services.Line) bo'yicha sarf — buyurtma berishdan oldin tekshirish uchun."""
    rows = [
        (
            line.product.pk, line.size.pk,
            line.half.pk if line.half else None, line.half_size.pk if line.half_size else None,
            line.qty, [i.pk for i in line.ingredients],
        )
        for line in lines
    ]
    return _consumption(rows)


# ---------------------------------------------------------------- Ayirish va stop-list

def deduct_for_order(order) -> list:
    """Buyurtma filiali omboridan ayiradi (bir marta). Shu buyurtma bilan tugagan masalliqlar ro'yxati."""
    from apps.orders.models import Order

    from .models import IngredientStock

    if order.stock_deducted:
        return []
    if not order.branch_id:
        Order.objects.filter(pk=order.pk).update(stock_deducted=True)
        order.stock_deducted = True
        return []
    need = order_consumption(order)
    with transaction.atomic():
        stocks = {
            s.ingredient_id: s
            for s in IngredientStock.objects.select_for_update().select_related("ingredient")
            .filter(branch_id=order.branch_id, ingredient_id__in=list(need))
        }
        depleted, low = [], []
        for ing_id, qty in need.items():
            s = stocks.get(ing_id)
            if s is None:
                continue  # shu filialda qoldiq hisoblanmaydi
            before = s.stock
            # Parallel buyurtmalar bir-birini "yo'qotmasligi" uchun F() bilan
            IngredientStock.objects.filter(pk=s.pk).update(stock=F("stock") - qty)
            s.stock = before - qty
            if before > 0 >= s.stock:
                depleted.append(s)  # aynan shu buyurtma bilan tugadi — ogohlantirish bir marta
            elif 0 < s.stock <= s.low_stock_threshold < before:
                low.append(s)
        Order.objects.filter(pk=order.pk).update(stock_deducted=True)
        order.stock_deducted = True
        stopped = stop_depleted(order.branch_id, [s.ingredient_id for s in depleted]) if depleted else []
    branch = order.branch
    if depleted:
        names = ", ".join(s.ingredient.name for s in depleted)
        dishes = ", ".join(p.name for p in stopped) or "—"
        _alert(f"⛔️ <b>{branch.name}: masalliq tugadi:</b> {names}\n🚫 Shu filialda stop-listga tushdi: {dishes}")
    if low:
        _alert(f"⚠️ <b>{branch.name}: kam qoldi:</b> " + ", ".join(f"{s.ingredient.name} — {s.stock:g} {s.ingredient.unit}" for s in low))
    return [s.ingredient for s in depleted]


def purge_expired_stops(branch_id=None) -> int:
    """Muddati o'tgan qo'lda stoplarni o'chiradi (o'qishda baribir hisobga olinmaydi — bu tozalash)."""
    from .models import BranchProductStop

    qs = BranchProductStop.objects.expired()
    if branch_id is not None:
        qs = qs.filter(branch_id=branch_id)
    return qs.delete()[0]


def active_stops_by_branch() -> dict:
    """{filial_id: [taom_id, ...]} — brauzerdagi savatcha va menyu uchun (amaldagi stoplar)."""
    from .models import BranchProductStop

    out: dict = {}
    for branch_id, product_id in BranchProductStop.objects.active().values_list("branch_id", "product_id"):
        out.setdefault(branch_id, []).append(product_id)
    return out


def stop_depleted(branch_id, ingredient_ids) -> list:
    """Tugagan masalliqlarni ishlatadigan taomlar shu filialda stop-listga tushadi. Yangi to'xtatilganlar ro'yxati."""
    from .models import BranchProductStop, Product

    if not ingredient_ids:
        return []
    products = list(Product.objects.filter(recipe__ingredient_id__in=list(ingredient_ids)).distinct())
    purge_expired_stops(branch_id)  # muddati o'tgan qo'lda stop avtomatik stopga to'sqinlik qilmasin (unique)
    already = set(BranchProductStop.objects.filter(branch_id=branch_id).values_list("product_id", flat=True))
    new = [p for p in products if p.pk not in already]
    BranchProductStop.objects.bulk_create(
        [BranchProductStop(branch_id=branch_id, product=p) for p in new], ignore_conflicts=True
    )
    return new


def refresh_availability(branch_id) -> list:
    """
    Filial stop-listini qoldiqqa moslaydi: masalliqlari yetarli taomlar qaytadi, tugaganlari to'xtatiladi.
    Qaytgan taomlar ro'yxati. Qo'lda qo'yilgan (umumiy) stop-listga tegilmaydi.
    """
    from .models import BranchProductStop, IngredientStock, Product

    empty = set(IngredientStock.objects.filter(branch_id=branch_id, stock__lte=0).values_list("ingredient_id", flat=True))
    stop_depleted(branch_id, empty)
    # qo'lda qo'yilganlari (menejer) — faqat qo'lda qaytariladi
    stopped = BranchProductStop.objects.filter(branch_id=branch_id, manual=False).select_related("product")
    back_ids = [
        s.product_id for s in stopped.prefetch_related("product__recipe")
        if not any(r.ingredient_id in empty for r in s.product.recipe.all())
    ]
    back = list(Product.objects.filter(pk__in=back_ids))
    BranchProductStop.objects.filter(branch_id=branch_id, manual=False, product_id__in=back_ids).delete()
    return back


def restock(branch, ingredient, amount: Decimal | None = None, *, set_to: Decimal | None = None,
            threshold: Decimal | None = None) -> tuple:
    """
    Filial omboriga kirim (amount qo'shiladi) yoki inventarizatsiya (set_to). threshold — "kam qoldi" chegarasi.
    → (IngredientStock, menyuga qaytgan taomlar).
    """
    from .models import IngredientStock

    with transaction.atomic():
        stock, _created = IngredientStock.objects.select_for_update().get_or_create(branch=branch, ingredient=ingredient)
        if set_to is not None:
            IngredientStock.objects.filter(pk=stock.pk).update(stock=set_to)
        elif amount:
            IngredientStock.objects.filter(pk=stock.pk).update(stock=F("stock") + amount)
        if threshold is not None:
            IngredientStock.objects.filter(pk=stock.pk).update(low_stock_threshold=threshold)
        stock.refresh_from_db()
        return stock, refresh_availability(branch.pk)


# ---------------------------------------------------------------- Buyurtma berishda tekshiruv

def reserved_for_branch(branch_id, exclude_order_id=None) -> dict:
    """Filialdagi hali tayyorlanmagan (qoldiqdan ayrilmagan) faol buyurtmalarga kerak masalliqlar — "band" qism."""
    from apps.orders.models import Order

    reserved = defaultdict(lambda: ZERO)
    open_orders = (
        Order.objects.filter(branch_id=branch_id, stock_deducted=False)
        .exclude(status__in=Order.CLOSED_STATUSES).prefetch_related("items")
    )
    if exclude_order_id:
        open_orders = open_orders.exclude(pk=exclude_order_id)
    for order in open_orders:
        for ing_id, qty in order_consumption(order).items():
            reserved[ing_id] += qty
    return reserved


def checkout_problem(branch, lines) -> str | None:
    """
    Buyurtma shu filialda tayyorlanadimi: taom filial stop-listida emasmi va masalliqlar (band qilinganlarini
    hisobga olib) yetadimi. Muammo bo'lsa — mijozga ko'rsatiladigan matn, aks holda None.
    """
    from .models import BranchProductStop, IngredientStock

    if branch is None or not lines:
        return None
    ids = set()
    for line in lines:
        ids.add(line.product.pk)
        if line.half:
            ids.add(line.half.pk)
        ids |= {ci.item_id for ci in line.product.combo_items.all()}
    stop_rows = dict(BranchProductStop.objects.active().filter(branch=branch, product_id__in=ids).values_list("product_id", "manual"))
    stopped = set(stop_rows)
    if stopped:
        names = []
        for line in lines:
            for p in [line.product, line.half] + [ci.item for ci in line.product.combo_items.all()]:
                if p is not None and p.pk in stopped and p.name not in names:
                    names.append(p.name)
        params = {"dishes": ", ".join(f"“{n}”" for n in names), "branch": branch.name}
        if any(stop_rows.values()):  # menejer qo'lda to'xtatgan — sababi masalliq emas
            return _("Sorry, %(dishes)s is temporarily unavailable at branch “%(branch)s”.") % params
        return _("Sorry, %(dishes)s is temporarily unavailable at branch “%(branch)s” (ingredients ran out).") % params

    need = lines_consumption(lines)
    stocks = {s.ingredient_id: s for s in IngredientStock.objects.filter(branch=branch, ingredient_id__in=list(need))}
    if not stocks:
        return None  # bu filialda kerakli masalliqlar hisoblanmaydi
    reserved = reserved_for_branch(branch.pk)
    short = {ing_id for ing_id, qty in need.items() if ing_id in stocks and stocks[ing_id].stock - reserved.get(ing_id, ZERO) < qty}
    if not short:
        return None
    # Mijozga masalliq emas, savatchadagi taom nomi aytiladi
    from .models import RecipeItem

    users = set(RecipeItem.objects.filter(ingredient_id__in=short).values_list("product_id", flat=True))
    dishes = []
    for line in lines:
        for p in [line.product, line.half] + [ci.item for ci in line.product.combo_items.all()]:
            if p is not None and p.pk in users and p.name not in dishes:
                dishes.append(p.name)
    if not dishes:  # faqat qo'shimcha masalliq yetmaydi
        dishes = [stocks[i].ingredient.name for i in short]
    return _("Sorry, branch “%(branch)s” does not have enough ingredients for %(dishes)s right now. "
             "Reduce the quantity or choose another dish.") % {
        "branch": branch.name, "dishes": ", ".join(f"“{n}”" for n in dishes)}


def _alert(text: str):
    from apps.notifications import telegram

    telegram.notify_staff(text)
