"""
Django's `migrate`, extended for hosts whose only release step is
`python manage.py migrate --noinput` (e.g. Talksasa), with no terminal inside the app:

  * --fake-initial is on: if an app's first migration already created all its tables
    but wasn't recorded (an interrupted or overlapping run), it is marked as applied
    instead of failing with "Table ... already exists".
  * After a full migrate, the database cache table is created (does nothing unless
    the database cache is in use).
  * If DJANGO_SUPERUSER_EMAIL and DJANGO_SUPERUSER_PASSWORD are set and no user has
    that email, that administrator is created.

Everything else is Django's own migrate. This app's command takes precedence over
Django's because apps can override built-in management commands.
"""
import os

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.commands.migrate import Command as DjangoMigrateCommand


class Command(DjangoMigrateCommand):
    def handle(self, *args, **options):
        options["fake_initial"] = True
        super().handle(*args, **options)

        # Only after a plain, full `migrate`: not for --plan, --check or one app.
        if options.get("plan") or options.get("check_unapplied") or options.get("app_label"):
            return
        database = options["database"]
        call_command("createcachetable", database=database, verbosity=options["verbosity"])
        self._create_admin(database)

    def _create_admin(self, database):
        email = os.environ.get("DJANGO_SUPERUSER_EMAIL", "").strip()
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")
        if not (email and password):
            return
        users = get_user_model()._default_manager.db_manager(database)
        if users.filter(email__iexact=email).exists():
            return
        users.create_superuser(email=email, password=password)
        self.stdout.write(self.style.SUCCESS(
            f"Created administrator {email}. Remove DJANGO_SUPERUSER_PASSWORD from the environment now."
        ))
