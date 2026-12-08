from os import environ
from secrets import token_urlsafe


def clave_local(archivo):
    if clave := environ.get("DJANGO_SECRET_KEY"):
        return clave
    try:
        with archivo.open("x", encoding="utf-8") as salida:
            salida.write(token_urlsafe(48))
    except FileExistsError:
        pass
    return archivo.read_text(encoding="utf-8").strip()
