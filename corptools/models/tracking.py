# Standard Library
from datetime import timedelta

# Django
from django.db import models

# Alliance Auth
from allianceauth.authentication.models import CharacterOwnership

from .audits import CorptoolsConfiguration

TRACKING_INTERVAL_SECONDS = 60
TRACKING_MAX_GAP = timedelta(seconds=90)
VIEW_CHARACTER_TRACKING = "corptools.view_character_tracking"


def tracking_roster():
    group_id = CorptoolsConfiguration.objects.filter(pk=CorptoolsConfiguration.singleton_instance_id).values_list(
        "character_tracking_group_id", flat=True,
    ).first()
    if group_id is None:
        return CharacterOwnership.objects.none()
    return CharacterOwnership.objects.filter(
        user__groups=group_id, user__is_active=True,
        character__characteraudit__isnull=False,
    )


class CharacterTrackingObservation(models.Model):
    ownership = models.ForeignKey(CharacterOwnership, on_delete=models.CASCADE)
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    # Store ESI IDs independently of SDE imports. A null system marks an offline check.
    system_id = models.PositiveIntegerField(null=True)
    ship_type_id = models.PositiveIntegerField(null=True)
    ship_name = models.CharField(max_length=150, blank=True)

    class Meta:
        default_permissions = ()
        permissions = (
            ("view_character_tracking", "Can view character location and ship tracking"),
        )
        indexes = [
            models.Index(fields=["ownership", "-last_seen"], name="ct_tracking_pilot_last_idx"),
            models.Index(fields=["system_id", "-last_seen"], name="ct_tracking_system_last_idx"),
            models.Index(fields=["-last_seen"], name="ct_tracking_last_idx"),
        ]


class CharacterTrackingInitialLocation(models.Model):
    ownership = models.OneToOneField(
        CharacterOwnership, on_delete=models.CASCADE, related_name="tracking_initial_location",
    )
    captured_at = models.DateTimeField()
    system_id = models.PositiveIntegerField()
    ship_type_id = models.PositiveIntegerField()
    ship_name = models.CharField(max_length=150, blank=True)

    class Meta:
        default_permissions = ()
