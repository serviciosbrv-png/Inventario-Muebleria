from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .ajustes_venta import con_saldos
from .models import Abono, AjusteVenta, Despacho, LineaDevuelta, Mueble, Movimiento, Pedido, Ubicacion
from .operacion import ventas_periodo
from .ventas import confirmar_venta_local


class AjustesVentaTest(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username="ajustes-admin")
        self.client.force_login(self.admin)
        self.mesa = Mueble.objects.create(sku="AJ-M", nombre="Mesa", precio=50000)
        self.silla = Mueble.objects.create(sku="AJ-S", nombre="Silla", precio=15000)
        for mueble in (self.mesa, self.silla):
            Movimiento.objects.create(mueble=mueble, destino=Ubicacion.LOCAL, cantidad=4)

    def varios(self):
        return confirmar_venta_local(
            "Ana", "ana@example.com", [(self.mesa.pk, 1), (self.silla.pk, 2)],
        )

    def ajustar(self, pedido, tipo, **campos):
        return self.client.post(reverse("ajustar_venta", args=[pedido.pk]), {
            "tipo": tipo, "motivo": "Ajuste de prueba", **campos,
        })

    def detalles(self, pedido):
        return reverse("admin:inventario_pedido_change", args=[pedido.pk])

    def test_anula_venta_sin_entrega_y_cancela_despacho_sin_borrar_el_historial(self):
        pedido = self.varios()
        Abono.objects.create(pedido=pedido, monto=30000)
        despacho = Despacho.objects.create(
            pedido=pedido, modalidad=Despacho.Modalidad.RETIRO, estado=Despacho.Estado.PROGRAMADO,
            programado_para=timezone.now(),
        )
        self.assertRedirects(
            self.ajustar(pedido, AjusteVenta.Tipo.ANULACION, reembolso=10000, medio_reembolso="transferencia"), self.detalles(pedido),
        )
        pedido.refresh_from_db()
        despacho.refresh_from_db()
        self.assertEqual(despacho.estado, Despacho.Estado.CANCELADO)
        self.assertEqual(pedido.estado, "Anulado")
        self.assertEqual(pedido.importe_vigente, 0)
        self.assertEqual(pedido.total_reembolsado, 10000)
        self.assertEqual(LineaDevuelta.objects.count(), 2)
        self.assertEqual((self.mesa.stock_en(Ubicacion.LOCAL), self.silla.stock_en(Ubicacion.LOCAL)), (4, 4))
        self.assertEqual(pedido.abonos.get().monto, 30000)
        self.assertContains(self.client.get(self.detalles(pedido)), "Saldo a favor del cliente")
        self.assertContains(self.ajustar(pedido, AjusteVenta.Tipo.ANULACION), "ya tiene una anulación")
        self.assertEqual(ventas_periodo(Pedido.objects.all(), 7)["total"], 0)

    def test_devuelve_parcialmente_sin_exceso_y_registra_el_reembolso_real(self):
        pedido = self.varios()
        salida_silla = pedido.detalles.get(movimiento__mueble=self.silla).movimiento
        campos = {f"unidades_{salida_silla.pk}": 1}
        Abono.objects.create(pedido=pedido, monto=40000)
        Abono.objects.create(pedido=pedido, monto=40000)
        despacho = Despacho.objects.create(
            pedido=pedido, modalidad=Despacho.Modalidad.RETIRO, estado=Despacho.Estado.ENTREGADO,
        )
        self.assertContains(self.ajustar(pedido, AjusteVenta.Tipo.ANULACION), "salió a entrega")
        rechazo = self.ajustar(pedido, AjusteVenta.Tipo.DEVOLUCION, **campos, reembolso=15001)
        self.assertContains(rechazo, "supera el saldo a favor")
        self.assertEqual(self.silla.stock_en(Ubicacion.LOCAL), 2)
        self.assertFalse(pedido.ajustes_venta.exists())
        self.assertRedirects(self.ajustar(pedido, AjusteVenta.Tipo.DEVOLUCION, **campos), self.detalles(pedido))
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, "Devolución parcial")
        self.assertEqual(pedido.importe_vigente, 65000)
        self.assertEqual(self.silla.stock_en(Ubicacion.LOCAL), 3)
        self.assertEqual(self.mesa.stock_en(Ubicacion.LOCAL), 3)
        self.assertEqual(ventas_periodo(Pedido.objects.all(), 7)["total"], 65000)
        despacho.refresh_from_db()
        self.assertEqual(despacho.estado, Despacho.Estado.ENTREGADO)
        self.assertRedirects(
            self.ajustar(pedido, AjusteVenta.Tipo.REEMBOLSO, reembolso=15000, medio_reembolso="transferencia"), self.detalles(pedido),
        )
        pedido = con_saldos(Pedido.objects.all()).get(pk=pedido.pk)
        self.assertEqual(pedido.reembolsado, 15000)
        self.assertEqual(pedido.pagado - pedido.reembolsado, 65000)
        self.assertContains(self.ajustar(pedido, AjusteVenta.Tipo.REEMBOLSO, reembolso=1), "supera el saldo a favor")

        respuesta = self.ajustar(pedido, AjusteVenta.Tipo.DEVOLUCION, **{f"unidades_{salida_silla.pk}": 2})
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(self.silla.stock_en(Ubicacion.LOCAL), 3)
        self.assertEqual(LineaDevuelta.objects.count(), 1)

    def test_anula_solicitud_pendiente_sin_tocar_stock_y_bloquea_su_confirmacion(self):
        pedido = Pedido.objects.create(mueble=self.mesa, nombre="Ana", correo="ana@example.com", precio=50000)
        self.assertRedirects(self.ajustar(pedido, AjusteVenta.Tipo.ANULACION), self.detalles(pedido))
        self.assertEqual(self.mesa.stock_en(Ubicacion.LOCAL), 4)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, "Anulado")
        self.assertEqual(self.client.post(self.detalles(pedido), {"origen": Ubicacion.LOCAL}).status_code, 403)
        vendedor = get_user_model().objects.create_user(username="ajustes-vendedor", is_staff=True)
        self.client.force_login(vendedor)
        self.assertEqual(self.ajustar(pedido, AjusteVenta.Tipo.ANULACION).status_code, 403)
