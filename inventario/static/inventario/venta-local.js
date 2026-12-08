document.addEventListener("DOMContentLoaded", () => {
    const selector = document.querySelector("#id_mueble");
    const resumen = document.querySelector("#resumen-venta-local");
    if (!selector || !resumen) return;

    const pesos = new Intl.NumberFormat("es-CL", {
        style: "currency", currency: "CLP", maximumFractionDigits: 0,
    });
    const actualizar = () => {
        const opcion = selector.selectedOptions[0];
        if (!opcion || !opcion.value) {
            resumen.textContent = "Selecciona un mueble para consultar su precio y stock disponible en el local.";
            return;
        }
        const precio = opcion.dataset.precio
            ? pesos.format(Number(opcion.dataset.precio))
            : "Precio pendiente";
        const disponibles = Number(opcion.dataset.disponible);
        const cantidad = disponibles === 1 ? "1 unidad disponible" : `${disponibles} unidades disponibles`;
        resumen.textContent = `${precio} · ${cantidad} en el local`;
    };
    selector.addEventListener("change", actualizar);
    actualizar();
});
