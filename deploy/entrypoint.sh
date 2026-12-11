#!/bin/sh
# Konteyner ishga tushganda: bazalar tayyor bo'lishini kutadi va buyruqni bajaradi.
set -e

python - <<'PY'
import os, sys, time
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()
from django.db import connections
for attempt in range(30):
    try:
        for alias in ("default",):
            connections[alias].ensure_connection()
        break
    except Exception as e:  # noqa: BLE001
        print(f"Baza hali tayyor emas ({e.__class__.__name__}), kutyapmiz...", flush=True)
        time.sleep(2)
else:
    sys.exit("Bazaga ulanib bo'lmadi")
PY

exec "$@"
