from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse

from .ajustes_venta import registrar_ajuste
from .models import Abono, AjusteVenta, MedioPago, Mueble, Movimiento, Pedido, Ubicacion
from .roles import GRUPO_VENDEDORES, PERMISOS_VENDEDOR
from .ventas import confirmar_venta_local


class ComprobantesTest(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username="admin-comprobantes")
        self.client.force_login(self.admin)
        self.mesa = Mueble.objects.create(sku="CO-M", nombre="Mesa para comprobante", precio=45000)
        self.silla = Mueble.objects.create(sku="CO-S", nombre="Silla para comprobante", precio=15000)
        for mueble in (self.mesa, self.silla):
            Movimiento.objects.create(mueble=mueble, destino=Ubicacion.LOCAL, cantidad=4)

    def test_comprobante_de_venta_muestra_lineas_y_saldo_luego_de_devolucion(self):
        pedido = confirmar_venta_local(
            "Cliente de prueba", "cliente@example.com", [(self.mesa.pk, 1), (self.silla.pk, 2)],
        )
        abono = Abono.objects.create(pedido=pedido, monto=70000, medio_pago=MedioPago.TARJETA)
        salida = pedido.detalles.get(movimiento__mueble=self.silla).movimiento
        registrar_ajuste(
            pedido.pk, AjusteVenta.Tipo.DEVOLUCION, "Devolución de prueba", self.admin,
            cantidades=[(salida.pk, 1)], reembolso=5000, medio_reembolso=MedioPago.EFECTIVO,
        )
        venta = reverse("comprobante_venta", args=[pedido.pk])
        recibo = reverse("comprobante_abono", args=[abono.pk])
        detalle = self.client.get(reverse("admin:inventario_pedido_change", args=[pedido.pk]))
        self.assertContains(detalle, venta)
        self.assertContains(detalle, recibo)
        respuesta = self.client.get(venta)
        self.assertContains(respuesta, "Comprobante de venta")
        self.assertContains(respuesta, self.silla.nombre)
        self.assertContains(respuesta, "Importe vigente")
        self.assertContains(respuesta, "Saldo a favor")
        self.assertEqual((respuesta.context["saldo_favor"], respuesta.context["pagado_neto"]), (5000, 65000))
        self.assertEqual(respuesta.context["filas"][1]["devueltas"], 1)
        self.assertIn("no-store", respuesta.headers["Cache-Control"])
        pago = self.client.get(recibo)
        self.assertContains(pago, "Comprobante de abono")
        self.assertContains(pago, "Tarjeta")
        self.assertEqual(pago.context["abono"].monto, 70000)
        self.assertEqual(self.client.post(venta).status_code, 405)

    def test_comprobantes_respetan_el_alcance_del_vendedor(self):
        local = confirmar_venta_local("Cliente local", "local@example.com", [(self.mesa.pk, 1)])
        salida = Movimiento.objects.create(mueble=self.mesa, origen=Ubicacion.TALLER, cantidad=1)
        taller = Pedido.objects.create(
            mueble=self.mesa, movimiento=salida, precio=45000, nombre="Cliente taller", correo="taller@example.com",
        )
        pendiente = Pedido.objects.create(
            mueble=self.silla, precio=15000, nombre="Cliente pendiente", correo="pendiente@example.com",
        )
        abono = Abono.objects.create(pedido=local, monto=20000)
        self.assertEqual(self.client.get(reverse("comprobante_venta", args=[pendiente.pk])).status_code, 404)

        grupo = Group.objects.create(name=GRUPO_VENDEDORES)
        codigos = [f"{accion}_{modelo}" for modelo, acciones in PERMISOS_VENDEDOR.items() for accion in acciones]
        grupo.permissions.set(Permission.objects.filter(content_type__app_label="inventario", codename__in=codigos))
        vendedor = get_user_model().objects.create_user(username="vendedor-comprobantes", is_staff=True)
        vendedor.groups.add(grupo)
        self.client.force_login(vendedor)
        self.assertEqual(self.client.get(reverse("comprobante_venta", args=[local.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("comprobante_venta", args=[taller.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("comprobante_abono", args=[abono.pk])).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("comprobante_venta", args=[local.pk])).status_code, 302)
