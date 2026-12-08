import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from django.test import SimpleTestCase

from .models import Mueble
from .respaldos import BASE, MANIFIESTO, RespaldoInvalido, crear_respaldo, recuperar_respaldo


class RespaldosTest(SimpleTestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.raiz = Path(temporal.name)
        self.base = self.raiz / "piloto.sqlite3"
        self.media = self.raiz / "media"
        self.foto = "muebles/mesa.jpg"
        archivo = self.media / self.foto
        archivo.parent.mkdir(parents=True)
        archivo.write_bytes(b"contenido de foto de prueba")
        (self.media / "sin-referencia.jpg").write_bytes(b"otro archivo")
        self.origen = sqlite3.connect(self.base)
        self.addCleanup(self.origen.close)
        self.origen.execute("PRAGMA journal_mode=WAL")
        tabla = Mueble._meta.db_table
        self.origen.execute(f'CREATE TABLE "{tabla}" (foto TEXT)')
        self.origen.execute(f'INSERT INTO "{tabla}" VALUES (?)', (self.foto,))
        self.origen.commit()

    def test_restaura_snapshot_y_solo_fotos_referenciadas(self):
        respaldo, fotos = crear_respaldo(self.base, self.media, self.raiz / "respaldos")
        self.assertEqual(fotos, 1)
        recuperada = self.raiz / "recuperada"
        self.assertEqual(recuperar_respaldo(respaldo, recuperada), ("piloto.sqlite3", 1))
        self.assertEqual((recuperada / "media" / self.foto).read_bytes(), b"contenido de foto de prueba")
        self.assertFalse((recuperada / "media" / "sin-referencia.jpg").exists())
        with closing(sqlite3.connect(recuperada / BASE)) as copia:
            self.assertEqual(copia.execute(f'SELECT foto FROM "{Mueble._meta.db_table}"').fetchone(), (self.foto,))
        with self.assertRaisesMessage(RespaldoInvalido, "ya existe"):
            recuperar_respaldo(respaldo, recuperada)

    def test_rechaza_integridad_alterada_y_rutas_inseguras(self):
        respaldo, _ = crear_respaldo(self.base, self.media, self.raiz / "respaldos")
        with ZipFile(respaldo) as original:
            datos = json.loads(original.read(MANIFIESTO))
            fotos = original.read(f"media/{self.foto}")
            sqlite = original.read(BASE)
        adulterado = self.raiz / "alterado.zip"
        with ZipFile(adulterado, "x") as archivo:
            archivo.writestr(MANIFIESTO, json.dumps(datos))
            archivo.writestr(BASE, sqlite)
            archivo.writestr(f"media/{self.foto}", b"foto alterada")
        salida = self.raiz / "salida"
        with self.assertRaisesMessage(RespaldoInvalido, "suma de comprobación"):
            recuperar_respaldo(adulterado, salida)
        self.assertFalse(salida.exists())

        invalido = self.raiz / "ruta-invalida.zip"
        datos["archivos"]["media/../ajeno.jpg"] = datos["archivos"].pop(f"media/{self.foto}")
        with ZipFile(invalido, "x") as archivo:
            archivo.writestr(MANIFIESTO, json.dumps(datos))
            archivo.writestr(BASE, sqlite)
            archivo.writestr("media/../ajeno.jpg", fotos)
        with self.assertRaisesMessage(RespaldoInvalido, "Ruta de fotografía inválida"):
            recuperar_respaldo(invalido, salida)
        self.assertFalse(salida.exists())

    def test_foto_ausente_no_deja_un_respaldo_incompleto(self):
        (self.media / self.foto).unlink()
        respaldos = self.raiz / "respaldos"
        with self.assertRaisesMessage(RespaldoInvalido, "No se encontró la fotografía"):
            crear_respaldo(self.base, self.media, respaldos)
        self.assertEqual(list(respaldos.iterdir()), [])
