"""Xodimlar paneli qobig'i uchun: {% panel_menu as pm %} — rolga qarab chap menyu (apps/dashboard/menu.py)."""
from django import template

from apps.dashboard.menu import menu_for

register = template.Library()


@register.simple_tag(takes_context=True)
def panel_menu(context):
    request = context.get("request")
    if request is None or not request.user.is_authenticated:
        return {"home": None, "groups": [], "badge": "", "current": None}
    return menu_for(request.user, request.path)
