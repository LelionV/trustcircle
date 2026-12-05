#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def _start_background_setup() -> None:
    """
    Some hosts (e.g. Talksasa) only run `pip install` and `manage.py runserver`, with no
    step for migrations. With production settings, `runserver` therefore starts
    `manage.py startup_tasks` in a separate process, so the server begins listening at
    once while the database is brought up to date. RUN_STARTUP_TASKS=False turns it off.
    """
    if len(sys.argv) < 2 or sys.argv[1] != "runserver":
        return
    if os.environ.get("RUN_MAIN"):  # the autoreloader's child: the parent already started it
        return
    if os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings.prod":
        return
    if os.environ.get("RUN_STARTUP_TASKS", "true").strip().lower() in ("0", "false", "no", "off"):
        return
    import subprocess
    import threading

    proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), "startup_tasks"])
    threading.Thread(target=proc.wait, daemon=True).start()  # reap it when it finishes


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
    _start_background_setup()
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Is your virtual environment activated "
            "and did you run `pip install -r requirements-dev.txt`?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
