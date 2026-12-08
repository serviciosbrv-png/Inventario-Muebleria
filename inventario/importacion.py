import csv
from io import StringIO

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Mueble, Movimiento, Ubicacion


COLUMNAS = ("sku", "nombre", "precio", "stock_taller", "stock_local")
MAX_FILAS = 300
MAX_BYTES = 256 * 1024
MAX_ENTERO = 2_147_483_647


def leer_planilla(archivo):
    if archivo.size > MAX_BYTES:
        raise ValidationError("La planilla supera 256 KB.")
    try:
        texto = archivo.read().decode("utf-8-sig")
        try:
            formato = csv.Sniffer().sniff(texto[:4096], delimiters=",;")
        except csv.Error:
            formato = csv.excel
        lector = csv.DictReader(StringIO(texto, newline=""), dialect=formato, strict=True)
        if not lector.fieldnames or len(lector.fieldnames) != len(COLUMNAS) or set(lector.fieldnames) != set(COLUMNAS):
            raise ValidationError("Usa los encabezados de la plantilla CSV.")
        filas = []
        errores = []
        codigos = set()
        for fila in lector:
            numero = lector.line_num
            if len(filas) + len(errores) >= MAX_FILAS:
                raise ValidationError(f"La planilla admite hasta {MAX_FILAS} muebles.")
            try:
                if any(valor is None for valor in fila.values()) or None in fila:
                    raise ValueError("la cantidad de columnas es incorrecta")
                datos = {campo: valor.strip() for campo, valor in fila.items()}
                sku, nombre = datos["sku"], datos["nombre"]
                if not sku or len(sku) > 40 or not nombre or len(nombre) > 160:
                    raise ValueError("ingresa un código y un nombre válidos")
                if sku.casefold() in codigos:
                    raise ValueError("el código está repetido en la planilla")
                for campo in COLUMNAS[2:]:
                    valor = datos[campo]
                    if campo == "precio" and not valor:
                        datos[campo] = None
                        continue
                    if not valor.isascii() or not valor.isdecimal() or len(valor) > 10:
                        raise ValueError(f"{campo} debe ser un número entero sin separadores")
                    numero_campo = int(valor)
                    minimo = 1 if campo == "precio" else 0
                    if not minimo <= numero_campo <= MAX_ENTERO:
                        raise ValueError(f"{campo} está fuera del rango permitido")
                    datos[campo] = numero_campo
                codigos.add(sku.casefold())
                filas.append(datos)
            except ValueError as error:
                errores.append(f"Fila {numero}: {error}.")
        if errores:
            raise ValidationError(errores)
        if not filas:
            raise ValidationError("Agrega al menos un mueble a la planilla.")
        return filas
    except (UnicodeDecodeError, csv.Error) as error:
        raise ValidationError("Guarda la planilla como CSV en UTF-8 y vuelve a cargarla.") from error


def preparar_importacion(filas):
    lote = []
    for fila in filas:
        sku = fila["sku"]
        try:
            mueble = Mueble.objects.get(sku__iexact=sku)
        except Mueble.DoesNotExist:
            mueble = None
        except Mueble.MultipleObjectsReturned as error:
            raise ValidationError(f"{sku}: hay varios registros con ese código. Revisa el inventario.") from error
        referencia = None
        if mueble:
            taller = mueble.stock_en(Ubicacion.TALLER)
            local = mueble.stock_en(Ubicacion.LOCAL)
            con_historial = mueble.movimientos.exists()
            if con_historial and (taller, local) != (fila["stock_taller"], fila["stock_local"]):
                raise ValidationError(f"{sku}: ya tiene movimientos. Para cambiar sus cantidades, registra un conteo o movimiento.")
            referencia = [mueble.pk, mueble.nombre, mueble.precio, taller, local, con_historial]
        lote.append({
            **fila, "referencia": referencia,
            "accion": "Actualizar ficha" if mueble else "Crear ficha",
        })
    return lote


@transaction.atomic
def aplicar_importacion(filas, revision):
    lote = preparar_importacion(filas)
    if lote != revision:
        raise ValidationError("Los registros cambiaron desde la revisión. Vuelve a cargar la planilla.")
    for fila in lote:
        referencia = fila["referencia"]
        if referencia:
            mueble = Mueble.objects.get(pk=referencia[0])
        else:
            mueble = Mueble(sku=fila["sku"], publicado=False)
        mueble.nombre = fila["nombre"]
        if fila["precio"] is not None:
            mueble.precio = fila["precio"]
        mueble.full_clean()
        mueble.save()
        if not referencia or not referencia[-1]:
            for ubicacion, columna in ((Ubicacion.TALLER, "stock_taller"), (Ubicacion.LOCAL, "stock_local")):
                if fila[columna]:
                    Movimiento.objects.create(
                        mueble=mueble, destino=ubicacion, cantidad=fila[columna], motivo="Carga inicial de planilla",
                    )
    return lote
