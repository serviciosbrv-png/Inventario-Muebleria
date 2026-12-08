import sqlite3
from pathlib import Path
from zipfile import BadZipFile

from django.core.management.base import BaseCommand, CommandError

from inventario.respaldos import recuperar_respaldo


class Command(BaseCommand):
    help = "Verifica un respaldo y recupera sus archivos en una carpeta nueva."

    def add_arguments(self, parser):
        parser.add_argument("archivo", type=Path)
        parser.add_argument("--destino", required=True, type=Path)

    def handle(self, *args, archivo, destino, **options):
        try:
            base, fotos = recuperar_respaldo(archivo, destino)
        except (OSError, BadZipFile, sqlite3.Error, ValueError, KeyError, TypeError) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(self.style.SUCCESS(
            f"Respaldo de {base} verificado y recuperado en {destino.resolve()} ({fotos} fotos)."
        ))
