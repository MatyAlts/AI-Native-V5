/**
 * Marco de los recuadros aislados (`HtmlAislado` e `interpreteAislado`).
 *
 * Un `srcdoc` hereda la politica de contenido de la pagina, que no admite
 * scripts inline: con la politica en modo bloqueo no corre nada adentro. En la
 * app construida el recuadro carga `/aislado/marco.html` (nginx le da su propia
 * politica) y recibe el documento por mensaje. El dev server de Vite no manda
 * politica ni sirve esa ruta: ahi sigue el `srcdoc`.
 */
export const RUTA_MARCO = "/aislado/marco.html"

export function usaMarco(): boolean {
  return (import.meta as unknown as { env: { PROD: boolean } }).env.PROD
}

/** Se llama en el PRIMER `load`: escribir el documento dispara otro. */
export function mandarAlMarco(marco: HTMLIFrameElement, documento: string): void {
  // El origen del marco es opaco: no hay un destino mas preciso que "*".
  marco.contentWindow?.postMessage({ html: documento }, "*")
}
