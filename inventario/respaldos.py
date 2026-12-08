import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from django.utils import timezone

from .models import Mueble


BASE = "base.sqlite3"
MANIFIESTO = "respaldo.json"
VERSION = 1


class RespaldoInvalido(ValueError):
    pass


def conexion_lectura(archivo):
    return sqlite3.connect(f"{archivo.resolve().as_uri()}?mode=ro", uri=True, timeout=15)


def fotos_en_base(archivo):
    with closing(conexion_lectura(archivo)) as datos:
        if datos.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RespaldoInvalido("La base SQLite no pasó la comprobación de integridad.")
        fotos = datos.execute(
            f'SELECT DISTINCT foto FROM "{Mueble._meta.db_table}" WHERE foto <> ?',
            ("",),
        )
        return sorted(foto for foto, in fotos)


def ruta_foto(nombre):
    ruta = PurePosixPath(nombre)
    if (
        not ruta.parts or str(ruta) != nombre or ruta.is_absolute() or "\\" in nombre
        or any(
            segmento in (".", "..")
            or segmento.endswith((" ", "."))
            or any(caracter in segmento for caracter in ':<>|?*"')
            or any(ord(caracter) < 32 for caracter in segmento)
            for segmento in ruta.parts
        )
    ):
        raise RespaldoInvalido(f"Ruta de fotografía inválida: {nombre}")
    return ruta


def copiar_y_hash(origen, destino):
    suma = sha256()
    for bloque in iter(lambda: origen.read(1024 * 1024), b""):
        destino.write(bloque)
        suma.update(bloque)
    return suma.hexdigest()


def crear_respaldo(base, media, destino):
    destino = destino.resolve()
    media = media.resolve()
    destino.mkdir(parents=True, exist_ok=True)
    ahora = timezone.localtime()
    nombre = f"{base.stem}-{ahora:%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.zip"
    with TemporaryDirectory(dir=destino) as temporal:
        temporal = Path(temporal)
        copia = temporal / BASE
        with closing(conexion_lectura(base)) as origen, closing(sqlite3.connect(copia)) as salida:
            origen.backup(salida)
        archivos = {BASE: copia}
        for foto in fotos_en_base(copia):
            ruta = ruta_foto(foto)
            original = media.joinpath(*ruta.parts).resolve()
            if not original.is_relative_to(media) or not original.is_file():
                raise RespaldoInvalido(f"No se encontró la fotografía referenciada: {foto}")
            archivos[f"media/{ruta}"] = original
        if len({ruta.casefold() for ruta in archivos}) != len(archivos):
            raise RespaldoInvalido("Hay archivos con nombres que solo difieren por mayúsculas.")
        paquete = temporal / nombre
        datos = {"version": VERSION, "base_original": base.name, "fecha": ahora.isoformat(), "archivos": {}}
        with ZipFile(paquete, "x", compression=ZIP_DEFLATED) as respaldo:
            for ruta, archivo in archivos.items():
                with archivo.open("rb") as origen, respaldo.open(ruta, "w") as copia_archivo:
                    datos["archivos"][ruta] = copiar_y_hash(origen, copia_archivo)
            respaldo.writestr(MANIFIESTO, json.dumps(datos, ensure_ascii=False, indent=2))
        final = destino / nombre
        paquete.rename(final)
    return final, len(archivos) - 1


def recuperar_respaldo(paquete, destino):
    destino = destino.resolve()
    if destino.exists():
        raise RespaldoInvalido("La carpeta de recuperación ya existe. Usa una nueva.")
    destino.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(paquete) as respaldo:
        datos = json.loads(respaldo.read(MANIFIESTO))
        base_original = datos["base_original"]
        archivos = datos["archivos"]
        if datos["version"] != VERSION or not isinstance(archivos, dict) or BASE not in archivos:
            raise RespaldoInvalido("El formato del respaldo no es compatible.")
        nombres = respaldo.namelist()
        if set(nombres) != {MANIFIESTO, *archivos} or len({n.casefold() for n in nombres}) != len(nombres):
            raise RespaldoInvalido("Los archivos del respaldo no coinciden con el manifiesto.")
        fotos = set()
        with TemporaryDirectory(dir=destino.parent) as temporal:
            staging = Path(temporal) / "recuperado"
            staging.mkdir()
            (staging / "media").mkdir()
            for nombre, suma in archivos.items():
                if nombre == BASE:
                    salida = staging / BASE
                elif nombre.startswith("media/"):
                    foto = ruta_foto(nombre.removeprefix("media/"))
                    fotos.add(str(foto))
                    salida = staging.joinpath("media", *foto.parts)
                else:
                    raise RespaldoInvalido(f"Archivo inesperado: {nombre}")
                salida.parent.mkdir(parents=True, exist_ok=True)
                with respaldo.open(nombre) as origen, salida.open("xb") as copia:
                    if copiar_y_hash(origen, copia) != suma:
                        raise RespaldoInvalido(f"El archivo {nombre} no coincide con su suma de comprobación.")
            if set(fotos_en_base(staging / BASE)) != fotos:
                raise RespaldoInvalido("Las fotografías no coinciden con las referencias de la base.")
            (staging / MANIFIESTO).write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
            if destino.exists():
                raise RespaldoInvalido("La carpeta de recuperación ya existe. Usa una nueva.")
            staging.rename(destino)
    return base_original, len(fotos)
