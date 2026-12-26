from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

from .models import normalize_phone

User = get_user_model()


class PhoneOrEmailBackend(ModelBackend):
    """Authenticate estate members using either phone number or email address."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = (username or kwargs.get(User.USERNAME_FIELD) or '').strip()
        if not identifier or not password:
            return None

        if '@' in identifier:
            user = User.objects.filter(email__iexact=identifier).first()
        else:
            normalized = normalize_phone(identifier)
            user = User.objects.filter(phone_number=normalized).first()
            if user is None and identifier != normalized:
                user = User.objects.filter(phone_number=identifier).first()

        if user and user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
