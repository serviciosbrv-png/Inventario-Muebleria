from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.contrib.humanize.templatetags.humanize import intcomma
from django.urls import reverse
from django.utils import timezone

from .models import (
    Abono, ConteoInventario, Despacho, DetalleVenta, Insumo, Mueble, Movimiento,
    MovimientoInsumo, Pedido, Reserva, Ubicacion,
)
from .roles import (
    GRUPO_TRABAJADORES, GRUPO_VENDEDORES, PERMISOS_TRABAJADOR, PERMISOS_VENDEDOR,
)


class CircuitoOperativoTest(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username="admin-circuito")
        self.client.force_login(self.admin)

    def asignar_rol(self, nombre, permisos, usuario):
        grupo = Group.objects.create(name=nombre)
        codigos = [f"{accion}_{modelo}" for modelo, acciones in permisos.items() for accion in acciones]
        grupo.permissions.set(Permission.objects.filter(
            content_type__app_label="inventario", codename__in=codigos,
        ))
        cuenta = get_user_model().objects.create_user(username=usuario, is_staff=True)
        cuenta.groups.add(grupo)
        return cuenta

    def venta(self, articulos):
        datos = {
            "nombre": "Cliente piloto", "correo": "circuito@example.com",
            "lineas-TOTAL_FORMS": len(articulos), "lineas-INITIAL_FORMS": 0,
        }
        for indice, (mueble, cantidad) in enumerate(articulos):
            datos[f"lineas-{indice}-mueble"] = mueble.pk
            datos[f"lineas-{indice}-cantidad"] = cantidad
        return self.client.post(reverse("venta_multiple"), datos)

    def test_entrada_traslado_venta_varios_muebles_abono_y_despacho(self):
        mesa = Mueble.objects.create(sku="C-MESA", nombre="Mesa", precio=50000)
        silla = Mueble.objects.create(sku="C-SILLA", nombre="Silla", precio=20000)
        mover = reverse("admin:inventario_movimiento_add")
        for mueble, cantidad in ((mesa, 3), (silla, 4)):
            self.assertEqual(self.client.post(mover, {
                "mueble": mueble.pk, "cantidad": cantidad, "operacion": "entrada", "destino": Ubicacion.TALLER,
            }).status_code, 302)
            self.assertEqual(self.client.post(mover, {
                "mueble": mueble.pk, "cantidad": cantidad - 1, "operacion": "traslado",
                "origen": Ubicacion.TALLER, "destino": Ubicacion.LOCAL,
            }).status_code, 302)

        vendedor = self.asignar_rol(GRUPO_VENDEDORES, PERMISOS_VENDEDOR, "ventas-circuito")
        self.client.force_login(vendedor)
        rechazo = self.venta([(mesa, 1), (silla, 4)])
        self.assertContains(rechazo, "Silla: quedan 3 unidades disponibles en el local.")
        self.assertFalse(Pedido.objects.exists())
        self.assertEqual((mesa.stock_en(Ubicacion.LOCAL), silla.stock_en(Ubicacion.LOCAL)), (2, 3))

        respuesta = self.venta([(mesa, 1), (silla, 1), (silla, 1)])
        pedido = Pedido.objects.get()
        detalle = reverse("admin:inventario_pedido_change", args=[pedido.pk])
        self.assertRedirects(respuesta, detalle)
        self.assertEqual(pedido.precio, 90000)
        self.assertEqual(pedido.estado, "Confirmado")
        self.assertEqual(DetalleVenta.objects.count(), 2)
        self.assertEqual((mesa.stock_en(Ubicacion.LOCAL), silla.stock_en(Ubicacion.LOCAL)), (1, 1))
        self.assertEqual((mesa.stock_en(Ubicacion.TALLER), silla.stock_en(Ubicacion.TALLER)), (1, 1))
        self.assertContains(self.client.get(detalle), "Muebles vendidos")

        hoy = timezone.localdate().isoformat()
        self.assertEqual(self.client.post(reverse("admin:inventario_despacho_add"), {
            "pedido": pedido.pk, "modalidad": Despacho.Modalidad.RETIRO, "estado": Despacho.Estado.PROGRAMADO,
            "programado_para_0": hoy, "programado_para_1": "15:00",
        }).status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse("admin:inventario_abono_add"), {
            "pedido": pedido.pk, "monto": 30000, "medio_pago": "transferencia", "referencia": "Abono de prueba",
        }).status_code, 302)
        self.assertEqual(Abono.objects.get().monto, 30000)
        seguimiento = self.client.get(reverse("seguimiento_operativo"))
        self.assertContains(seguimiento, f"Pedido {pedido.pk}")
        self.assertContains(seguimiento, "Retiro en la ubicación de venta")
        self.assertContains(seguimiento, f"${intcomma(60000)} CLP")
        entrega = Despacho.objects.get()
        entrega.programado_para -= timedelta(days=2)
        entrega.save(update_fields=["programado_para"])
        self.assertContains(self.client.get(reverse("seguimiento_operativo")), "Entregas por reprogramar")
        self.assertEqual((mesa.stock_en(Ubicacion.LOCAL), silla.stock_en(Ubicacion.LOCAL)), (1, 1))

    def test_venta_no_ocupa_reservas_y_trabajador_no_puede_vender(self):
        mueble = Mueble.objects.create(sku="R-VENTA", nombre="Repisa reservada", precio=45000)
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.LOCAL, cantidad=1)
        Reserva.objects.create(mueble=mueble, nombre="Ana", correo="ana@example.com", ubicacion=Ubicacion.LOCAL)
        self.assertContains(self.venta([(mueble, 1)]), "quedan 0 unidades disponibles en el local")
        self.assertFalse(Pedido.objects.exists())
        trabajador = self.asignar_rol(GRUPO_TRABAJADORES, PERMISOS_TRABAJADOR, "taller-conteo")
        self.client.force_login(trabajador)
        self.assertEqual(self.venta([(mueble, 1)]).status_code, 403)

    def test_conteo_aplica_ajuste_fraccionario_y_rechaza_referencia_desactualizada(self):
        insumo = Insumo.objects.create(sku="C-BAR", nombre="Barniz", unidad=Insumo.Unidad.LITRO)
        MovimientoInsumo.objects.create(insumo=insumo, destino=Ubicacion.TALLER, cantidad=3, motivo="Entrada")
        trabajador = self.asignar_rol(GRUPO_TRABAJADORES, PERMISOS_TRABAJADOR, "taller-ajuste")
        self.client.force_login(trabajador)
        alta = reverse("admin:inventario_conteoinventario_add")
        lista = reverse("admin:inventario_conteoinventario_changelist")
        self.assertEqual(self.client.post(alta, {
            "insumo": insumo.pk, "cantidad_contada": "2.500", "ubicacion": Ubicacion.LOCAL,
        }).status_code, 302)
        conteo = ConteoInventario.objects.get()
        self.assertEqual(conteo.ubicacion, Ubicacion.TALLER)
        self.assertEqual(conteo.cantidad_registrada, 3)
        accion = {"action": "aplicar_seleccionados", "_selected_action": conteo.pk}
        self.assertContains(self.client.post(lista, accion, follow=True), "aplicado")
        conteo.refresh_from_db()
        self.assertEqual(conteo.movimiento_insumo.motivo, f"Ajuste por conteo {conteo.pk}")
        self.assertEqual(str(insumo.stock_en(Ubicacion.TALLER)), "2.500")
        self.assertEqual(insumo.stock_en(Ubicacion.LOCAL), 0)
        self.assertContains(self.client.post(lista, accion, follow=True), "ya fue aplicado")

        self.assertEqual(self.client.post(alta, {
            "insumo": insumo.pk, "cantidad_contada": "2",
        }).status_code, 302)
        nuevo = ConteoInventario.objects.latest("pk")
        MovimientoInsumo.objects.create(insumo=insumo, destino=Ubicacion.TALLER, cantidad=1, motivo="Entrada")
        MovimientoInsumo.objects.create(insumo=insumo, origen=Ubicacion.TALLER, cantidad=1, motivo="Salida")
        respuesta = self.client.post(lista, {**accion, "_selected_action": nuevo.pk}, follow=True)
        self.assertContains(respuesta, "El stock tuvo movimientos desde el conteo")
        nuevo.refresh_from_db()
        self.assertIsNone(nuevo.aplicado)

    def test_csv_requiere_confirmacion_y_no_duplica_ni_reescribe_stock(self):
        url = reverse("importar_inventario")
        contenido = "sku;nombre;precio;stock_taller;stock_local\nCSV-01;Cómoda;75000;3;1\n"

        def cargar(texto):
            return self.client.post(url, {"archivo": SimpleUploadedFile("muebles.csv", texto.encode(), content_type="text/csv")})

        revision = cargar(contenido)
        self.assertContains(revision, "Aplicar planilla")
        self.assertFalse(Mueble.objects.exists())
        token = self.client.session["importacion_inventario"]["token"]
        self.assertRedirects(self.client.post(url, {"accion": "confirmar", "token": token}), reverse("inventario_operativo"))
        mueble = Mueble.objects.get()
        self.assertEqual((mueble.stock_en(Ubicacion.TALLER), mueble.stock_en(Ubicacion.LOCAL)), (3, 1))
        self.assertFalse(mueble.publicado)
        self.assertContains(cargar(contenido), "Actualizar ficha")
        token = self.client.session["importacion_inventario"]["token"]
        self.assertEqual(self.client.post(url, {"accion": "confirmar", "token": token}).status_code, 302)
        self.assertEqual(mueble.movimientos.count(), 2)
        self.assertContains(cargar(contenido.replace(";3;1", ";3;7")), "ya tiene movimientos")
        self.assertContains(cargar(contenido + "csv-01;Otro;75000;3;1\n"), "repetido en la planilla")

    def test_csv_bloquea_la_confirmacion_si_el_inventario_cambio(self):
        url = reverse("importar_inventario")
        contenido = b"sku,nombre,precio,stock_taller,stock_local\nCSV-02,Repisa,50000,1,1\n"
        self.client.post(url, {"archivo": SimpleUploadedFile("muebles.csv", contenido)})
        token = self.client.session["importacion_inventario"]["token"]
        mueble = Mueble.objects.create(sku="CSV-02", nombre="Repisa registrada aparte")
        respuesta = self.client.post(url, {"accion": "confirmar", "token": token})
        self.assertContains(respuesta, "Los registros cambiaron desde la revisión")
        self.assertFalse(mueble.movimientos.exists())
        self.assertContains(self.client.post(url, {"accion": "confirmar", "token": token}), "ya no está disponible")
