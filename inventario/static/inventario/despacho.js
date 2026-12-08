document.addEventListener("DOMContentLoaded", () => {
    const modalidad = document.querySelector("#id_modalidad");
    if (!modalidad) return;

    const direccion = ["id_comuna", "id_direccion"]
        .map(id => document.getElementById(id)).filter(Boolean);
    const actualizar = () => {
        const envio = ["envio", "instalar"].includes(modalidad.value);
        for (const campo of direccion) {
            campo.closest(".form-row").hidden = !envio;
            campo.disabled = !envio;
            campo.required = envio;
        }
    };
    modalidad.addEventListener("change", actualizar);
    actualizar();
});
