from copy import deepcopy
from os import environ
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from . import settings as local
from .settings import *


valor = environ.get("MUEBLERIA_COPIA_RECUPERADA")
if not valor:
    raise ImproperlyConfigured("Indica una carpeta recuperada en MUEBLERIA_COPIA_RECUPERADA.")

carpeta = Path(valor).resolve()
base = carpeta / "base.sqlite3"
if not base.is_file() or not (carpeta / "respaldo.json").is_file() or not (carpeta / "media").is_dir():
    raise ImproperlyConfigured("La carpeta debe contener base.sqlite3, respaldo.json y media.")

DATABASES = deepcopy(local.DATABASES)
DATABASES["default"]["NAME"] = f"{base.as_uri()}?mode=ro"
DATABASES["default"]["OPTIONS"].pop("transaction_mode", None)
MEDIA_ROOT = carpeta / "media"
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
SESSION_COOKIE_NAME = "muebleria_recuperacion_ensayo"
