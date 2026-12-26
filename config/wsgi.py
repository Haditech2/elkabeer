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
        from portal.management.commands.seed_estate import COMMITTEES_DATA
        from portal.models import Committee, PortalSettings

        PortalSettings.get_solo()
        if not Committee.objects.exists():
            for name, mandate in COMMITTEES_DATA:
                Committee.objects.get_or_create(name=name, defaults={'mandate': mandate})
    except Exception as exc:
        print(f'[vercel-bootstrap] reference data warning: {exc}', file=sys.stderr)


_bootstrap_vercel_db()
