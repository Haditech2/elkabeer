"""
WSGI config for config project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/6.0/howto/deployment/wsgi/
"""

import os
import sys

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

application = get_wsgi_application()
app = application


def _bootstrap_vercel_db():
    """Run pending migrations and ensure base portal rows exist on Vercel Postgres."""
    if not os.getenv('VERCEL'):
        return
    if not (os.getenv('DATABASE_URL') or os.getenv('POSTGRES_URL') or os.getenv('POSTGRES_PRISMA_URL')):
        return

    from django.core.management import call_command
    from django.db import connections
    from django.db.migrations.executor import MigrationExecutor

    conn = connections['default']
    try:
        executor = MigrationExecutor(conn)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            call_command('migrate', interactive=False, verbosity=1)
    except Exception as exc:
        # Handle concurrent cold-start migrations gracefully if another worker completed them
        try:
            executor = MigrationExecutor(conn)
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                raise exc
        except Exception:
            print(f'[vercel-bootstrap] migration error: {exc}', file=sys.stderr)
            raise

    try:
        from django.contrib.auth import get_user_model
        from django.utils import timezone
        from portal.management.commands.seed_estate import COMMITTEES_DATA
        from portal.models import Committee, PortalSettings

        PortalSettings.get_solo()
        if not Committee.objects.exists():
            for name, mandate in COMMITTEES_DATA:
                Committee.objects.get_or_create(name=name, defaults={'mandate': mandate})

        admin_phone = os.getenv('DJANGO_BOOTSTRAP_ADMIN_PHONE', '').strip()
        admin_password = os.getenv('DJANGO_BOOTSTRAP_ADMIN_PASSWORD', '')
        if admin_phone and admin_password:
            from accounts.models import normalize_phone

            User = get_user_model()
            norm_phone = normalize_phone(admin_phone)
            admin_name = os.getenv('DJANGO_BOOTSTRAP_ADMIN_NAME', 'Estate Super Admin').strip() or 'Estate Super Admin'
            admin_street = os.getenv('DJANGO_BOOTSTRAP_ADMIN_STREET', 'Command Close').strip() or 'Command Close'
            admin_house = os.getenv('DJANGO_BOOTSTRAP_ADMIN_HOUSE', '1').strip() or '1'

            user, created = User.objects.get_or_create(
                phone_number=norm_phone,
                defaults={
                    'full_name': admin_name,
                    'street_name': admin_street,
                    'house_number': admin_house,
                    'property_relationship': User.PropertyRelationship.RESIDENT_OWNER,
                    'role': User.Role.SUPER_ADMIN,
                    'is_financial_officer': True,
                    'financial_title': 'Portal Super Admin',
                    'approval_status': User.ApprovalStatus.APPROVED,
                    'is_staff': True,
                    'is_superuser': True,
                    'is_active': True,
                    'approved_at': timezone.now(),
                },
            )
            if not created:
                user.full_name = admin_name
                user.street_name = user.street_name or admin_street
                user.house_number = user.house_number or admin_house
                user.role = User.Role.SUPER_ADMIN
                user.is_financial_officer = True
                user.approval_status = User.ApprovalStatus.APPROVED
                user.is_staff = True
                user.is_superuser = True
                user.is_active = True
                if not user.approved_at:
                    user.approved_at = timezone.now()
            user.set_password(admin_password)
            user.save()
    except Exception as exc:
        print(f'[vercel-bootstrap] reference data warning: {exc}', file=sys.stderr)


_bootstrap_vercel_db()
