// Nombre visible del producto en los mockups HTML. Cambiarlo acá lo cambia en
// todos los previews que tengan [data-brand-name]. (TBD: ver brand.md)
const BRAND_NAME = "Plataforma AI-Native N4"

document.addEventListener("DOMContentLoaded", () => {
  for (const el of document.querySelectorAll("[data-brand-name]")) {
    el.textContent = BRAND_NAME
  }
})
