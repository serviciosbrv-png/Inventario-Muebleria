# Operación y puesta en marcha

## Accesos

En el equipo donde se ejecuta el sistema, abre [principal en 8000](http://127.0.0.1:8000/) o [piloto en 8001](http://127.0.0.1:8001/). El inicio de sesión lleva al panel del perfil correspondiente. Cada puerto usa su propia base y el cierre de sesión vuelve al formulario del mismo puerto.

| Perfil | Tareas |
|---|---|
| Administración | Gestionar usuarios, inventario, traslados, asignación de reservas, abonos, devoluciones, caja y auditoría. |
| Ventas | Consultar existencias de ambas ubicaciones, registrar entradas y ventas en el local, recibir solicitudes y agendar entregas. |
| Taller | Gestionar muebles e insumos del taller y órdenes de fabricación. Consultar stock del local. |

## Trabajo habitual

1. **Inventario.** Registra entradas y salidas en la ubicación correspondiente. Usa traslados para mover unidades entre taller y local. Si un conteo físico difiere, registra el conteo y aplica su ajuste. Un movimiento posterior al conteo requiere una nueva verificación.
2. **Ventas, reservas y entregas.** Confirma el pedido desde el punto de venta o desde su ficha. El stock se descuenta al confirmar. Consulta las visitas, despachos, retiros e instalaciones con fecha en la **Agenda**. Usa **Entregas y cobros** para los pendientes y las entregas por reprogramar.
3. **Pagos y cierre.** Al registrar un abono o un reembolso, selecciona el medio de pago. Abre el comprobante desde el pedido y usa la función de impresión del navegador. El **Cierre diario** muestra cobros, reembolsos y saldos al final de la fecha consultada.
4. **Anulaciones y devoluciones.** Administración abre el pedido y selecciona **Registrar ajuste**. Revisa si la entrega ya salió y registra las unidades que efectivamente regresaron. Anota un reembolso cuando se haya entregado el dinero.

## Respaldo y recuperación

Desde la carpeta del proyecto en PowerShell:

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python manage.py respaldar
& $python manage.py respaldar --settings=config.piloto
```

Las copias se guardan en `respaldos/`. Conserva cada ZIP con su nombre para identificar a qué base corresponde. Para recuperar el último respaldo principal en una carpeta nueva y ensayarlo en modo de solo lectura:

```powershell
$ultimo = Get-ChildItem .\respaldos\db-*.zip | Sort-Object LastWriteTime -Descending | Select-Object -First 1
& $python manage.py recuperar_respaldo $ultimo.FullName --destino .\respaldos\ensayo
$env:MUEBLERIA_COPIA_RECUPERADA = (Resolve-Path .\respaldos\ensayo).Path
& $python manage.py ensayar_recuperacion --settings=config.recuperacion
```

El ensayo abre el catálogo, las fotos y el listado de pedidos. Si la copia contiene pedidos, también abre una ficha. Registra la fecha del respaldo y el resultado antes de considerar una sustitución de la base en uso.

## Puesta en marcha

- Completa la planilla de los cinco muebles desde **Inventario → Cargar planilla de inventario**. Confirma precios y cantidades en ambas ubicaciones antes de importar.
- Crea las cuentas personales de ventas y taller, y verifica que cada una entre a su panel. Una vez comprobada la cuenta personal de administración, revisa qué cuentas temporales corresponde desactivar en el entorno principal.
- Usa `manage.py verificar_operacion` para revisar el estado de las fichas y cuentas. Durante la jornada de prueba, registra una entrada, un traslado, una venta, un abono y una entrega. Compara las cantidades con el conteo físico y revisa el cierre de caja. Guarda un respaldo verificado después de la jornada.

La oficina dentro del taller y la casa del dueño se consideran puntos de acceso. El inventario mantiene sus dos ubicaciones físicas. La conexión de los cuatro puntos de trabajo requiere la aprobación y planificación del despliegue futuro.
