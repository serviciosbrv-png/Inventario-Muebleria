import sqlite3
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from inventario.respaldos import RespaldoInvalido, crear_respaldo


class Command(BaseCommand):
    help = "Crea un respaldo local de la base seleccionada y las fotos de su catálogo."

    def add_arguments(self, parser):
        parser.add_argument("--destino", type=Path, default=settings.BASE_DIR / "respaldos")

    def handle(self, *args, destino, **options):
        base = Path(connection.settings_dict["NAME"])
        if connection.vendor != "sqlite" or not base.is_file():
            raise CommandError("La base SQLite configurada no existe. Ejecuta las migraciones primero.")
        try:
            archivo, fotos = crear_respaldo(base, Path(settings.MEDIA_ROOT), destino)
        except (OSError, sqlite3.Error, RespaldoInvalido) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(self.style.SUCCESS(f"Respaldo creado: {archivo} ({fotos} fotos)."))
