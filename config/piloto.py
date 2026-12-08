from copy import deepcopy

from . import settings as local
from .settings import *

DATABASES = deepcopy(local.DATABASES)
DATABASES["default"]["NAME"] = local.BASE_DIR / "piloto.sqlite3"

SESSION_COOKIE_NAME = "muebleria_piloto_sessionid"
CSRF_COOKIE_NAME = "muebleria_piloto_csrftoken"

TEMPLATES = deepcopy(local.TEMPLATES)
TEMPLATES[0]["OPTIONS"]["context_processors"].append("config.piloto.contexto_piloto")


def contexto_piloto(request):
    return {"modo_piloto": True}
