from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from .models import PropertyRoom, User, normalize_phone


def _validate_profile_photo(photo):
    if photo and getattr(photo, 'size', 0) > 5 * 1024 * 1024:
        raise forms.ValidationError('Profile picture must be 5 MB or smaller.')
    return photo


class EstateLoginForm(forms.Form):
    identifier = forms.CharField(
        label='Phone Number or Email',
        widget=forms.TextInput(
            attrs={
                'placeholder': 'e.g. 0803 123 4567 or name@example.com',
                'autocomplete': 'username',
                'class': 'form-input',
            }
        ),
    )
    password = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(
            attrs={
                'placeholder': 'Enter your password',
                'autocomplete': 'current-password',
                'class': 'form-input',
            }
        ),
    )
    remember_me = forms.BooleanField(
        required=False,
        initial=True,
        label='Save my login (keep me signed in)',
    )

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean_profile_photo(self):
        return _validate_profile_photo(self.cleaned_data.get('profile_photo'))

    def clean(self):
        cleaned = super().clean()
        identifier = cleaned.get('identifier', '').strip()
        password = cleaned.get('password', '')
        if identifier and password:
            self.user_cache = authenticate(self.request, username=identifier, password=password)
            if self.user_cache is None:
                # Provide specific guidance if matching account is inactive
                if '@' in identifier:
                    matched = User.objects.filter(email__iexact=identifier).first()
                else:
                    matched = User.objects.filter(phone_number=normalize_phone(identifier)).first()
                if matched and matched.check_password(password) and not matched.is_active:
                    raise forms.ValidationError('This account has been deactivated. Contact the Estate Secretariat.')
                raise forms.ValidationError('Invalid phone number/email or password. Check your details and try again.')
        return cleaned

    def get_user(self):
        return self.user_cache


class MemberRegistrationForm(forms.ModelForm):
    landlord_user = forms.ModelChoiceField(
        label='Select Your Landlord / Property Owner',
        queryset=User.objects.none(),
        required=False,
        empty_label='-- Select your landlord --',
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_landlord_user'}),
    )
    assigned_room = forms.ModelChoiceField(
        label='Select Available Room / Unit',
        queryset=PropertyRoom.objects.none(),
        required=False,
        empty_label='-- First select a landlord above --',
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_assigned_room'}),
    )
    password = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={'placeholder': 'Create a strong password', 'class': 'form-input'}),
    )
    confirm_password = forms.CharField(
        label='Confirm Password',
        widget=forms.PasswordInput(attrs={'placeholder': 'Re-enter your password', 'class': 'form-input'}),
    )

    class Meta:
        model = User
        fields = [
            'property_relationship',
            'landlord_user',
            'assigned_room',
            'full_name',
            'phone_number',
            'email',
            'profile_photo',
            'street_name',
            'house_number',
            'household_size',
        ]
        labels = {
            'full_name': 'Full Name',
            'phone_number': 'Phone Number',
            'email': 'Email Address (Optional)',
            'profile_photo': 'Profile Photo (Optional)',
            'street_name': 'Street Name',
            'house_number': 'House Number',
            'property_relationship': 'I am registering as a',
            'household_size': 'Number of People in Household',
        }
        widgets = {
            'full_name': forms.TextInput(attrs={'placeholder': 'e.g. Inspector Musa Ibrahim', 'class': 'form-input'}),
            'phone_number': forms.TextInput(attrs={'placeholder': 'e.g. 0803 456 7890', 'class': 'form-input'}),
            'email': forms.EmailInput(attrs={'placeholder': 'e.g. musa.ibrahim@example.com', 'class': 'form-input'}),
            'profile_photo': forms.ClearableFileInput(attrs={'class': 'form-input', 'accept': 'image/*'}),
            'street_name': forms.TextInput(
                attrs={
                    'placeholder': 'e.g. Peace Avenue',
                    'class': 'form-input',
                    'list': 'estateStreetList',
                }
            ),
            'house_number': forms.TextInput(
                attrs={
                    'placeholder': 'e.g. 22 or Plot 14',
                    'class': 'form-input',
                }
            ),
            'property_relationship': forms.Select(attrs={'class': 'form-select', 'id': 'id_property_relationship'}),
            'household_size': forms.NumberInput(attrs={'placeholder': 'e.g. 4', 'min': '1', 'max': '50', 'class': 'form-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for req_field in ('full_name', 'phone_number', 'property_relationship'):
            self.fields[req_field].required = True
        self.fields['street_name'].required = False
        self.fields['house_number'].required = False
        self.fields['landlord_user'].queryset = User.objects.filter(
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
            property_relationship__in=[
                User.PropertyRelationship.RESIDENT_OWNER,
                User.PropertyRelationship.NON_RESIDENT_LANDLORD,
            ],
        ).order_by('full_name')
        self.fields['assigned_room'].queryset = PropertyRoom.objects.filter(
            is_available=True,
            landlord__approval_status=User.ApprovalStatus.APPROVED,
            landlord__is_active=True,
        ).select_related('landlord').order_by('room_name')

    def clean_phone_number(self):
        phone = normalize_phone(self.cleaned_data.get('phone_number', ''))
        if len(phone) < 10:
            raise forms.ValidationError('Enter a valid phone number (at least 10 digits).')
        if User.objects.filter(phone_number=phone).exists():
            raise forms.ValidationError('An account with this phone number already exists.')
        return phone

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if not email:
            return None
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email address already exists.')
        return email

    def clean_profile_photo(self):
        return _validate_profile_photo(self.cleaned_data.get('profile_photo'))

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        confirm = cleaned.get('confirm_password')
        if password and confirm and password != confirm:
            self.add_error('confirm_password', 'Passwords do not match.')
        elif password:
            validate_password(password)

        relationship = cleaned.get('property_relationship')
        if relationship == User.PropertyRelationship.TENANT:
            landlord = cleaned.get('landlord_user')
            room = cleaned.get('assigned_room')
            if not landlord:
                self.add_error('landlord_user', 'Please select your landlord.')
            if not room:
                self.add_error('assigned_room', 'Please select an available room from your landlord.')
            elif landlord and room.landlord_id != landlord.pk:
                self.add_error('assigned_room', 'The selected room does not belong to the chosen landlord.')
            elif not room.is_truly_available:
                self.add_error('assigned_room', 'That room is no longer available. Please choose another available room.')
            if room and landlord and room.landlord_id == landlord.pk:
                cleaned['street_name'] = room.street_name or landlord.street_name
                cleaned['house_number'] = room.house_number or landlord.house_number
        else:
            cleaned['landlord_user'] = None
            cleaned['assigned_room'] = None
            cleaned['household_size'] = None
            if not (cleaned.get('street_name') or '').strip():
                self.add_error('street_name', 'Street name is required.')
            if not (cleaned.get('house_number') or '').strip():
                self.add_error('house_number', 'House number is required.')
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.MEMBER
        user.approval_status = User.ApprovalStatus.PENDING
        user.set_password(self.cleaned_data['password'])
        room = self.cleaned_data.get('assigned_room')
        if user.property_relationship == User.PropertyRelationship.TENANT and room is not None:
            if commit:
                with transaction.atomic():
                    locked_room = (
                        PropertyRoom.objects.select_for_update()
                        .select_related('landlord')
                        .get(pk=room.pk)
                    )
                    if not locked_room.is_truly_available:
                        raise forms.ValidationError('Selected room is no longer available.')
                    user.assigned_room = locked_room
                    user.landlord_user = locked_room.landlord
                    user.landlord_name = locked_room.landlord.full_name
                    user.landlord_phone = locked_room.landlord.phone_number
                    user.street_name = locked_room.street_name or locked_room.landlord.street_name
                    user.house_number = locked_room.house_number or locked_room.landlord.house_number
                    user.save()
                    locked_room.is_available = False
                    locked_room.save(update_fields=['is_available', 'updated_at'])
            else:
                user.assigned_room = room
                user.landlord_user = room.landlord
                user.landlord_name = room.landlord.full_name
                user.landlord_phone = room.landlord.phone_number
                user.street_name = room.street_name or room.landlord.street_name
                user.house_number = room.house_number or room.landlord.house_number
        else:
            user.landlord_user = None
            user.assigned_room = None
            user.landlord_name = ''
            user.landlord_phone = ''
            if commit:
                user.save()
        return user


class MemberProfileUpdateForm(forms.ModelForm):
    class Meta:
        model = User
        fields = [
            'full_name',
            'phone_number',
            'email',
            'profile_photo',
            'street_name',
            'house_number',
            'property_relationship',
            'landlord_name',
            'landlord_phone',
            'household_size',
        ]
        labels = {
            'full_name': 'Full Name',
            'phone_number': 'Phone Number',
            'email': 'Email Address',
            'profile_photo': 'Profile Picture',
            'street_name': 'Street Name',
            'house_number': 'House Number',
            'property_relationship': 'Relationship to Property',
            'landlord_name': "Landlord / Property Owner's Name",
            'landlord_phone': "Landlord / Property Owner's Contact Number",
            'household_size': 'Number of People in Household',
        }
        widgets = {
            'full_name': forms.TextInput(attrs={'class': 'form-input'}),
            'phone_number': forms.TextInput(attrs={'class': 'form-input'}),
            'email': forms.EmailInput(attrs={'class': 'form-input'}),
            'profile_photo': forms.ClearableFileInput(attrs={'class': 'form-input', 'accept': 'image/*'}),
            'street_name': forms.TextInput(attrs={'class': 'form-input'}),
            'house_number': forms.TextInput(attrs={'class': 'form-input'}),
            'property_relationship': forms.Select(attrs={'class': 'form-select', 'id': 'id_property_relationship'}),
            'landlord_name': forms.TextInput(attrs={'class': 'form-input'}),
            'landlord_phone': forms.TextInput(attrs={'class': 'form-input'}),
            'household_size': forms.NumberInput(attrs={'class': 'form-input', 'min': '1', 'max': '50'}),
        }

    def clean_phone_number(self):
        phone = normalize_phone(self.cleaned_data.get('phone_number', ''))
        if len(phone) < 10:
            raise forms.ValidationError('Enter a valid phone number.')
        if User.objects.exclude(pk=self.instance.pk).filter(phone_number=phone).exists():
            raise forms.ValidationError('Another member already uses this phone number.')
        return phone

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if not email:
            return None
        if User.objects.exclude(pk=self.instance.pk).filter(email__iexact=email).exists():
            raise forms.ValidationError('Another member already uses this email address.')
        return email

    def clean_profile_photo(self):
        return _validate_profile_photo(self.cleaned_data.get('profile_photo'))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('property_relationship') != User.PropertyRelationship.TENANT:
            cleaned['landlord_name'] = ''
            cleaned['landlord_phone'] = ''
            cleaned['household_size'] = None
        return cleaned


class AdminMemberUpdateForm(forms.ModelForm):
    class Meta:
        model = User
        fields = [
            'full_name',
            'phone_number',
            'email',
            'profile_photo',
            'street_name',
            'house_number',
            'property_relationship',
            'landlord_name',
            'landlord_phone',
            'household_size',
            'role',
            'is_financial_officer',
            'financial_title',
            'is_security_officer',
            'security_post',
            'approval_status',
            'rejection_reason',
            'is_active',
        ]
        widgets = {
            'full_name': forms.TextInput(attrs={'class': 'form-input'}),
            'phone_number': forms.TextInput(attrs={'class': 'form-input'}),
            'email': forms.EmailInput(attrs={'class': 'form-input'}),
            'profile_photo': forms.ClearableFileInput(attrs={'class': 'form-input', 'accept': 'image/*'}),
            'street_name': forms.TextInput(attrs={'class': 'form-input'}),
            'house_number': forms.TextInput(attrs={'class': 'form-input'}),
            'property_relationship': forms.Select(attrs={'class': 'form-select', 'id': 'id_property_relationship'}),
            'landlord_name': forms.TextInput(attrs={'class': 'form-input'}),
            'landlord_phone': forms.TextInput(attrs={'class': 'form-input'}),
            'household_size': forms.NumberInput(attrs={'class': 'form-input', 'min': '1', 'max': '50'}),
            'role': forms.Select(attrs={'class': 'form-select'}),
            'financial_title': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Estate Treasurer'}),
            'security_post': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Main Gate Guard'}),
            'approval_status': forms.Select(attrs={'class': 'form-select'}),
            'rejection_reason': forms.Textarea(attrs={'class': 'form-textarea', 'rows': 2}),
        }

    def __init__(self, *args, acting_user=None, **kwargs):
        self.acting_user = acting_user
        super().__init__(*args, **kwargs)
        if acting_user and acting_user.role != User.Role.SUPER_ADMIN and not acting_user.is_superuser:
            # Second Super Admin (Estate Chairman) should not assign or revoke primary Super Admin
            self.fields['role'].choices = [
                choice for choice in User.Role.choices if choice[0] != User.Role.SUPER_ADMIN
            ]
            if self.instance and self.instance.role == User.Role.SUPER_ADMIN:
                self.fields['role'].disabled = True

    def clean_profile_photo(self):
        return _validate_profile_photo(self.cleaned_data.get('profile_photo'))

    def clean(self):
        cleaned = super().clean()
        if self.acting_user and self.instance and self.acting_user.pk == self.instance.pk:
            if not cleaned.get('is_active', True):
                raise forms.ValidationError('You cannot deactivate your own account.')
            if cleaned.get('role') not in (User.Role.SUPER_ADMIN, User.Role.ESTATE_CHAIRMAN):
                raise forms.ValidationError('You cannot remove your own administrative role.')
        return cleaned


class EstatePasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-input'


class AdminMemberCreateForm(forms.ModelForm):
    password = forms.CharField(
        label='Initial Password',
        widget=forms.PasswordInput(attrs={'class': 'form-input', 'placeholder': 'Set temporary password'}),
    )

    class Meta:
        model = User
        fields = [
            'full_name',
            'phone_number',
            'email',
            'profile_photo',
            'street_name',
            'house_number',
            'property_relationship',
            'landlord_name',
            'landlord_phone',
            'household_size',
            'role',
            'is_financial_officer',
            'financial_title',
            'is_security_officer',
            'security_post',
            'approval_status',
        ]
        widgets = {
            'full_name': forms.TextInput(attrs={'class': 'form-input'}),
            'phone_number': forms.TextInput(attrs={'class': 'form-input'}),
            'email': forms.EmailInput(attrs={'class': 'form-input'}),
            'profile_photo': forms.ClearableFileInput(attrs={'class': 'form-input', 'accept': 'image/*'}),
            'street_name': forms.TextInput(attrs={'class': 'form-input'}),
            'house_number': forms.TextInput(attrs={'class': 'form-input'}),
            'property_relationship': forms.Select(attrs={'class': 'form-select', 'id': 'id_property_relationship'}),
            'landlord_name': forms.TextInput(attrs={'class': 'form-input'}),
            'landlord_phone': forms.TextInput(attrs={'class': 'form-input'}),
            'household_size': forms.NumberInput(attrs={'class': 'form-input', 'min': '1', 'max': '50'}),
            'role': forms.Select(attrs={'class': 'form-select'}),
            'financial_title': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Estate Treasurer'}),
            'security_post': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Main Gate Guard'}),
            'approval_status': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['approval_status'].initial = User.ApprovalStatus.APPROVED
        if acting_user and acting_user.role != User.Role.SUPER_ADMIN and not acting_user.is_superuser:
            self.fields['role'].choices = [
                choice for choice in User.Role.choices if choice[0] != User.Role.SUPER_ADMIN
            ]

    def clean_phone_number(self):
        phone = normalize_phone(self.cleaned_data.get('phone_number', ''))
        if len(phone) < 10:
            raise forms.ValidationError('Enter a valid phone number (at least 10 digits).')
        if User.objects.filter(phone_number=phone).exists():
            raise forms.ValidationError('An account with this phone number already exists.')
        return phone

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if not email:
            return None
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email address already exists.')
        return email

    def clean_password(self):
        pwd = self.cleaned_data.get('password')
        validate_password(pwd)
        return pwd

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password'])
        if commit:
            user.save()
        return user


class PropertyRoomForm(forms.ModelForm):
    class Meta:
        model = PropertyRoom
        fields = ['room_name', 'street_name', 'house_number', 'description', 'is_available']
        labels = {
            'room_name': 'Room / Unit Name',
            'street_name': 'Street Name (Optional — defaults to your street)',
            'house_number': 'House Number (Optional — defaults to your house)',
            'description': 'Description / Room Type (Optional)',
            'is_available': 'Available for Tenant Registration',
        }
        widgets = {
            'room_name': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Room 1, Flat B, Boys Quarters'}),
            'street_name': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Leave blank to use your property street'}),
            'house_number': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Leave blank to use your house number'}),
            'description': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'e.g. Self-contain, 2-bedroom flat'}),
        }

    def __init__(self, *args, landlord=None, **kwargs):
        self.landlord = landlord
        super().__init__(*args, **kwargs)
        self.fields['street_name'].required = False
        self.fields['house_number'].required = False
        if landlord and not self.instance.pk:
            self.fields['street_name'].initial = landlord.street_name
            self.fields['house_number'].initial = landlord.house_number

    def clean_room_name(self):
        name = ' '.join((self.cleaned_data.get('room_name') or '').strip().split())
        if not name:
            raise forms.ValidationError('Room or unit name is required.')
        landlord = self.landlord or getattr(self.instance, 'landlord', None)
        if landlord:
            qs = PropertyRoom.objects.filter(landlord=landlord, room_name__iexact=name)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError(f'You already have a room named "{name}".')
        return name

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self.landlord is not None:
            obj.landlord = self.landlord
        if obj.landlord_id:
            if not obj.street_name:
                obj.street_name = obj.landlord.street_name
            if not obj.house_number:
                obj.house_number = obj.landlord.house_number
        if commit:
            obj.save()
        return obj
