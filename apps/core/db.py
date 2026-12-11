"""Ma'lumotlar bazasi yordamchilari."""
from contextlib import contextmanager

from django.db import transaction


@contextmanager
def atomic_all():
    """
    Bitta tranzaksiya (masalan buyurtma + mijozning bonus balansi). Loyiha avval ikki bazada ishlagan —
    nom chaqiruvchi joylar o'zgarmasligi uchun saqlangan; endi oddiy transaction.atomic().
    """
    with transaction.atomic():
        yield
