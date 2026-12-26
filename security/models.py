from django.conf import settings
from django.db import models
from django.utils import timezone


class GateAccessCode(models.Model):
    """Time-bound access pass codes for entering El-Kabir Police Housing Estate."""

    class PassType(models.TextChoices):
        VISITOR = 'visitor', 'Visitor / Guest Pass'
        DELIVERY = 'delivery', 'Delivery / Dispatch Rider'
        ARTISAN = 'artisan', 'Artisan / Service Technician'
        RESIDENT_HOUSEHOLD = 'resident_household', 'Resident / Household Member Pass'

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        USED = 'used', 'Checked In (Used)'
        REVOKED = 'revoked', 'Revoked'
        EXPIRED = 'expired', 'Expired'

    code = models.CharField(max_length=16, unique=True)
    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gate_codes',
    )
    pass_type = models.CharField(max_length=24, choices=PassType.choices, default=PassType.VISITOR)
    visitor_name = models.CharField(max_length=150)
    visitor_phone = models.CharField(max_length=25, blank=True)
    vehicle_plate = models.CharField(max_length=30, blank=True)
    purpose = models.CharField(max_length=200, blank=True)

    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField()
    is_single_use = models.BooleanField(default=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='verified_gate_codes',
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    checked_out_at = models.DateTimeField(null=True, blank=True)
    gate_notes = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.code} — {self.visitor_name} ({self.member.residence_label})'

    @property
    def effective_status(self) -> str:
        if self.status == self.Status.ACTIVE and self.valid_until < timezone.now():
            return self.Status.EXPIRED
        return self.status

    @property
    def is_currently_valid(self) -> bool:
        now = timezone.now()
        return self.status == self.Status.ACTIVE and self.valid_from <= now <= self.valid_until


class SecurityIncident(models.Model):
    """Gatehouse and estate patrol security incidents logged by security personnel or admins."""

    class Category(models.TextChoices):
        GATE_BREACH = 'gate_breach', 'Gate / Access Control Incident'
        SUSPICIOUS_ACTIVITY = 'suspicious_activity', 'Suspicious Activity'
        VISITOR_DISPUTE = 'visitor_dispute', 'Visitor Verification Issue'
        PATROL_OBSERVATION = 'patrol_observation', 'Patrol Observation'
        EMERGENCY = 'emergency', 'Emergency Response'
        OTHER = 'other', 'Other Security Matter'

    class Severity(models.TextChoices):
        LOW = 'low', 'Low'
        MEDIUM = 'medium', 'Medium'
        HIGH = 'high', 'High'
        CRITICAL = 'critical', 'Critical'

    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        INVESTIGATING = 'investigating', 'Investigating'
        RESOLVED = 'resolved', 'Resolved'

    incident_code = models.CharField(max_length=32, unique=True, blank=True)
    title = models.CharField(max_length=180)
    category = models.CharField(max_length=30, choices=Category.choices, default=Category.GATE_BREACH)
    severity = models.CharField(max_length=20, choices=Severity.choices, default=Severity.MEDIUM)
    location = models.CharField(max_length=140, help_text='e.g. Main Gatehouse, Peace Avenue, East Perimeter')
    description = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)

    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reported_security_incidents',
    )
    resolution_notes = models.TextField(blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='resolved_security_incidents',
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        if is_new and not self.incident_code:
            self.incident_code = f'SEC-{self.created_at.strftime("%Y")}-{self.pk:04d}'
            SecurityIncident.objects.filter(pk=self.pk).update(incident_code=self.incident_code)

    def __str__(self):
        return f'{self.incident_code} — {self.title}'


class GateShiftLog(models.Model):
    """Gatehouse shift and patrol handover notes."""

    class ShiftType(models.TextChoices):
        DAY_GATE = 'day_gate', 'Day Gate Duty'
        NIGHT_GATE = 'night_gate', 'Night Gate Duty'
        ROVING_PATROL = 'roving_patrol', 'Estate Roving Patrol'

    officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gate_shift_logs',
    )
    shift_type = models.CharField(max_length=20, choices=ShiftType.choices, default=ShiftType.DAY_GATE)
    checkpoint_summary = models.TextField()
    logged_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-logged_at']

    def __str__(self):
        return f'{self.get_shift_type_display()} — {self.officer.full_name}'
