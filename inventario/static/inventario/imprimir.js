document.addEventListener("DOMContentLoaded", () => {
    const boton = document.querySelector("#imprimir-comprobante");
    if (!boton) return;
    boton.hidden = false;
    boton.addEventListener("click", () => window.print());
});
