"""
Tarjima fayllari bilan ishlash — GNU gettext o'rnatmasdan (Windows uchun qulay).

    python tools/i18n.py extract   # shablon, JS va Python'dagi matnlarni locale/*/LC_MESSAGES/*.po ga yig'adi
    python tools/i18n.py compile   # .po → .mo (Django shu fayllarni o'qiydi)
    python tools/i18n.py status    # har bir til uchun nechta matn tarjima qilinmagan

Asl tili — inglizcha (msgid). uz va ru tarjimalari .po fayllarda saqlanadi; en .po avtomatik
msgstr = msgid bilan to'ldiriladi (aks holda Django inglizcha sahifada asosiy til — o'zbekchaga qaytadi).

GNU gettext o'rnatilgan bo'lsa, odatiy `manage.py makemessages / compilemessages` ham ishlaydi.
"""
import re
import sys
from pathlib import Path

import polib

ROOT = Path(__file__).resolve().parents[1]
LOCALE = ROOT / "locale"
LANGS = ["uz", "ru", "en"]
SOURCE_LANG = "en"

STR = r"""(?P<q>["'])(?P<s>(?:\\.|(?!(?P=q)).)*)(?P=q)"""

# {% translate "Text" %}, {% translate 'Text' context "ctx" %}, {% trans "Text" %}
RE_TPL_TRANS = re.compile(r"""\{%\s*(?:translate|trans)\s+""" + STR + r"""(?:\s+context\s+(?P<cq>["'])(?P<ctx>.*?)(?P=cq))?[^%]*%\}""")
# {% blocktranslate ... %}Text {{ var }}{% endblocktranslate %}
RE_TPL_BLOCK = re.compile(
    r"""\{%\s*(?:blocktranslate|blocktrans)(?P<args>[^%]*)%\}(?P<body>.*?)\{%\s*(?:endblocktranslate|endblocktrans)\s*%\}""",
    re.S,
)
RE_BLOCK_CTX = re.compile(r"""context\s+(["'])(.*?)\1""")
RE_BLOCK_VAR = re.compile(r"\{\{\s*(\w+)\s*\}\}")
# {{ _("Text") }} shablon ichida
RE_TPL_UNDERSCORE = re.compile(r"""\b_\(\s*""" + STR + r"""\s*\)""")
# JS: gettext("..."), t("..."), tf("...", ...)  — app.js va shablondagi Alpine ifodalari
RE_JS = re.compile(r"""(?<![\w.$])(?:gettext|t|tf)\(\s*""" + STR)
# Python: _("..."), gettext("..."), gettext_lazy("...")
RE_PY = re.compile(r"""(?<![\w.])(?:_|gettext|gettext_lazy|ngettext)\(\s*""" + STR)


def unescape(s: str) -> str:
    return re.sub(r"\\(.)", r"\1", s)


def add(found: dict, msgid: str, ctx: str | None, where: str):
    if msgid.strip():
        found.setdefault((ctx, msgid), set()).add(where)


def extract_templates(django: dict, djangojs: dict):
    for path in sorted((ROOT / "templates").rglob("*.html")) + sorted((ROOT / "templates").rglob("*.txt")):
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        for m in RE_TPL_TRANS.finditer(text):
            add(django, unescape(m["s"]), m["ctx"], rel)
        for m in RE_TPL_BLOCK.finditer(text):
            ctx = RE_BLOCK_CTX.search(m["args"])
            # Django blocktranslate: "%" → "%%", {{ var }} → %(var)s
            body = m["body"].replace("%", "%%")
            body = RE_BLOCK_VAR.sub(lambda v: f"%({v[1]})s", body)
            add(django, body, ctx[2] if ctx else None, rel)
        for m in RE_TPL_UNDERSCORE.finditer(text):
            add(django, unescape(m["s"]), None, rel)
        # Alpine atributlaridagi gettext('...') — brauzerda bajariladi → djangojs
        for m in re.finditer(r"""(?<![\w.$])gettext\(\s*""" + STR, text):
            add(djangojs, unescape(m["s"]), None, rel)


def extract_js(djangojs: dict):
    for path in sorted((ROOT / "static" / "js").glob("*.js")):
        rel = path.relative_to(ROOT).as_posix()
        for m in RE_JS.finditer(path.read_text(encoding="utf-8")):
            add(djangojs, unescape(m["s"]), None, rel)


def extract_python(django: dict):
    for path in sorted((ROOT / "apps").rglob("*.py")):
        if "migrations" in path.parts:
            continue
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        if "gettext" not in text:
            continue
        for m in RE_PY.finditer(text):
            add(django, unescape(m["s"]), None, rel)


def write_po(lang: str, domain: str, found: dict):
    path = LOCALE / lang / "LC_MESSAGES" / f"{domain}.po"
    path.parent.mkdir(parents=True, exist_ok=True)
    old = polib.pofile(str(path)) if path.exists() else None
    existing = {(e.msgctxt, e.msgid): e for e in old} if old else {}

    po = polib.POFile(wrapwidth=0)
    po.metadata = {
        "Project-Id-Version": "PizzaShop",
        "Language": lang,
        "MIME-Version": "1.0",
        "Content-Type": "text/plain; charset=UTF-8",
        "Content-Transfer-Encoding": "8bit",
        "Plural-Forms": "nplurals=2; plural=(n != 1);" if lang != "ru" else
        "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    }
    for (ctx, msgid), places in sorted(found.items(), key=lambda kv: (sorted(kv[1])[0], kv[0][1])):
        prev = existing.get((ctx, msgid))
        msgstr = prev.msgstr if prev else ""
        if lang == SOURCE_LANG and not msgstr:
            msgstr = msgid
        po.append(polib.POEntry(
            msgid=msgid, msgstr=msgstr, msgctxt=ctx,
            occurrences=[(p, "") for p in sorted(places)],
        ))
    po.save(str(path))
    missing = sum(1 for e in po if not e.msgstr)
    print(f"  {path.relative_to(ROOT)}: {len(po)} ta matn, tarjima qilinmagan: {missing}")


def extract():
    django, djangojs = {}, {}
    extract_templates(django, djangojs)
    extract_python(django)
    extract_js(djangojs)
    for lang in LANGS:
        write_po(lang, "django", django)
        write_po(lang, "djangojs", djangojs)


def compile_():
    for po_path in sorted(LOCALE.rglob("*.po")):
        po = polib.pofile(str(po_path))
        po.save_as_mofile(str(po_path.with_suffix(".mo")))
        print(f"  {po_path.relative_to(ROOT)} -> .mo ({po.percent_translated()}% tarjima qilingan)")


def status():
    for po_path in sorted(LOCALE.rglob("*.po")):
        po = polib.pofile(str(po_path))
        untranslated = po.untranslated_entries()
        print(f"{po_path.relative_to(ROOT)}: {len(untranslated)} ta tarjima qilinmagan")
        for e in untranslated[:20]:
            print(f"    - {e.msgid[:90]}")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows konsoli (cp1251)
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"extract": extract, "compile": compile_, "status": status}.get(cmd, lambda: print(__doc__))()
