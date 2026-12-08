from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.models import Exists, OuterRef, Q

from inventario.catalogo_base import STOCK_PILOTO
from inventario.models import Mueble, Movimiento, Ubicacion
from inventario.roles import GRUPO_TRABAJADORES, GRUPO_VENDEDORES


CUENTAS_DE_PRUEBA = ("admin_piloto", "vendedor_piloto", "trabajador_piloto")


class Command(BaseCommand):
    help = "Revisa qué falta para empezar a operar con datos reales."

    def handle(self, *args, **options):
        usuarios = get_user_model().objects.filter(is_active=True, is_staff=True)
        personales = usuarios.exclude(username__in=CUENTAS_DE_PRUEBA)
        roles = {
            "Administración": personales.filter(is_superuser=True).count(),
            "Ventas": personales.filter(is_superuser=False, groups__name=GRUPO_VENDEDORES).count(),
            "Taller": personales.filter(is_superuser=False, groups__name=GRUPO_TRABAJADORES).count(),
        }
        cuentas_demo = usuarios.filter(username__in=CUENTAS_DE_PRUEBA).count()
        publicados = Mueble.objects.filter(publicado=True)
        fichas_completas = publicados.exclude(
            Q(precio__isnull=True) | Q(foto="") | Q(medidas="") | Q(descripcion="")
        ).count()
        self.stdout.write(f"Base examinada: {connection.settings_dict['NAME']}")
        for rol, cantidad in roles.items():
            self.stdout.write(f"{rol}: {cantidad} cuenta(s) activa(s) fuera del piloto.")
        self.stdout.write(f"Cuentas de prueba activas: {cuentas_demo}.")
        self.stdout.write(f"Fichas públicas: {publicados.count()}. Fichas públicas completas: {fichas_completas}.")

        for ubicacion, etiqueta in Ubicacion.choices:
            movimientos = Movimiento.objects.filter(mueble_id=OuterRef("pk")).filter(
                Q(origen=ubicacion) | Q(destino=ubicacion)
            )
            fichas = Mueble.objects.filter(Exists(movimientos)).count()
            self.stdout.write(f"{etiqueta}: {fichas} mueble(s) con movimientos registrados.")

        grupos_mezclados = personales.filter(is_superuser=False, groups__name=GRUPO_VENDEDORES).filter(
            groups__name=GRUPO_TRABAJADORES
        ).count()
        pendientes = []
        seleccion = Mueble.objects.in_bulk(STOCK_PILOTO, field_name="sku")
        for sku in STOCK_PILOTO:
            ficha = seleccion.get(sku)
            if ficha is None or not all((ficha.publicado, ficha.precio, ficha.foto, ficha.medidas, ficha.descripcion)):
                pendientes.append(sku)
        if pendientes:
            self.stdout.write("Fichas del lote por revisar: " + ", ".join(pendientes) + ".")
        if grupos_mezclados:
            self.stdout.write(self.style.WARNING(
                f"Cuentas con ambos roles operativos: {grupos_mezclados}. Asigna un solo rol por cuenta."
            ))

        if not all(roles.values()) or cuentas_demo or pendientes or grupos_mezclados:
            self.stdout.write(self.style.WARNING(
                "Puesta en marcha pendiente. Revisa cuentas y completa al menos cinco fichas para la prueba con el equipo."
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                "Cuentas y fichas listas para la revisión del equipo. Confirma las existencias con un conteo físico."
            ))
