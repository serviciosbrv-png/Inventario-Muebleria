from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction

from inventario.roles import (
    GRUPO_TRABAJADORES, GRUPO_VENDEDORES, PERMISOS_TRABAJADOR, PERMISOS_VENDEDOR,
)


class Command(BaseCommand):
    help = "Crea o actualiza los grupos de ventas y taller."

    @transaction.atomic
    def handle(self, *args, **options):
        for nombre, permisos in (
            (GRUPO_VENDEDORES, PERMISOS_VENDEDOR),
            (GRUPO_TRABAJADORES, PERMISOS_TRABAJADOR),
        ):
            grupo, _ = Group.objects.get_or_create(name=nombre)
            codigos = [f"{accion}_{modelo}" for modelo, acciones in permisos.items() for accion in acciones]
            grupo.permissions.set(Permission.objects.filter(
                content_type__app_label="inventario", codename__in=codigos,
            ))
            self.stdout.write(self.style.SUCCESS(f"Grupo configurado: {nombre}."))
