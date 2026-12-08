document.addEventListener("DOMContentLoaded", () => {
    const lista = document.querySelector("#lineas-venta");
    const modelo = document.querySelector("#modelo-linea");
    const total = document.querySelector("#id_lineas-TOTAL_FORMS");
    const limite = document.querySelector("#id_lineas-MAX_NUM_FORMS");
    const boton = document.querySelector("#anadir-linea");
    const resumen = document.querySelector("#total-venta");
    if (!lista || !modelo || !total || !limite || !boton || !resumen) return;

    const pesos = new Intl.NumberFormat("es-CL", { style: "currency", currency: "CLP" });
    function actualizarTotal() {
        let importe = 0;
        for (const linea of lista.children) {
            const datos = linea.querySelector(".datos-linea");
            const opcion = linea.querySelector("select").selectedOptions[0];
            const cantidad = linea.querySelector("input[type=number]").valueAsNumber;
            const quitada = linea.querySelector("input[type=checkbox]").checked;
            if (quitada || !opcion?.value) {
                datos.textContent = "";
                continue;
            }
            const precio = Number(opcion.dataset.precio);
            datos.textContent = `${pesos.format(precio)} por unidad · ${opcion.dataset.disponible} disponibles en el local`;
            if (Number.isInteger(cantidad) && cantidad > 0) importe += precio * cantidad;
        }
        resumen.hidden = false;
        resumen.textContent = `Total de la venta: ${pesos.format(importe)} CLP`;
    }
    lista.addEventListener("input", actualizarTotal);
    lista.addEventListener("change", actualizarTotal);
    actualizarTotal();

    const verificarLimite = () => { boton.disabled = Number(total.value) >= Number(limite.value); };
    boton.hidden = false;
    verificarLimite();
    boton.addEventListener("click", () => {
        if (boton.disabled) return;
        const indice = Number(total.value);
        const linea = modelo.content.cloneNode(true);
        for (const campo of linea.querySelectorAll("[id], [name], [for]")) {
            for (const atributo of ["id", "name", "for"]) {
                if (campo.hasAttribute(atributo)) {
                    campo.setAttribute(atributo, campo.getAttribute(atributo).replaceAll("__prefix__", indice));
                }
            }
        }
        const mueble = linea.querySelector("select");
        lista.append(linea);
        total.value = indice + 1;
        verificarLimite();
        mueble.focus();
    });
});
