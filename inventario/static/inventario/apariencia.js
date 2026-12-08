(() => {
    const raiz = document.documentElement;
    const preferenciaOscura = window.matchMedia("(prefers-color-scheme: dark)");
    const aplicar = (modo) => { raiz.dataset.theme = modo; };
    aplicar(localStorage.getItem("theme") || "auto");

    document.addEventListener("DOMContentLoaded", () => {
        const selector = document.querySelector("#apariencia");
        if (!selector) return;
        selector.value = raiz.dataset.theme;
        selector.addEventListener("change", () => {
            const modo = selector.value;
            aplicar(modo);
            localStorage.setItem("theme", modo);
        });
        preferenciaOscura.addEventListener("change", () => {
            if (selector.value === "auto") aplicar("auto");
        });
    });
})();
