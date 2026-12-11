from django import forms
from django.utils.translation import gettext_lazy as _

from apps.orders.models import WEEKDAY_CHOICES, HappyHour, Order, PromoBroadcast

INPUT = "auth-input"
DARK = INPUT + " [color-scheme:dark]"  # sana/vaqt tanlagichi to'q rangda


class HappyHourForm(forms.ModelForm):
    weekdays = forms.TypedMultipleChoiceField(
        label=_("Days of the week"), choices=WEEKDAY_CHOICES, coerce=int, required=False,
        widget=forms.CheckboxSelectMultiple, help_text=_("Leave empty — every day"),
    )
    order_types = forms.MultipleChoiceField(
        label=_("Order types"), choices=Order.DeliveryType.choices, required=False,
        widget=forms.CheckboxSelectMultiple, help_text=_("Leave empty — all order types"),
    )

    class Meta:
        model = HappyHour
        fields = ("title", "discount_percent", "start_time", "end_time", "weekdays", "order_types", "starts_on", "ends_on", "branch")
        labels = {
            "title": _("Title"),
            "discount_percent": _("Discount (%)"),
            "start_time": _("From"),
            "end_time": _("Until"),
            "starts_on": _("Valid from (date)"),
            "ends_on": _("Valid until (date)"),
            "branch": _("Branch"),
        }
        widgets = {
            "title": forms.TextInput(attrs={"class": INPUT, "placeholder": "Lunch time −20%"}),
            "discount_percent": forms.NumberInput(attrs={"class": INPUT, "min": 1, "max": 90}),
            "start_time": forms.TimeInput(attrs={"class": DARK, "type": "time"}, format="%H:%M"),
            "end_time": forms.TimeInput(attrs={"class": DARK, "type": "time"}, format="%H:%M"),
            "starts_on": forms.DateInput(attrs={"class": DARK, "type": "date"}, format="%Y-%m-%d"),
            "ends_on": forms.DateInput(attrs={"class": DARK, "type": "date"}, format="%Y-%m-%d"),
        }

    def clean(self):
        data = super().clean()
        if data.get("start_time") and data.get("start_time") == data.get("end_time"):
            self.add_error("end_time", _("End time must differ from start time"))
        if data.get("starts_on") and data.get("ends_on") and data["ends_on"] < data["starts_on"]:
            self.add_error("ends_on", _("End date is before start date"))
        return data


class BroadcastForm(forms.ModelForm):
    audience = forms.ChoiceField(label=_("Who receives it"), choices=PromoBroadcast.Audience.choices, widget=forms.RadioSelect)

    class Meta:
        model = PromoBroadcast
        fields = ("audience", "message", "min_orders", "abandoned_hours", "branch")
        labels = {
            "audience": _("Who receives it"),
            "message": _("Message"),
            "min_orders": _("Regular customer: at least N delivered orders"),
            "abandoned_hours": _("Abandoned cart: untouched for at least N hours"),
            "branch": _("Branch"),
        }
        widgets = {
            "audience": forms.RadioSelect,
            "message": forms.Textarea(attrs={
                "class": INPUT + " h-32 py-3", "maxlength": 3500,
                "placeholder": "{name}, savatchangizdagi {cart} sizni kutyapti! Bugun 12:00–15:00 da −20% 🍕",
            }),
            "min_orders": forms.NumberInput(attrs={"class": INPUT, "min": 1, "max": 100}),
            "abandoned_hours": forms.NumberInput(attrs={"class": INPUT, "min": 1, "max": 720}),
        }


def scope_branch_field(form, user):
    """
    Filial maydoni: Super Admin — tanlaydi (bo'sh — barcha filiallar); menejer — maydon yo'q, faqat o'z filiali
    (view uni majburan qo'yadi).
    """
    from apps.branches.models import Branch

    if user.is_super_admin:
        field = form.fields["branch"]
        field.queryset = Branch.objects.all()
        field.required = False
        field.empty_label = _("All branches")
        field.widget.attrs.setdefault("class", INPUT)
    else:
        form.fields.pop("branch", None)
    return form
