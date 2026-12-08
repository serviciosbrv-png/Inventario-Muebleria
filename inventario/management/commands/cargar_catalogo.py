import json
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from inventario.models import Mueble, Movimiento, Ubicacion


STOCK_PILOTO = {
    "BR-DES-040": (1, 3),
    "BR-COM-073": (1, 2),
    "BR-REP-087": (2, 2),
    "BR-MES-060": (1, 2),
    "BR-ORG-053": (1, 1),
}


class Command(BaseCommand):
    help = "Carga las fichas y fotos iniciales. La opción --piloto incorpora stock simulado."

    def add_arguments(self, parser):
        parser.add_argument("--piloto", action="store_true")

    def handle(self, *args, piloto=False, **options):
        if piloto and Path(connection.settings_dict["NAME"]).name != "piloto.sqlite3":
            raise CommandError("Usa --settings=config.piloto para cargar existencias simuladas.")

        origen = Path(__file__).resolve().parents[2] / "catalogo_base"
        registros = json.loads((origen / "muebles.json").read_text(encoding="utf-8"))
        nuevas = 0
        archivos = []
        try:
            with transaction.atomic():
                for registro in registros:
                    ficha = registro.copy()
                    codigo = ficha.pop("sku")
                    if piloto and codigo not in STOCK_PILOTO:
                        continue
                    foto = ficha.pop("foto")
                    if Mueble.objects.filter(sku=codigo).exists():
                        continue
                    mueble = Mueble(sku=codigo, publicado=piloto, **ficha)
                    mueble.full_clean()
                    if foto:
                        with (origen / "fotos" / foto).open("rb") as contenido:
                            mueble.foto.save(foto, File(contenido), save=False)
                        archivos.append((mueble.foto.storage, mueble.foto.name))
                    mueble.save()
                    if piloto:
                        for ubicacion, cantidad in zip(
                            (Ubicacion.LOCAL, Ubicacion.TALLER), STOCK_PILOTO[codigo], strict=True,
                        ):
                            Movimiento.objects.create(
                                mueble=mueble, destino=ubicacion, cantidad=cantidad,
                                motivo="Stock simulado del piloto",
                            )
                    nuevas += 1
        except Exception:
            for storage, nombre in archivos:
                storage.delete(nombre)
            raise
        self.stdout.write(self.style.SUCCESS(f"Fichas creadas: {nuevas}."))
