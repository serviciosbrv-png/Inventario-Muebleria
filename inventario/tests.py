from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .admin import MovimientoForm
from .models import (
    ConsumoFabricacion, Despacho, Insumo, Mueble, Movimiento, MovimientoInsumo,
    OrdenFabricacion, Pedido, Reserva, Ubicacion, Visita,
)


class MovimientosInventarioTest(TestCase):
    def test_entrada_y_traslado_actualizan_el_stock_por_ubicacion(self):
        mueble = Mueble.objects.create(sku="CAJ-001", nombre="Cajonera")
        entrada = MovimientoForm(data={
            "operacion": "entrada",
            "mueble": mueble.pk,
            "cantidad": 5,
            "destino": Ubicacion.TALLER,
        })
        self.assertTrue(entrada.is_valid(), entrada.errors)
        entrada.save()

        traslado = MovimientoForm(data={
            "operacion": "traslado",
            "mueble": mueble.pk,
            "cantidad": 2,
            "origen": Ubicacion.TALLER,
            "destino": Ubicacion.LOCAL,
        })
        self.assertTrue(traslado.is_valid(), traslado.errors)
        traslado.save()

        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 3)
        self.assertEqual(mueble.stock_en(Ubicacion.LOCAL), 2)


class ReservasInventarioTest(TestCase):
    def test_solicitud_agotada_y_asignacion_desde_el_panel(self):
        mueble = Mueble.objects.create(sku="M-01", nombre="Mesa")
        catalogo = reverse("catalogo")
        self.assertContains(self.client.get(catalogo), "Agotado")
        respuesta = self.client.post(
            reverse("solicitar_reserva", args=[mueble.pk]),
            {"nombre": "Ana", "correo": "ana@example.com", "ubicacion": "taller"},
            follow=True,
        )
        self.assertContains(respuesta, "Recibimos tu solicitud")
        reserva = Reserva.objects.get()
        self.assertEqual(reserva.estado, "Pendiente")

        administrador = get_user_model().objects.create_superuser(username="admin")
        self.client.force_login(administrador)
        editar = reverse("admin:inventario_reserva_change", args=[reserva.pk])
        datos = {"nombre": reserva.nombre, "correo": reserva.correo, "ubicacion": "taller"}
        respuesta = self.client.post(editar, datos)
        self.assertContains(respuesta, "No quedan unidades disponibles")

        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.TALLER, cantidad=1)
        self.assertContains(self.client.get(catalogo), "Disponible")
        self.assertEqual(self.client.post(editar, datos).status_code, 302)
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado, "Apartada")
        self.assertContains(self.client.get(catalogo), "Agotado")

        otra = Reserva.objects.create(mueble=mueble, nombre="José", correo="jose@example.com")
        respuesta = self.client.post(
            reverse("admin:inventario_reserva_change", args=[otra.pk]),
            {**datos, "nombre": otra.nombre, "correo": otra.correo},
        )
        self.assertContains(respuesta, "No quedan unidades disponibles")

        salida = MovimientoForm(data={
            "operacion": "salida",
            "mueble": mueble.pk,
            "cantidad": 1,
            "origen": Ubicacion.TALLER,
        })
        self.assertFalse(salida.is_valid())
        self.assertIn("Hay 0 unidades", salida.errors["cantidad"][0])

        self.assertEqual(self.client.post(editar, {**datos, "cancelada": "on"}).status_code, 302)
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado, "Cancelada")
        self.assertEqual(reserva.ubicacion, "")
        self.assertContains(self.client.get(catalogo), "Disponible")


class PedidosInventarioTest(TestCase):
    def test_solo_un_pedido_puede_confirmarse_con_la_ultima_unidad(self):
        mueble = Mueble.objects.create(sku="S-01", nombre="Silla", precio=35000)
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.LOCAL, cantidad=1)
        compra = reverse("solicitar_compra", args=[mueble.pk])
        self.assertContains(self.client.get(reverse("catalogo")), "Comprar")
        self.assertContains(self.client.get(compra), "35000")

        datos = {"nombre": "Ana", "correo": "ana@example.com", "precio": 1}
        for nombre in ("Ana", "Luis"):
            respuesta = self.client.post(compra, {**datos, "nombre": nombre}, follow=True)
            self.assertContains(respuesta, "Recibimos el pedido")

        primero, segundo = Pedido.objects.order_by("pk")
        self.assertEqual(primero.precio, 35000)
        self.assertEqual(primero.estado, "Pendiente")
        self.assertEqual(mueble.stock_en(Ubicacion.LOCAL), 1)

        usuario = get_user_model().objects.create_superuser(username="ventas")
        self.client.force_login(usuario)
        editar = reverse("admin:inventario_pedido_change", args=[primero.pk])
        segundo_url = reverse("admin:inventario_pedido_change", args=[segundo.pk])
        confirmar = {"origen": Ubicacion.LOCAL}
        self.assertEqual(self.client.post(editar, confirmar).status_code, 302)
        primero.refresh_from_db()
        self.assertEqual(primero.estado, "Confirmado")
        self.assertEqual(mueble.stock_en(Ubicacion.LOCAL), 0)
        self.assertEqual(self.client.post(editar, confirmar).status_code, 403)
        self.assertContains(self.client.post(segundo_url, confirmar), "No quedan unidades disponibles")
        segundo.refresh_from_db()
        self.assertEqual(segundo.estado, "Pendiente")
        self.assertEqual(mueble.movimientos.count(), 2)
        self.assertContains(self.client.get(reverse("catalogo")), "Solicitar reserva")
        self.assertRedirects(
            self.client.post(compra, datos),
            reverse("solicitar_reserva", args=[mueble.pk]),
        )
        self.assertEqual(Pedido.objects.count(), 2)


class OperacionesMuebleriaTest(TestCase):
    def setUp(self):
        usuario = get_user_model().objects.create_superuser(username="operaciones")
        self.client.force_login(usuario)

    def test_visita_desde_catalogo_y_agenda_del_encargado(self):
        url = reverse("solicitar_visita")
        self.assertContains(self.client.get(url), "Solicitar una visita")
        datos = {
            "nombre": "Ana", "correo": "ana@example.com", "comuna": "Colbún",
            "direccion": "Dirección de prueba", "proyecto": "Mueble a medida",
        }
        self.assertContains(self.client.post(url, datos, follow=True), "Recibimos tu solicitud")
        visita = Visita.objects.get()
        self.assertEqual(visita.estado, Visita.Estado.SOLICITADA)
        editar = reverse("admin:inventario_visita_change", args=[visita.pk])
        datos["estado"] = Visita.Estado.AGENDADA
        self.assertContains(self.client.post(editar, datos), "Indica la fecha y hora acordadas.")
        datos.update({"agendada_para_0": "2027-03-05", "agendada_para_1": "10:00", "cotizacion": 125000})
        self.assertEqual(self.client.post(editar, datos).status_code, 302)
        visita.refresh_from_db()
        self.assertEqual(visita.estado, Visita.Estado.AGENDADA)
        self.assertEqual(visita.cotizacion, 125000)

    def test_despacho_exige_una_venta_confirmada_y_no_descuenta_stock_otra_vez(self):
        mueble = Mueble.objects.create(sku="D-01", nombre="Mesa")
        pedido = Pedido.objects.create(mueble=mueble, nombre="Ana", correo="ana@example.com", precio=85000)
        agregar = reverse("admin:inventario_despacho_add")
        datos = {"pedido": pedido.pk, "modalidad": Despacho.Modalidad.RETIRO, "estado": Despacho.Estado.PENDIENTE}
        self.assertEqual(self.client.post(agregar, datos).status_code, 200)
        self.assertFalse(Despacho.objects.exists())

        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.TALLER, cantidad=1)
        pedido.movimiento = Movimiento.objects.create(mueble=mueble, origen=Ubicacion.TALLER, cantidad=1)
        pedido.save(update_fields=["movimiento"])
        self.assertEqual(self.client.post(agregar, datos).status_code, 302)

        despacho = Despacho.objects.get()
        editar = reverse("admin:inventario_despacho_change", args=[despacho.pk])
        datos["estado"] = Despacho.Estado.ENTREGADO
        self.assertEqual(self.client.post(editar, datos).status_code, 302)
        despacho.refresh_from_db()
        self.assertEqual(despacho.estado, Despacho.Estado.ENTREGADO)
        self.assertEqual(mueble.movimientos.count(), 2)
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 0)

    def test_movimientos_fraccionarios_de_insumos_por_ubicacion(self):
        insumo = Insumo.objects.create(sku="I-01", nombre="Barniz", unidad=Insumo.Unidad.LITRO)
        agregar = reverse("admin:inventario_movimientoinsumo_add")
        datos = {"insumo": insumo.pk, "motivo": "Prueba"}
        entrada = {**datos, "operacion": "entrada", "cantidad": "1.250", "destino": Ubicacion.TALLER}
        self.assertEqual(self.client.post(agregar, entrada).status_code, 302)
        traslado = {
            **datos, "operacion": "traslado", "cantidad": "0.500",
            "origen": Ubicacion.TALLER, "destino": Ubicacion.LOCAL,
        }
        self.assertEqual(self.client.post(agregar, traslado).status_code, 302)
        salida = {**datos, "operacion": "salida", "cantidad": "0.501", "origen": Ubicacion.LOCAL}
        self.assertContains(self.client.post(agregar, salida), "La cantidad supera el stock del origen.")
        self.assertEqual(insumo.stock_en(Ubicacion.TALLER), Decimal("0.750"))
        self.assertEqual(insumo.stock_en(Ubicacion.LOCAL), Decimal("0.500"))

    def test_orden_fabricacion_revierte_consumos_si_un_insumo_no_alcanza(self):
        mueble = Mueble.objects.create(sku="F-01", nombre="Repisa")
        orden = OrdenFabricacion.objects.create(mueble=mueble, cantidad=2)
        barniz = Insumo.objects.create(sku="B-01", nombre="Barniz", unidad=Insumo.Unidad.LITRO)
        madera = Insumo.objects.create(sku="M-02", nombre="Madera", unidad=Insumo.Unidad.METRO)
        ConsumoFabricacion.objects.create(orden=orden, insumo=barniz, cantidad=Decimal("0.300"))
        ConsumoFabricacion.objects.create(orden=orden, insumo=madera, cantidad=Decimal("2.500"))
        MovimientoInsumo.objects.create(insumo=barniz, destino=Ubicacion.TALLER, cantidad=1, motivo="Compra")

        url = reverse("admin:inventario_ordenfabricacion_changelist")
        accion = {"action": "finalizar_ordenes", "_selected_action": orden.pk}
        mensaje = self.client.post(url, accion, follow=True)
        self.assertContains(mensaje, "La cantidad supera el stock del origen")
        self.assertEqual(barniz.stock_en(Ubicacion.TALLER), 1)
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 0)
        self.assertFalse(orden.salidas.exists())

        MovimientoInsumo.objects.create(insumo=madera, destino=Ubicacion.TALLER, cantidad=3, motivo="Compra")
        self.assertContains(self.client.post(url, accion, follow=True), "Inventario actualizado")
        orden.refresh_from_db()
        self.assertEqual(orden.estado, "Terminada")
        self.assertEqual(orden.salidas.count(), 2)
        self.assertEqual(madera.stock_en(Ubicacion.TALLER), Decimal("0.500"))
        self.assertEqual(barniz.stock_en(Ubicacion.TALLER), Decimal("0.700"))
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 2)
        self.assertContains(self.client.post(url, accion, follow=True), "La orden ya está terminada")
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 2)

    def test_convertir_reserva_en_venta_consumiendo_la_unidad_apartada(self):
        mueble = Mueble.objects.create(sku="R-01", nombre="Silla", precio=35000)
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.TALLER, cantidad=1)
        reserva = Reserva.objects.create(
            mueble=mueble, nombre="Ana", correo="ana@example.com", ubicacion=Ubicacion.TALLER
        )
        url = reverse("admin:inventario_reserva_changelist")
        accion = {"action": "convertir_en_ventas", "_selected_action": reserva.pk}
        self.assertContains(self.client.post(url, accion, follow=True), "vendida en el pedido")
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado, "Vendida")
        self.assertEqual(reserva.pedido.estado, "Confirmado")
        self.assertEqual(reserva.pedido.movimiento.origen, Ubicacion.TALLER)
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 0)
        self.assertEqual(mueble.disponible_en(Ubicacion.TALLER), 0)
        self.assertContains(self.client.post(url, accion, follow=True), "pendiente de venta")
        self.assertEqual(Pedido.objects.count(), 1)

    def test_abonos_solo_para_ventas_confirmadas_y_hasta_el_saldo(self):
        mueble = Mueble.objects.create(sku="P-01", nombre="Velador")
        pedido = Pedido.objects.create(
            mueble=mueble, nombre="Ana", correo="ana@example.com", precio=45000
        )
        agregar = reverse("admin:inventario_abono_add")
        datos = {"pedido": pedido.pk, "monto": 20000, "medio_pago": "transferencia", "referencia": "Transferencia"}
        self.assertEqual(self.client.post(agregar, datos).status_code, 200)
        self.assertFalse(pedido.abonos.exists())

        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.LOCAL, cantidad=1)
        pedido.movimiento = Movimiento.objects.create(mueble=mueble, origen=Ubicacion.LOCAL, cantidad=1)
        pedido.save(update_fields=["movimiento"])
        self.assertEqual(self.client.post(agregar, datos).status_code, 302)
        self.assertContains(self.client.post(agregar, {**datos, "monto": 25001, "medio_pago": "transferencia"}), "supera el saldo")
        self.assertEqual(self.client.post(agregar, {**datos, "monto": 25000, "medio_pago": "transferencia"}).status_code, 302)
        self.assertEqual(pedido.abonos.count(), 2)
        detalle = reverse("admin:inventario_pedido_change", args=[pedido.pk])
        self.assertContains(self.client.get(detalle), "Saldo (CLP)")


class PresentacionMuebleriaTest(TestCase):
    def test_catalogo_filtra_y_oculta_productos_en_todas_las_rutas_publicas(self):
        mesa = Mueble.objects.create(
            sku="CAT-01", nombre="Mesa roble", categoria=Mueble.Categoria.COMEDOR,
            descripcion="Cubierta maciza", material="Roble", medidas="140 × 75 × 80 cm",
        )
        Mueble.objects.create(sku="CAT-02", nombre="Banqueta", categoria=Mueble.Categoria.LIVING)
        oculto = Mueble.objects.create(sku="CAT-03", nombre="Mueble oculto", publicado=False, precio=10000)
        respuesta = self.client.get(reverse("catalogo"), {"q": "roble", "categoria": "comedor"})
        self.assertContains(respuesta, "Mesa roble")
        self.assertNotContains(respuesta, "Banqueta")
        self.assertNotContains(respuesta, "Mueble oculto")
        ficha = self.client.get(reverse("detalle_mueble", args=[mesa.pk]))
        self.assertContains(ficha, "Roble")
        self.assertContains(ficha, "140 × 75 × 80 cm")
        for ruta in ("detalle_mueble", "solicitar_reserva", "solicitar_compra"):
            self.assertEqual(self.client.get(reverse(ruta, args=[oculto.pk])).status_code, 404)

    def test_foto_se_puede_cargar_desde_el_panel_y_aparece_en_la_ficha(self):
        from io import BytesIO
        from tempfile import TemporaryDirectory

        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from PIL import Image

        self.client.force_login(get_user_model().objects.create_superuser(username="catalogo"))
        imagen = BytesIO()
        Image.new("RGB", (16, 16), "#b38f66").save(imagen, format="PNG")
        foto = SimpleUploadedFile("mueble.png", imagen.getvalue(), content_type="image/png")
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            respuesta = self.client.post(reverse("admin:inventario_mueble_add"), {
                "sku": "FOTO-01", "nombre": "Mesa con foto", "publicado": "on", "foto": foto,
                "minimo_taller": 2, "minimo_local": 2,
            })
            self.assertEqual(respuesta.status_code, 302)
            mueble = Mueble.objects.get(sku="FOTO-01")
            self.assertTrue(mueble.foto.storage.exists(mueble.foto.name))
            self.assertContains(
                self.client.get(reverse("detalle_mueble", args=[mueble.pk])),
                mueble.foto.url,
            )

    def test_panel_muestra_pendientes_segun_permisos(self):
        from django.contrib.auth.models import Permission

        mueble = Mueble.objects.create(sku="PANEL-01", nombre="Velador")
        Pedido.objects.create(mueble=mueble, nombre="Ana", correo="ana@example.com", precio=15000)
        Reserva.objects.create(mueble=mueble, nombre="Luz", correo="luz@example.com")
        usuario = get_user_model().objects.create_user(username="ventas-local", is_staff=True)
        usuario.user_permissions.add(Permission.objects.get(
            content_type__app_label="inventario", codename="view_pedido",
        ))
        self.client.force_login(usuario)
        respuesta = self.client.get(reverse("admin:index"))
        self.assertContains(respuesta, "Pedidos pendientes")
        self.assertContains(respuesta, "<strong>1</strong>", html=True)
        self.assertNotContains(respuesta, "Reservas por asignar")
        self.assertNotContains(respuesta, "Taller y fabricación")
        pedidos = self.client.get(reverse("admin:inventario_pedido_changelist"), {"estado": "pendiente"})
        self.assertContains(pedidos, "Ana")

    def test_inventario_separa_ubicaciones_y_conserva_fichas_sin_stock(self):
        usuario = get_user_model().objects.create_superuser(username="inventario-por-ubicacion")
        self.client.force_login(usuario)
        taller = Mueble.objects.create(sku="Z-TALLER", nombre="Mueble solo taller")
        local = Mueble.objects.create(sku="Z-LOCAL", nombre="Mueble solo local")
        Mueble.objects.create(sku="Z-BORRADOR", nombre="Borrador sin existencias", publicado=False)
        Movimiento.objects.create(mueble=taller, destino=Ubicacion.TALLER, cantidad=1)
        Movimiento.objects.create(mueble=local, destino=Ubicacion.LOCAL, cantidad=2)

        muebles = reverse("admin:inventario_mueble_changelist")
        respuesta = self.client.get(muebles, {"stock_en": "taller"})
        self.assertContains(respuesta, taller.nombre)
        self.assertNotContains(respuesta, local.nombre)
        respuesta = self.client.get(muebles, {"stock_en": "local"})
        self.assertContains(respuesta, local.nombre)
        self.assertNotContains(respuesta, taller.nombre)
        self.assertContains(self.client.get(muebles, {"stock_en": "sin_stock"}), "Borrador sin existencias")

        Movimiento.objects.create(mueble=taller, origen=Ubicacion.TALLER, destino=Ubicacion.LOCAL, cantidad=1)
        self.assertNotContains(self.client.get(muebles, {"stock_en": "taller"}), taller.nombre)
        self.assertContains(self.client.get(muebles, {"stock_en": "local"}), taller.nombre)

        insumo = Insumo.objects.create(sku="Z-BARNIZ", nombre="Barniz taller", unidad=Insumo.Unidad.LITRO)
        MovimientoInsumo.objects.create(insumo=insumo, destino=Ubicacion.TALLER, cantidad=Decimal("0.5"), motivo="Compra")
        insumos = reverse("admin:inventario_insumo_changelist")
        self.assertContains(self.client.get(insumos, {"stock_en": "taller"}), insumo.nombre)
        self.assertNotContains(self.client.get(insumos, {"stock_en": "local"}), insumo.nombre)
        self.assertContains(self.client.get(reverse("admin:index")), f'{muebles}?stock_en=local')

    def test_ficha_unificada_muestra_venta_abonos_y_entrega_segun_permisos(self):
        from django.contrib.auth.models import Permission

        mueble = Mueble.objects.create(sku="PILOTO-MESA", nombre="Mesa piloto", precio=50000)
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.TALLER, cantidad=1)
        compra = reverse("solicitar_compra", args=[mueble.pk])
        self.assertEqual(self.client.post(compra, {"nombre": "Ana", "correo": "ana@example.com"}).status_code, 302)
        pedido = Pedido.objects.get()
        detalle = reverse("admin:inventario_pedido_change", args=[pedido.pk])
        usuario = get_user_model().objects.create_superuser(username="pedido-piloto")
        self.client.force_login(usuario)
        self.assertNotContains(self.client.get(detalle), "Historial de abonos")
        self.assertEqual(self.client.post(detalle, {"origen": Ubicacion.TALLER}).status_code, 302)

        abono_url = reverse("admin:inventario_abono_add")
        entrega_url = reverse("admin:inventario_despacho_add")
        self.assertContains(self.client.get(detalle), f"{entrega_url}?pedido={pedido.pk}")
        self.assertEqual(self.client.post(abono_url, {
            "pedido": pedido.pk, "monto": 15000, "medio_pago": "transferencia", "referencia": "Abono piloto",
        }).status_code, 302)
        self.assertEqual(self.client.post(entrega_url, {
            "pedido": pedido.pk, "modalidad": Despacho.Modalidad.RETIRO, "estado": Despacho.Estado.ENTREGADO,
        }).status_code, 302)

        respuesta = self.client.get(detalle)
        for texto in ("Venta confirmada", "Taller / fábrica", "Abono piloto", "Entregado o retirado"):
            self.assertContains(respuesta, texto)
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 0)
        usuario = get_user_model().objects.create_user(username="consulta-piloto", is_staff=True)
        usuario.user_permissions.add(Permission.objects.get(
            content_type__app_label="inventario", codename="view_pedido",
        ))
        self.client.force_login(usuario)
        respuesta = self.client.get(detalle)
        self.assertContains(respuesta, "Venta confirmada")
        self.assertNotContains(respuesta, "Historial de abonos")
        self.assertNotContains(respuesta, "Entregado o retirado")

    def test_vendedor_admin_limita_stock_y_registra_solicitudes_y_agenda(self):
        from django.contrib.auth.models import Group, Permission

        from .models import SolicitudMedida
        from .roles import GRUPO_VENDEDORES, PERMISOS_VENDEDOR

        grupo = Group.objects.create(name=GRUPO_VENDEDORES)
        permisos = [f"{accion}_{modelo}" for modelo, acciones in PERMISOS_VENDEDOR.items() for accion in acciones]
        grupo.permissions.set(Permission.objects.filter(content_type__app_label="inventario", codename__in=permisos))
        usuario = get_user_model().objects.create_user(username="ventas-local-piloto", is_staff=True)
        usuario.groups.add(grupo)
        self.client.force_login(usuario)
        mueble = Mueble.objects.create(sku="VENTA-01", nombre="Mesa local", precio=50000)
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.TALLER, cantidad=3)

        stock = self.client.get(reverse("admin:inventario_mueble_changelist"))
        self.assertContains(stock, "Taller")
        self.assertContains(stock, "Local de ventas")
        self.assertEqual(self.client.get(reverse("admin:inventario_insumo_changelist")).status_code, 403)
        entrada = reverse("admin:inventario_movimiento_add")
        datos_entrada = {"mueble": mueble.pk, "cantidad": 2}
        self.assertEqual(self.client.post(entrada, {
            **datos_entrada, "operacion": "traslado", "origen": "local", "destino": "taller",
        }).status_code, 200)
        self.assertEqual(mueble.stock_en(Ubicacion.LOCAL), 0)
        self.assertEqual(self.client.post(entrada, datos_entrada).status_code, 302)
        self.assertEqual(mueble.stock_en(Ubicacion.LOCAL), 2)
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 3)

        datos_cliente = {"nombre": "Ana", "correo": "ana@example.com"}
        venta_url = reverse("admin:inventario_pedido_add")
        self.assertEqual(self.client.post(venta_url, {
            **datos_cliente, "mueble": mueble.pk, "precio": 1, "origen": "taller",
        }).status_code, 302)
        venta = Pedido.objects.get()
        self.assertEqual((venta.precio, venta.movimiento.origen), (50000, Ubicacion.LOCAL))
        self.assertEqual(mueble.stock_en(Ubicacion.LOCAL), 1)

        solicitud = Pedido.objects.create(mueble=mueble, precio=50000, **datos_cliente)
        detalle = reverse("admin:inventario_pedido_change", args=[solicitud.pk])
        self.assertContains(self.client.get(detalle), "Registrar entrega")
        agenda = reverse("admin:inventario_despacho_add")
        datos_agenda = {
            "pedido": solicitud.pk, "modalidad": Despacho.Modalidad.RETIRO,
            "programado_para_0": "2027-03-10", "programado_para_1": "11:00",
        }
        self.assertEqual(self.client.post(agenda, {
            **datos_agenda, "estado": Despacho.Estado.ENTREGADO,
        }).status_code, 200)
        self.assertFalse(Despacho.objects.exists())
        self.assertEqual(self.client.post(agenda, {
            **datos_agenda, "estado": Despacho.Estado.PROGRAMADO,
        }).status_code, 302)
        self.assertEqual(mueble.stock_en(Ubicacion.LOCAL), 1)
        self.assertEqual(self.client.post(detalle, {"origen": Ubicacion.TALLER}).status_code, 200)
        solicitud.refresh_from_db()
        self.assertIsNone(solicitud.movimiento_id)
        self.assertEqual(self.client.post(detalle, {"origen": Ubicacion.LOCAL}).status_code, 302)
        self.assertEqual(mueble.stock_en(Ubicacion.LOCAL), 0)
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 3)
        self.assertContains(self.client.post(venta_url, {
            **datos_cliente, "mueble": mueble.pk,
        }), "No quedan unidades disponibles en el local.")

        reserva_url = reverse("admin:inventario_reserva_add")
        self.assertEqual(self.client.post(reserva_url, {
            **datos_cliente, "mueble": mueble.pk, "ubicacion": Ubicacion.TALLER,
        }).status_code, 302)
        self.assertEqual(Reserva.objects.get().estado, "Pendiente")
        self.assertEqual(self.client.post(reverse("admin:inventario_visita_add"), {
            **datos_cliente, "comuna": "Colbún", "direccion": "Dirección de prueba",
            "proyecto": "Medición de cocina", "estado": Visita.Estado.REALIZADA,
        }).status_code, 302)
        self.assertEqual(Visita.objects.get().estado, Visita.Estado.SOLICITADA)
        self.assertEqual(self.client.post(reverse("admin:inventario_solicitudmedida_add"), {
            "nombre": "Ana", "contacto": "ana@example.com", "descripcion": "Mueble esquinero",
        }).status_code, 302)
        self.assertEqual(SolicitudMedida.objects.get().nombre, "Ana")

    def test_trabajador_gestiona_taller_y_solo_consulta_stock_del_local(self):
        from django.contrib.auth.models import Group, Permission

        from .roles import GRUPO_TRABAJADORES, PERMISOS_TRABAJADOR

        grupo = Group.objects.create(name=GRUPO_TRABAJADORES)
        codigos = [f"{accion}_{modelo}" for modelo, acciones in PERMISOS_TRABAJADOR.items() for accion in acciones]
        grupo.permissions.set(Permission.objects.filter(content_type__app_label="inventario", codename__in=codigos))
        trabajador = get_user_model().objects.create_user(username="trabajador-prueba", is_staff=True)
        trabajador.groups.add(grupo)
        self.client.force_login(trabajador)

        compartido = Mueble.objects.create(sku="L-01", nombre="Mesa del local", precio=73500)
        movimiento_local = Movimiento.objects.create(mueble=compartido, destino=Ubicacion.LOCAL, cantidad=9)

        panel = self.client.get(reverse("admin:index"))
        self.assertContains(panel, "Taller / fábrica")
        self.assertContains(panel, "Local de ventas · Consulta de stock")
        self.assertNotContains(panel, "Ventas y clientes")
        filtro = reverse("admin:inventario_mueble_changelist")
        consulta_local = self.client.get(filtro, {"stock_en": Ubicacion.LOCAL})
        self.assertContains(consulta_local, compartido.nombre)
        self.assertNotContains(consulta_local, "73500")
        self.assertEqual(self.client.get(reverse("admin:inventario_pedido_changelist")).status_code, 403)

        detalle_local = reverse("admin:inventario_mueble_change", args=[compartido.pk])
        self.assertContains(self.client.get(detalle_local), "Stock por ubicación")
        self.assertEqual(self.client.post(detalle_local, {"nombre": "Cambiado"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:inventario_movimiento_change", args=[movimiento_local.pk])).status_code, 302)

        nuevo = {"sku": "T-01", "nombre": "Mesa del taller", "publicado": "on", "precio": 1}
        self.assertEqual(self.client.post(reverse("admin:inventario_mueble_add"), nuevo).status_code, 302)
        mueble = Mueble.objects.get(sku="T-01")
        self.assertFalse(mueble.publicado)
        self.assertIsNone(mueble.precio)
        detalle = reverse("admin:inventario_mueble_change", args=[mueble.pk])
        self.assertEqual(self.client.post(detalle, {**nuevo, "nombre": "Mesa corregida"}).status_code, 302)

        entrada = reverse("admin:inventario_movimiento_add")
        datos = {"mueble": mueble.pk, "cantidad": 3, "operacion": "entrada"}
        self.assertEqual(self.client.post(entrada, {**datos, "destino": "local"}).status_code, 200)
        self.assertEqual(self.client.post(entrada, {**datos, "operacion": "traslado"}).status_code, 200)
        self.assertEqual(self.client.post(entrada, datos).status_code, 302)
        self.assertEqual(self.client.post(entrada, {**datos, "operacion": "salida", "cantidad": 1}).status_code, 302)
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 2)
        self.assertEqual(mueble.stock_en(Ubicacion.LOCAL), 0)
        self.assertEqual(compartido.stock_en(Ubicacion.LOCAL), 9)

        agregar_insumo = reverse("admin:inventario_insumo_add")
        self.assertEqual(self.client.post(agregar_insumo, {
            "sku": "T-I", "nombre": "Barniz", "unidad": Insumo.Unidad.LITRO,
        }).status_code, 302)
        insumo = Insumo.objects.get()
        entrada_insumo = reverse("admin:inventario_movimientoinsumo_add")
        datos_insumo = {"insumo": insumo.pk, "cantidad": "1.5", "motivo": "Reposición", "operacion": "entrada"}
        self.assertEqual(self.client.post(entrada_insumo, {**datos_insumo, "destino": "local"}).status_code, 200)
        self.assertEqual(self.client.post(entrada_insumo, datos_insumo).status_code, 302)
        self.assertEqual(insumo.stock_en(Ubicacion.TALLER), Decimal("1.500"))
        self.assertEqual(insumo.stock_en(Ubicacion.LOCAL), Decimal("0.000"))

        orden = OrdenFabricacion.objects.create(mueble=mueble, cantidad=1)
        ConsumoFabricacion.objects.create(orden=orden, insumo=insumo, cantidad=Decimal("0.5"))
        url = reverse("admin:inventario_ordenfabricacion_changelist")
        self.assertContains(self.client.post(url, {
            "action": "finalizar_ordenes", "_selected_action": orden.pk,
        }, follow=True), "Inventario actualizado")
        self.assertEqual(insumo.stock_en(Ubicacion.TALLER), Decimal("1.000"))
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 3)

    def test_inicio_de_sesion_dirige_al_panel_del_rol_y_protege_las_rutas(self):
        from django.contrib.auth.models import Group

        from .roles import GRUPO_TRABAJADORES, GRUPO_VENDEDORES

        usuarios = get_user_model()
        clave = "Prueba-Ingreso-75"
        administrador = usuarios.objects.create_superuser(username="admin-acceso", password=clave)
        vendedor = usuarios.objects.create_user(username="ventas-acceso", password=clave, is_staff=True)
        trabajador = usuarios.objects.create_user(username="taller-acceso", password=clave, is_staff=True)
        cliente = usuarios.objects.create_user(username="cliente-acceso", password=clave)
        vendedor.groups.add(Group.objects.create(name=GRUPO_VENDEDORES))
        trabajador.groups.add(Group.objects.create(name=GRUPO_TRABAJADORES))
        ingreso = reverse("ingresar")
        taller = reverse("panel_taller")
        ventas = reverse("panel_ventas")
        inicio = reverse("admin:index")

        self.assertContains(self.client.get(ingreso), "Iniciar sesión")
        self.assertRedirects(self.client.get(ventas), f"{reverse('inicio')}?next={ventas}")
        self.assertEqual(self.client.post(ingreso, {"username": administrador.username, "password": "incorrecta"}).status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.post(ingreso, {"username": cliente.username, "password": clave}).status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

        for usuario, destino, bloqueado in ((vendedor, ventas, taller), (trabajador, taller, ventas), (administrador, inicio, ventas)):
            respuesta = self.client.post(ingreso, {
                "username": usuario.username, "password": clave, "next": bloqueado,
            })
            self.assertRedirects(respuesta, destino)
            self.assertEqual(self.client.get(bloqueado).status_code, 403)
            self.assertEqual(self.client.get(reverse("salir")).status_code, 405)
            self.assertRedirects(self.client.post(reverse("salir")), reverse("inicio"))


    def test_venta_muestra_precio_y_stock_local_libre_y_el_retiro_descarta_la_direccion(self):
        usuario = get_user_model().objects.create_superuser(username="diseno-operaciones")
        self.client.force_login(usuario)
        mueble = Mueble.objects.create(sku="DISEÑO-01", nombre="Mesa", precio=50000)
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.LOCAL, cantidad=3)
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.TALLER, cantidad=8)
        Reserva.objects.create(
            mueble=mueble, nombre="Ana", correo="ana@example.com", ubicacion=Ubicacion.LOCAL,
        )

        captura = self.client.get(reverse("admin:inventario_pedido_add"))
        for atributo in ('data-precio="50000"', 'data-disponible="2"', 'id="resumen-venta-local"'):
            self.assertContains(captura, atributo)
        self.assertContains(captura, "Mi panel")

        movimiento = Movimiento.objects.create(mueble=mueble, origen=Ubicacion.LOCAL, cantidad=1)
        pedido = Pedido.objects.create(
            mueble=mueble, movimiento=movimiento, precio=50000, nombre="Cliente", correo="c@example.com",
        )
        url = reverse("admin:inventario_despacho_add")
        datos = {"pedido": pedido.pk, "estado": Despacho.Estado.PENDIENTE}
        entrega = self.client.post(url, {**datos, "modalidad": Despacho.Modalidad.ENVIO})
        self.assertContains(entrega, "Indica la dirección de entrega.")
        retiro = self.client.post(url, {
            **datos, "modalidad": Despacho.Modalidad.RETIRO, "comuna": "Colbún", "direccion": "Dirección anterior",
        })
        self.assertEqual(retiro.status_code, 302)
        despacho = Despacho.objects.get(pedido=pedido)
        self.assertEqual((despacho.comuna, despacho.direccion), ("", ""))

    def test_inventario_operativo_muestra_fisico_reservado_y_disponible(self):
        usuario = get_user_model().objects.create_superuser(username="inventario-redisenado")
        self.client.force_login(usuario)
        mueble = Mueble.objects.create(sku="BR-FICHA", nombre="Mesa de muestra", precio=48000, material="Pino")
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.TALLER, cantidad=4)
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.LOCAL, cantidad=3)
        Reserva.objects.create(mueble=mueble, nombre="Eva", correo="e@example.com", ubicacion=Ubicacion.LOCAL)

        url = reverse("inventario_operativo")
        for vista in ("tabla", "catalogo"):
            pagina = self.client.get(url, {"vista": vista, "ubicacion": "local", "q": "BR-FICHA"})
            self.assertContains(pagina, mueble.nombre)
            self.assertContains(pagina, "Local de ventas")
        ficha = self.client.get(reverse("ficha_operativa", args=[mueble.pk]))
        self.assertContains(ficha, "Distribución de existencias")
        self.assertContains(ficha, '<tr><th scope="row">Local de ventas</th><td>3</td><td>1</td><td>2</td><td>2</td></tr>', html=True)
        self.assertContains(self.client.get(reverse("punto_venta")), mueble.nombre)

    def test_paneles_nuevos_respetan_roles_y_reportan_ventas_confirmadas(self):
        from django.contrib.auth.models import Group, Permission

        from .models import SolicitudMedida
        from .operacion import ventas_periodo
        from .roles import GRUPO_TRABAJADORES, PERMISOS_TRABAJADOR

        propietario = get_user_model().objects.create_superuser(username="propietario-redisenado")
        self.client.force_login(propietario)
        mueble = Mueble.objects.create(sku="BR-REP", nombre="Repisa de muestra", precio=45000)
        salida = Movimiento.objects.create(mueble=mueble, origen=Ubicacion.LOCAL, cantidad=1)
        Pedido.objects.create(mueble=mueble, nombre="Ana", correo="ana@example.com", precio=45000, movimiento=salida)
        Pedido.objects.create(mueble=mueble, nombre="Eva", correo="eva@example.com", precio=45000)
        OrdenFabricacion.objects.create(mueble=mueble, cantidad=2, en_proceso=True)
        SolicitudMedida.objects.create(nombre="Cliente medidas", contacto="c@example.com", descripcion="Repisa a medida")
        self.assertEqual(ventas_periodo(Pedido.objects.all(), 7)["total"], 45000)
        rutas = ("agenda_operativa", "clientes_operativo", "proyectos_operativo", "reportes_operativo", "fabricacion_tablero", "auditoria_operativa")
        for ruta in rutas:
            self.assertEqual(self.client.get(reverse(ruta)).status_code, 200)

        grupo = Group.objects.create(name=GRUPO_TRABAJADORES)
        codigos = [f"{accion}_{modelo}" for modelo, acciones in PERMISOS_TRABAJADOR.items() for accion in acciones]
        grupo.permissions.set(Permission.objects.filter(content_type__app_label="inventario", codename__in=codigos))
        trabajador = get_user_model().objects.create_user(username="taller-redisenado", is_staff=True)
        trabajador.groups.add(grupo)
        self.client.force_login(trabajador)
        self.assertContains(self.client.get(reverse("fabricacion_tablero")), "Repisa de muestra")
        for ruta in ("agenda_operativa", "clientes_operativo", "proyectos_operativo", "reportes_operativo", "auditoria_operativa", "punto_venta"):
            self.assertEqual(self.client.get(reverse(ruta)).status_code, 403)

    def test_minimos_sugieren_traslado_solo_del_excedente_y_reposicion_del_resto(self):
        from django.contrib import admin
        from django.test import RequestFactory

        from .operacion import alertas_stock

        usuario = get_user_model().objects.create_superuser(username="minimos-locales")
        self.client.force_login(usuario)
        mueble = Mueble.objects.create(
            sku="MIN-01", nombre="Mueble a reponer", minimo_taller=3, minimo_local=5,
        )
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.TALLER, cantidad=7)
        Movimiento.objects.create(mueble=mueble, destino=Ubicacion.LOCAL, cantidad=1)
        for _ in range(2):
            Reserva.objects.create(
                mueble=mueble, nombre="Ana", correo="ana@example.com", ubicacion=Ubicacion.TALLER,
            )
        admin_mueble = admin.site.get_model_admin(Mueble)
        solicitud = RequestFactory().get("/")
        solicitud.user = usuario
        consulta = admin_mueble.get_queryset(solicitud)
        alerta, = alertas_stock(consulta)
        self.assertEqual((alerta["trasladar"], alerta["reponer"]), (2, 2))
        pagina = self.client.get(reverse("reposicion_operativa"))
        self.assertContains(pagina, "Trasladar 2 al local")
        self.assertContains(pagina, "Fabricar o reponer 2")
        self.assertContains(self.client.get(reverse("admin:index")), "1 mueble bajo el mínimo")

        mueble.minimo_local = 0
        mueble.save(update_fields=["minimo_local"])
        self.assertEqual(alertas_stock(consulta), [])
        self.assertEqual(mueble.stock_en(Ubicacion.LOCAL), 1)
        self.assertEqual(mueble.stock_en(Ubicacion.TALLER), 7)

    def test_la_portada_es_el_acceso_y_el_catalogo_sigue_siendo_publico(self):
        mueble = Mueble.objects.create(sku="PORTADA-01", nombre="Mesa en catálogo")
        inicio = self.client.get("/")
        self.assertContains(inicio, "Iniciar sesión")
        self.assertNotContains(inicio, mueble.nombre)
        self.assertContains(self.client.get(reverse("catalogo")), mueble.nombre)

        usuario = get_user_model().objects.create_superuser(
            username="admin-portada", password="Acceso-Portada-40",
        )
        self.assertRedirects(
            self.client.post("/", {"username": usuario.username, "password": "Acceso-Portada-40"}),
            reverse("admin:index"),
        )
        self.assertRedirects(self.client.get("/"), reverse("admin:index"))

    def test_acceso_y_cierre_admin_usan_el_formulario_central_y_rutas_relativas(self):
        from django.contrib.auth.models import Group

        from .roles import GRUPO_VENDEDORES

        vendedor = get_user_model().objects.create_user(
            username="vendedor-acceso-admin", password="Clave-de-prueba-01", is_staff=True,
        )
        vendedor.groups.add(Group.objects.create(name=GRUPO_VENDEDORES))
        inicio = reverse("inicio")
        acceso = reverse("admin:login")
        self.assertRedirects(self.client.get(acceso, {"next": "/admin/"}), inicio)
        respuesta = self.client.post(acceso, {
            "username": vendedor.username, "password": "Clave-de-prueba-01",
            "next": "http://127.0.0.1:8000/admin/",
        })
        self.assertRedirects(respuesta, reverse("panel_ventas"))

        salir_admin = reverse("admin:logout")
        self.assertEqual(self.client.get(salir_admin).status_code, 405)
        respuesta = self.client.post(salir_admin, {"next": "http://127.0.0.1:8001/admin/"})
        self.assertRedirects(respuesta, inicio)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(self.client.get(acceso), inicio)
