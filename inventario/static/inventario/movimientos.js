document.addEventListener("DOMContentLoaded", () => {
    const operacion = document.getElementById("id_operacion");
    const origen = document.getElementById("id_origen");
    const destino = document.getElementById("id_destino");

    if (!operacion || !origen || !destino) return;

    function mostrar(campo, visible) {
        const fila = campo.closest(".form-row");
        if (fila) fila.style.display = visible ? "" : "none";
        campo.disabled = !visible;
        campo.required = visible;
        if (!visible) campo.value = "";
    }

    function actualizarFormulario() {
        mostrar(origen, operacion.value !== "entrada");
        mostrar(destino, operacion.value !== "salida");
    }

    operacion.addEventListener("change", actualizarFormulario);
    actualizarFormulario();
});
