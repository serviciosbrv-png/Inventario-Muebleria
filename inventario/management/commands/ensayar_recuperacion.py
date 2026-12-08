from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model
from django.contrib.sessions.backends.signed_cookies import SessionStore
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from django.urls import reverse

from inventario.models import Mueble, Pedido


class Command(BaseCommand):
    help = "Prueba la aplicación contra una copia recuperada en modo de solo lectura."

    def handle(self, *args, **options):
        if settings.SETTINGS_MODULE != "config.recuperacion":
            raise CommandError("Ejecuta este comando con --settings=config.recuperacion.")

        ejecutor = MigrationExecutor(connection)
        if ejecutor.migration_plan(ejecutor.loader.graph.leaf_nodes()):
            raise CommandError("La copia requiere las migraciones de esta versión.")

        cliente = Client(HTTP_HOST="127.0.0.1")
        if cliente.get(reverse("catalogo")).status_code != 200:
            raise CommandError("El catálogo recuperado no respondió correctamente.")

        fotos = 0
        for mueble in Mueble.objects.exclude(foto="").only("sku", "foto"):
            respuesta = cliente.get(mueble.foto.url)
            try:
                if respuesta.status_code != 200 or not any(respuesta.streaming_content):
                    raise CommandError(f"No se pudo abrir la foto de la ficha {mueble.sku}.")
                fotos += 1
            finally:
                respuesta.close()

        administrador = get_user_model().objects.filter(is_active=True, is_staff=True, is_superuser=True).first()
        if not administrador:
            raise CommandError("La copia no contiene una cuenta activa de administración.")
        sesion = SessionStore()
        sesion[SESSION_KEY] = str(administrador.pk)
        sesion[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
        sesion[HASH_SESSION_KEY] = administrador.get_session_auth_hash()
        sesion.save()
        cliente.cookies[settings.SESSION_COOKIE_NAME] = sesion.session_key

        if cliente.get(reverse("admin:inventario_pedido_changelist")).status_code != 200:
            raise CommandError("No se pudo abrir el listado de pedidos.")
        pedido = Pedido.objects.first()
        if pedido and cliente.get(reverse("admin:inventario_pedido_change", args=[pedido.pk])).status_code != 200:
            raise CommandError("No se pudo abrir la ficha de un pedido recuperado.")

        estado = "Ficha de pedido verificada." if pedido else "La copia no contiene pedidos para abrir."
        self.stdout.write(self.style.SUCCESS(f"Catálogo, listado de pedidos y {fotos} fotos verificados. {estado}"))
