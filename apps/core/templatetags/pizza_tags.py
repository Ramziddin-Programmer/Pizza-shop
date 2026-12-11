from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def som(value):
    """65000 -> "65 000 so'm"."""
    try:
        amount = int(Decimal(value))
    except (TypeError, ValueError, InvalidOperation):
        return value
    return f"{amount:,}".replace(",", " ") + " so'm"


@register.filter
def num(value):
    """65000 -> "65 000" (so'msiz, kartochkadagi katta raqam uchun)."""
    try:
        amount = int(Decimal(value))
    except (TypeError, ValueError, InvalidOperation):
        return value
    return f"{amount:,}".replace(",", " ")


@register.filter
def jsonld(value):
    """schema.org JSON-LD: <script type="application/ld+json">{{ data|jsonld }}</script> (</script> dan himoyalangan)."""
    import json

    from django.utils.safestring import mark_safe

    text = json.dumps(value, ensure_ascii=False)
    for ch, esc in (("<", "\u003c"), (">", "\u003e"), ("&", "\u0026")):
        text = text.replace(ch, esc)
    return mark_safe(text)


@register.filter
def legal_body(text):
    """Huquqiy hujjat matni: bo'sh qator — xatboshi, "## " — sarlavha, "- " — ro'yxat. HTML har doim ekranlanadi."""
    from django.utils.html import escape
    from django.utils.safestring import mark_safe

    out = []
    for block in str(text or "").replace("\r\n", "\n").split("\n\n"):
        lines = [ln.strip() for ln in block.strip().split("\n") if ln.strip()]
        if not lines:
            continue
        if lines[0].startswith("## "):
            out.append(f'<h2 class="mt-8 text-lg font-bold text-white">{escape(lines[0][3:])}</h2>')
            lines = lines[1:]
        items = [ln for ln in lines if ln.startswith("- ")]
        if items and len(items) == len(lines):
            lis = "".join(f"<li>{escape(ln[2:])}</li>" for ln in items)
            out.append(f'<ul class="mt-3 list-disc space-y-1 pl-5">{lis}</ul>')
        elif lines:
            out.append(f'<p class="mt-3">{escape(" ".join(lines))}</p>')
    return mark_safe("".join(out))
