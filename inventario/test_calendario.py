from datetime import datetime, timezone as utc

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Despacho, Mueble, Pedido, Visita


class CalendarioTest(TestCase):
    def test_agrupa_por_fecha_chilena_y_omite_entregas_canceladas(self):
        self.client.force_login(get_user_model().objects.create_superuser(username="agenda-admin"))
        fecha = datetime(2026, 12, 1, 1, 30, tzinfo=utc.utc)
        Visita.objects.create(
            nombre="Visita de prueba", correo="demo@example.com", comuna="Colbún",
            direccion="Dirección de prueba", proyecto="Mesa", estado=Visita.Estado.AGENDADA, agendada_para=fecha,
        )
        mueble = Mueble.objects.create(sku="CAL-01", nombre="Mesa")
        pedido = Pedido.objects.create(
            mueble=mueble, nombre="Cliente", correo="demo@example.com", precio=45000,
        )
        despacho = Despacho.objects.create(
            pedido=pedido, modalidad=Despacho.Modalidad.RETIRO, estado=Despacho.Estado.PROGRAMADO,
            programado_para=fecha,
        )
        agenda = reverse("agenda_operativa")
        pagina = self.client.get(agenda, {"mes": "2026-11"})
        self.assertContains(pagina, "Visita de prueba")
        self.assertContains(pagina, "Retiro en la ubicación de venta")
        self.assertContains(pagina, 'datetime="2026-11-30"')
        self.assertNotContains(self.client.get(agenda, {"mes": "2026-12"}), "Visita de prueba")
        despacho.estado = Despacho.Estado.CANCELADO
        despacho.save(update_fields=["estado"])
        self.assertNotContains(self.client.get(agenda, {"mes": "2026-11"}), "Retiro en la ubicación de venta")
