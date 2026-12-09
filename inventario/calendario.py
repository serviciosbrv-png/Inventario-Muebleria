from calendar import Calendar
from datetime import date, timedelta

from django.urls import reverse
from django.utils import timezone


def agenda_mensual(mes, visitas, entregas):
    hoy = timezone.localdate()
    try:
        inicio = date.fromisoformat(f"{mes}-01")
        if not 2 <= inicio.year <= 9998:
            raise ValueError
    except (TypeError, ValueError):
        inicio = hoy.replace(day=1)

    siguiente = (inicio.replace(day=28) + timedelta(days=4)).replace(day=1)
    anterior = (inicio - timedelta(days=1)).replace(day=1)
    por_dia = {}
    for consulta, campo, ruta in (
        (visitas, "agendada_para", "admin:inventario_visita_change"),
        (entregas, "programado_para", "admin:inventario_despacho_change"),
    ):
        if consulta is None:
            continue
        registros = consulta.filter(**{f"{campo}__date__gte": inicio, f"{campo}__date__lt": siguiente})
        for registro in registros:
            fecha = timezone.localtime(getattr(registro, campo))
            es_visita = campo == "agendada_para"
            por_dia.setdefault(fecha.date(), []).append({
                "hora": fecha, "url": reverse(ruta, args=[registro.pk]),
                "tipo": "Visita" if es_visita else registro.get_modalidad_display(),
                "detalle": registro.nombre if es_visita else f"Pedido {registro.pedido_id}",
                "estado": registro.get_estado_display(),
            })

    semanas = [
        [{
            "fecha": dia, "del_mes": dia.month == inicio.month, "hoy": dia == hoy,
            "eventos": sorted(por_dia.get(dia, ()), key=lambda evento: evento["hora"]),
        } for dia in semana]
        for semana in Calendar().monthdatescalendar(inicio.year, inicio.month)
    ]
    return {
        "inicio": inicio, "anterior": anterior.strftime("%Y-%m"), "siguiente": siguiente.strftime("%Y-%m"),
        "semanas": semanas, "hay_eventos": bool(por_dia),
    }
