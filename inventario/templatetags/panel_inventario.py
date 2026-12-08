from django import template
from django.contrib import admin
from django.db.models import Sum

from inventario.models import Despacho, Mueble, Movimiento, Pedido, Reserva, Ubicacion, Visita
from inventario.operacion import existencias, ventas_periodo

from inventario.roles import es_trabajador

register = template.Library()


@register.simple_tag(takes_context=True)
def resumen_panel(context, app_list):
    solo_taller = es_trabajador(context.request)
    modelos = {
        modelo["object_name"]: modelo
        for app in app_list if app["app_label"] == "inventario"
        for modelo in app["models"]
    }
    pendientes = (
        ("Pedido", "Pedidos pendientes", "estado=pendiente", {"movimiento__isnull": True}),
        ("Reserva", "Reservas por asignar", "estado=pendiente", {"cancelada": False, "ubicacion": "", "pedido__isnull": True}),
        ("Visita", "Visitas por agendar", "estado__exact=solicitada", {"estado": Visita.Estado.SOLICITADA}),
        ("Despacho", "Entregas por coordinar", "estado__exact=pendiente", {"estado": Despacho.Estado.PENDIENTE}),
    )
    contadores = []
    for modelo, titulo, filtro, condiciones in pendientes:
        datos = modelos.get(modelo)
        if datos and datos["admin_url"]:
            clase = {"Pedido": Pedido, "Reserva": Reserva, "Visita": Visita, "Despacho": Despacho}[modelo]
            queryset = admin.site.get_model_admin(clase).get_queryset(context.request)
            contadores.append({
                "titulo": titulo, "cantidad": queryset.filter(**condiciones).count(),
                "url": f'{datos["admin_url"]}?{filtro}',
            })
    secciones = (
        ("Ventas y clientes", ("Pedido", "Reserva", "Abono", "Visita", "SolicitudMedida", "Despacho")),
        ("Muebles e inventario", ("Mueble", "Movimiento")),
        ("Taller y fabricación", ("OrdenFabricacion", "Insumo", "MovimientoInsumo")),
    )
    grupos = [
        (titulo, [modelos[nombre] for nombre in nombres if nombre in modelos])
        for titulo, nombres in secciones
    ]
    ubicaciones = [
        (f"{etiqueta} · Consulta de stock" if solo_taller and ubicacion == Ubicacion.LOCAL else etiqueta, [
            {"titulo": titulo, "url": f'{modelos[nombre]["admin_url"]}?stock_en={ubicacion}'}
            for nombre, titulo in (("Mueble", "Ver muebles"), ("Insumo", "Ver insumos"))
            if nombre in modelos and modelos[nombre]["admin_url"]
        ])
        for ubicacion, etiqueta in Ubicacion.choices
    ]
    panel = {"contadores": contadores, "grupos": grupos, "ubicaciones": ubicaciones}
    if modelos.get("Mueble", {}).get("admin_url"):
        muebles = admin.site.get_model_admin(Mueble).get_queryset(context.request)
        totales = muebles.order_by().aggregate(total_taller=Sum("taller", default=0), total_local=Sum("local", default=0))
        panel["inventario"] = {"taller": totales["total_taller"], "local": totales["total_local"]}
        if not solo_taller:
            bajo = []
            for mueble, stock in existencias(muebles.filter(publicado=True)):
                disponible = sum(fila["disponibles"] for fila in stock)
                if disponible <= 1:
                    bajo.append((mueble, disponible))
            panel["stock_bajo"] = bajo[:8]
    if modelos.get("Pedido", {}).get("admin_url"):
        pedidos = admin.site.get_model_admin(Pedido).get_queryset(context.request)
        panel["ventas"] = ventas_periodo(pedidos, 7)
    if modelos.get("Movimiento", {}).get("admin_url"):
        panel["movimientos"] = admin.site.get_model_admin(Movimiento).get_queryset(context.request).select_related("mueble")[:6]
    return panel
