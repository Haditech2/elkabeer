import re
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone


def normalize_phone(phone: str) -> str:
    """Normalize Nigerian/international phone numbers for consistent lookup."""
    cleaned = re.sub(r'[^\d+]', '', (phone or '').strip())
    if cleaned.startswith('+234'):
        cleaned = '0' + cleaned[4:].lstrip('0')
    elif cleaned.startswith('234') and len(cleaned) >= 12:
        cleaned = '0' + cleaned[3:].lstrip('0')
    return cleaned


class UserManager(BaseUserManager):
    """Custom manager for phone-first estate user authentication."""

    def create_user(self, phone_number, full_name, street_name, house_number, password=None, **extra_fields):
        if not phone_number:
            raise ValueError('A phone number is required.')
        if not full_name:
            raise ValueError('Full name is required.')
        if not street_name:
            raise ValueError('Street name is required.')
        if not house_number:
            raise ValueError('House number is required.')

        normalized_phone = normalize_phone(phone_number)
        email = extra_fields.get('email')
        if email:
            extra_fields['email'] = self.normalize_email(email)
        else:
            extra_fields['email'] = None

        user = self.model(
            phone_number=normalized_phone,
            full_name=full_name.strip(),
            street_name=street_name.strip(),
            house_number=house_number.strip(),
            **extra_fields,
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, phone_number, full_name, street_name, house_number, password=None, **extra_fields):
        extra_fields.setdefault('role', User.Role.SUPER_ADMIN)
        extra_fields.setdefault('approval_status', User.ApprovalStatus.APPROVED)
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_financial_officer', True)
        return self.create_user(phone_number, full_name, street_name, house_number, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """Estate member, committee head, financial officer, or estate administrator."""

    class PropertyRelationship(models.TextChoices):
        RESIDENT_OWNER = 'resident_owner', 'Resident house owner'
        NON_RESIDENT_LANDLORD = 'non_resident_landlord', 'Landlord who does not live in the estate'
        TENANT = 'tenant', 'Tenant'

    class Role(models.TextChoices):
        SUPER_ADMIN = 'super_admin', 'Super Admin'
        ESTATE_CHAIRMAN = 'estate_chairman', 'Second Super Admin (Estate Chairman)'
        COMMITTEE_HEAD = 'committee_head', 'Committee Head'
        MEMBER = 'member', 'Member'

    class ApprovalStatus(models.TextChoices):
        PENDING = 'pending', 'Pending Approval'
        NEEDS_CORRECTION = 'needs_correction', 'Requires Correction'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'

    full_name = models.CharField(max_length=150)
    phone_number = models.CharField(max_length=25, unique=True)
    email = models.EmailField(blank=True, null=True, unique=True)
    profile_photo = models.ImageField(upload_to='profiles/', null=True, blank=True)

    street_name = models.CharField(max_length=120)
    house_number = models.CharField(max_length=40)
    property_relationship = models.CharField(
        max_length=30,
        choices=PropertyRelationship.choices,
        default=PropertyRelationship.RESIDENT_OWNER,
    )
    landlord_user = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='tenant_residents',
        help_text='Linked verified landlord or property owner for tenant accounts.',
    )
    assigned_room = models.ForeignKey(
        'PropertyRoom',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='tenants',
        help_text='Specific room or unit assigned to this tenant under their landlord.',
    )
    landlord_name = models.CharField(max_length=150, blank=True)
    landlord_phone = models.CharField(max_length=25, blank=True)
    household_size = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text='Number of people living in the household.',
    )

    role = models.CharField(max_length=30, choices=Role.choices, default=Role.MEMBER)
    is_financial_officer = models.BooleanField(
        default=False,
        help_text='Authorised to review forwarded funding requests and reconcile payments.',
    )
    financial_title = models.CharField(
        max_length=80,
        blank=True,
        help_text='Optional designation e.g. Estate Financial Secretary or Estate Treasurer.',
    )
    is_security_officer = models.BooleanField(
        default=False,
        help_text='Authorised to operate the Security Module, verify gate codes, and log incidents.',
    )
    security_post = models.CharField(
        max_length=80,
        blank=True,
        help_text='Optional security post e.g. Main Gate Guard or Night Patrol Lead.',
    )

    approval_status = models.CharField(
        max_length=20,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.PENDING,
    )
    approved_by = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='approved_registrations',
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = 'phone_number'
    REQUIRED_FIELDS = ['full_name', 'street_name', 'house_number']

    class Meta:
        ordering = ['-date_joined']

    def __str__(self):
        return f'{self.full_name} ({self.residence_label})'

    def save(self, *args, **kwargs):
        self.phone_number = normalize_phone(self.phone_number)
        if self.email == '':
            self.email = None
        if self.assigned_room_id and self.property_relationship == self.PropertyRelationship.TENANT:
            room = self.assigned_room
            self.landlord_user = room.landlord
            self.landlord_name = room.landlord.full_name
            self.landlord_phone = room.landlord.phone_number
            self.street_name = room.street_name or room.landlord.street_name
            self.house_number = room.house_number or room.landlord.house_number
        elif self.landlord_user_id and self.property_relationship == self.PropertyRelationship.TENANT:
            if not self.landlord_name:
                self.landlord_name = self.landlord_user.full_name
            if not self.landlord_phone:
                self.landlord_phone = self.landlord_user.phone_number
        if self.landlord_phone:
            self.landlord_phone = normalize_phone(self.landlord_phone)
        super().save(*args, **kwargs)

    @property
    def is_estate_admin(self) -> bool:
        return self.role in (self.Role.SUPER_ADMIN, self.Role.ESTATE_CHAIRMAN) or self.is_superuser

    @property
    def is_approved_member(self) -> bool:
        return self.approval_status == self.ApprovalStatus.APPROVED or self.is_estate_admin

    @property
    def can_review_finances(self) -> bool:
        return self.is_estate_admin or self.is_financial_officer

    @property
    def can_access_security(self) -> bool:
        return (
            self.is_estate_admin
            or self.is_security_officer
            or self.headed_committees.filter(name__iexact='Security').exists()
        )

    @property
    def residence_label(self) -> str:
        if self.assigned_room_id:
            return f'House {self.house_number} ({self.assigned_room.room_name}), {self.street_name}'
        return f'House {self.house_number}, {self.street_name}'

    @property
    def is_landlord_or_owner(self) -> bool:
        return self.property_relationship in (
            self.PropertyRelationship.RESIDENT_OWNER,
            self.PropertyRelationship.NON_RESIDENT_LANDLORD,
        )

    @property
    def paystack_email(self) -> str:
        if self.email:
            return self.email
        digits = re.sub(r'\D', '', self.phone_number) or str(self.pk or 'resident')
        return f'{digits}@members.elkabirestate.ng'

    @property
    def role_summary(self) -> str:
        base = self.get_role_display()
        extras = []
        if self.is_financial_officer:
            extras.append(self.financial_title or 'Financial Officer')
        if self.is_security_officer:
            extras.append(self.security_post or 'Security Personnel')
        if extras and not self.is_estate_admin:
            return f'{base}, ' + ', '.join(extras)
        return base


class PropertyRoom(models.Model):
    """Available or occupied room/unit belonging to a verified landlord or property owner."""

    landlord = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='property_rooms',
    )
    room_name = models.CharField(
        max_length=80,
        help_text='Room or unit label, e.g. Room 1, Flat A, Boys Quarters.',
    )
    street_name = models.CharField(max_length=120, blank=True)
    house_number = models.CharField(max_length=40, blank=True)
    description = models.CharField(max_length=200, blank=True)
    is_available = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['landlord__full_name', 'room_name']
        constraints = [
            models.UniqueConstraint(
                fields=['landlord', 'room_name'],
                name='unique_room_per_landlord',
            )
        ]

    def save(self, *args, **kwargs):
        if self.landlord_id:
            if not self.street_name:
                self.street_name = self.landlord.street_name
            if not self.house_number:
                self.house_number = self.landlord.house_number
        self.room_name = ' '.join((self.room_name or '').strip().split())
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.room_name} — House {self.house_number}, {self.street_name} ({self.landlord.full_name})'

    @property
    def residence_label(self) -> str:
        return f'{self.room_name}, House {self.house_number}, {self.street_name}'

    @property
    def active_tenant(self):
        return (
            self.tenants.filter(is_active=True)
            .exclude(approval_status=User.ApprovalStatus.REJECTED)
            .order_by('-date_joined')
            .first()
        )

    @property
    def is_truly_available(self) -> bool:
        return self.is_available and self.active_tenant is None

    def release_if_unoccupied(self):
        if self.active_tenant is None and not self.is_available:
            self.is_available = True
            self.save(update_fields=['is_available', 'updated_at'])
