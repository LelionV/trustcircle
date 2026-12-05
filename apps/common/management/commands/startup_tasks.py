"""
python manage.py startup_tasks

Brings the database up to date when the app starts, for hosts that give no
release step or terminal inside the app (e.g. Talksasa):

  1. applies migrations,
  2. creates the cache table (only does something when the database cache is used),
  3. creates an administrator if DJANGO_SUPERUSER_EMAIL and DJANGO_SUPERUSER_PASSWORD
     are set and no user has that email yet.

Every step does nothing when there is nothing to do, so it is safe on every start.
manage.py starts it in the background when production runs `runserver`
(set RUN_STARTUP_TASKS=False to turn that off). Run one app instance while
migrations are pending: two instances migrating at once can clash.
"""
import os

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Apply migrations, create the cache table and the first administrator (safe to repeat)."

    def handle(self, *args, **options):
        self.stdout.write("[startup] Applying migrations...")
        call_command("migrate", interactive=False)

        self.stdout.write("[startup] Checking the cache table...")
        call_command("createcachetable")

        email = os.environ.get("DJANGO_SUPERUSER_EMAIL", "").strip()
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")
        if email and password:
            User = get_user_model()
            if User.objects.filter(email__iexact=email).exists():
                self.stdout.write(f"[startup] Administrator {email} already exists; nothing to do.")
            else:
                User.objects.create_superuser(email=email, password=password)
                self.stdout.write(self.style.SUCCESS(
                    f"[startup] Created administrator {email}. "
                    "Remove DJANGO_SUPERUSER_PASSWORD from the environment now."
                ))

        self.stdout.write(self.style.SUCCESS("[startup] Done."))
