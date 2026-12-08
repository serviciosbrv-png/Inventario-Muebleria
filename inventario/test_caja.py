from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .ajustes_venta import registrar_ajuste
from .caja import cierre_diario
from .models import Abono, AjusteVenta, MedioPago, Mueble, Movimiento, Pedido, Ubicacion


class CierreDiarioTest(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username="cierre-admin")
        self.client.force_login(self.admin)
        self.mueble = Mueble.objects.create(sku="CIERRE-M", nombre="Mesa")
        self.hoy = timezone.localdate()
        self.ayer = self.hoy - timedelta(days=1)

    def instante(self, fecha, hora=23, minuto=30):
        return timezone.make_aware(datetime.combine(fecha, time(hora, minuto)))

    def pedido(self, importe):
        salida = Movimiento.objects.create(mueble=self.mueble, cantidad=1, origen=Ubicacion.LOCAL)
        Movimiento.objects.filter(pk=salida.pk).update(fecha=self.instante(self.ayer))
        return Pedido.objects.create(
            mueble=self.mueble, nombre="Cliente de caja", correo="caja@example.com",
            precio=importe, movimiento=salida,
        )

    def abono(self, pedido, monto, fecha, medio=MedioPago.SIN_REGISTRO):
        abono = Abono.objects.create(pedido=pedido, monto=monto, medio_pago=medio)
        Abono.objects.filter(pk=abono.pk).update(registrado=self.instante(fecha))

    def test_cierre_agrupa_medios_y_respeta_saldos_historicos(self):
        venta_vigente = self.pedido(100000)
        venta_anulada = self.pedido(50000)
        self.abono(venta_vigente, 20000, self.ayer)
        self.abono(venta_vigente, 30000, self.hoy, MedioPago.TRANSFERENCIA)
        self.abono(venta_vigente, 40000, self.hoy, MedioPago.TARJETA)
        self.abono(venta_anulada, 50000, self.hoy, MedioPago.EFECTIVO)
        ajuste = registrar_ajuste(
            venta_anulada.pk, AjusteVenta.Tipo.ANULACION, "Cancelación antes de despacho",
            self.admin, reembolso=20000, medio_reembolso=MedioPago.EFECTIVO,
        )
        AjusteVenta.objects.filter(pk=ajuste.pk).update(fecha=self.instante(self.hoy))

        anterior = cierre_diario(self.ayer)
        self.assertEqual((anterior["cobrado"], anterior["reembolsado"], anterior["por_cobrar"]), (20000, 0, 130000))
        self.assertEqual(anterior["filas"][-1]["cobrado"], 20000)

        cierre = cierre_diario(self.hoy)
        self.assertEqual((cierre["cobrado"], cierre["reembolsado"], cierre["neto"]), (120000, 20000, 100000))
        self.assertEqual((cierre["por_cobrar"], cierre["a_favor"]), (10000, 30000))
        medios = {fila["medio"]: fila for fila in cierre["filas"]}
        self.assertEqual((medios["Efectivo"]["neto"], medios["Tarjeta"]["neto"], medios["Transferencia"]["neto"]), (30000, 40000, 30000))

        pagina = self.client.get(reverse("caja_diaria"), {"fecha": self.hoy.isoformat()})
        self.assertContains(pagina, "Por cobrar al cierre")
        self.assertContains(pagina, "Saldo a favor de clientes al cierre")

    def test_cierre_y_medios_de_pago_se_validan(self):
        pedido = self.pedido(35000)
        abono = reverse("admin:inventario_abono_add")
        datos = {"pedido": pedido.pk, "monto": 20000}
        self.assertEqual(self.client.post(abono, datos).status_code, 200)
        self.assertFalse(pedido.abonos.exists())
        self.assertEqual(self.client.post(abono, {**datos, "medio_pago": MedioPago.TARJETA}).status_code, 302)
        self.assertEqual(pedido.abonos.get().medio_pago, MedioPago.TARJETA)
        ajuste = reverse("ajustar_venta", args=[pedido.pk])
        fallo = self.client.post(ajuste, {
            "tipo": AjusteVenta.Tipo.ANULACION, "motivo": "Pedido cancelado", "reembolso": 5000,
        })
        self.assertContains(fallo, "Selecciona el medio utilizado para reembolsar")
        self.assertFalse(pedido.ajustes_venta.exists())

        futuro = self.hoy + timedelta(days=1)
        self.assertContains(self.client.get(reverse("caja_diaria"), {"fecha": futuro.isoformat()}), "La fecha debe ser hoy o anterior")
        usuario = get_user_model().objects.create_user(username="cierre-vendedor", is_staff=True)
        self.client.force_login(usuario)
        self.assertEqual(self.client.get(reverse("caja_diaria")).status_code, 403)
