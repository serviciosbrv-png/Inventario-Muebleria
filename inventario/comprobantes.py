from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from .ajustes_venta import lineas_ajustables
from .models import Abono, Pedido
from .operacion import consulta


@require_safe
def comprobante_venta(request, pk):
    pedido = get_object_or_404(
        consulta(request, Pedido).select_related("movimiento", "mueble"),
        pk=pk, movimiento__isnull=False,
    )
    filas = [
        {
            "mueble": linea.salida.mueble,
            "cantidad": linea.salida.cantidad,
            "devueltas": linea.salida.cantidad - linea.pendiente,
            "precio_unitario": linea.precio_unitario,
            "subtotal": linea.salida.cantidad * linea.precio_unitario,
        }
        for linea in lineas_ajustables(pedido)
    ]
    deuda = pedido.importe_vigente - pedido.pagado + pedido.total_reembolsado
    return render(request, "inventario/comprobantes/venta.html", {
        "pedido": pedido, "filas": filas, "saldo": max(0, deuda), "saldo_favor": max(0, -deuda),
        "pagado_neto": pedido.pagado - pedido.total_reembolsado,
    })


@require_safe
def comprobante_abono(request, pk):
    abono = get_object_or_404(consulta(request, Abono).select_related("pedido"), pk=pk)
    pedido = get_object_or_404(consulta(request, Pedido), pk=abono.pedido_id)
    if not pedido.movimiento_id:
        raise Http404
    return render(request, "inventario/comprobantes/abono.html", {"pedido": pedido, "abono": abono})
