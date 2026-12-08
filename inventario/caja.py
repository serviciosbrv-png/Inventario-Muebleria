from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, F, Sum

from .ajustes_venta import con_saldos
from .models import Abono, AjusteVenta, MedioPago, Pedido


def cierre_diario(fecha):
    zona = ZoneInfo(settings.TIME_ZONE)
    inicio = datetime.combine(fecha, time.min, tzinfo=zona)
    fin = datetime.combine(fecha + timedelta(days=1), time.min, tzinfo=zona)
    cobros = {
        fila["medio_pago"]: fila
        for fila in Abono.objects.filter(registrado__gte=inicio, registrado__lt=fin)
        .order_by().values("medio_pago").annotate(total=Sum("monto"), cantidad=Count("pk"))
    }
    reembolsos = {
        fila["medio_reembolso"]: fila
        for fila in AjusteVenta.objects.filter(fecha__gte=inicio, fecha__lt=fin, reembolso__gt=0)
        .order_by().values("medio_reembolso").annotate(total=Sum("reembolso"), cantidad=Count("pk"))
    }
    filas = []
    for medio, etiqueta in MedioPago.choices:
        cobro = cobros.get(medio, {"total": 0, "cantidad": 0})
        devolucion = reembolsos.get(medio, {"total": 0, "cantidad": 0})
        filas.append({
            "medio": etiqueta, "cobrado": cobro["total"], "cobros": cobro["cantidad"],
            "reembolsado": devolucion["total"], "reembolsos": devolucion["cantidad"],
            "neto": cobro["total"] - devolucion["total"],
        })

    ventas = con_saldos(
        Pedido.objects.filter(movimiento__fecha__lt=fin), hasta=fin,
    ).annotate(saldo=F("precio") - F("descontado") - F("pagado") + F("reembolsado"))
    por_cobrar = ventas.filter(saldo__gt=0).aggregate(total=Sum("saldo", default=0))["total"]
    a_favor = -ventas.filter(saldo__lt=0).aggregate(total=Sum("saldo", default=0))["total"]

    return {
        "filas": filas, "cobrado": sum(fila["cobrado"] for fila in filas),
        "reembolsado": sum(fila["reembolsado"] for fila in filas),
        "neto": sum(fila["neto"] for fila in filas), "por_cobrar": por_cobrar, "a_favor": a_favor,
    }
