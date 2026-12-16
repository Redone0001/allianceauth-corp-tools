# Standard Library
from datetime import timezone as dt_timezone

# Third Party
from eve_sde.models import SolarSystem

# Django
from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class UploadForm(forms.Form):
    name = forms.CharField(max_length=255)
    category = forms.CharField(max_length=255, required=False)
    file = forms.FileField()


class TrackingSearchForm(forms.Form):
    system = forms.CharField(
        label=_("Solar system"), max_length=100, required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": _("Name or system ID")}),
        help_text=_("Leave blank to search all systems."),
    )
    start = forms.DateTimeField(
        label=_("From (UTC)"),
        widget=forms.DateTimeInput(attrs={"class": "form-control", "type": "datetime-local", "step": 1}),
    )
    end = forms.DateTimeField(
        label=_("To (UTC)"), required=False,
        widget=forms.DateTimeInput(attrs={"class": "form-control", "type": "datetime-local", "step": 1}),
        help_text=_("Leave blank to search at the From time."),
    )

    def clean_system(self):
        system = self.cleaned_data["system"]
        if not system:
            return None
        if system.isascii() and system.isdecimal() and 0 < int(system) <= 2**31 - 1:
            return int(system)
        system_id = SolarSystem.objects.filter(name__iexact=system).values_list("pk", flat=True).first()
        if system_id is None:
            raise forms.ValidationError(_("Enter the exact solar system name or its numeric ID."))
        return system_id

    def full_clean(self):
        with timezone.override(dt_timezone.utc):
            super().full_clean()

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start"), cleaned.get("end")
        if start and end and end < start:
            self.add_error("end", _("Enter a time at or after the From time."))
        return cleaned
