/**
 * Los cuestionarios de investigacion (ADR-053) estan en DRAFT v0.1.0 hasta que
 * el comite de etica UTN apruebe el protocolo. Mientras tanto no se muestran al
 * alumno: ni el boton del TP ni la ruta /instrumentos (revision de la comision
 * Test del Pre, 07/12/2026, P8).
 *
 * Se habilitan en el build con `VITE_INSTRUMENTOS_HABILITADOS=true`. Cualquier
 * otro valor, o la variable ausente, los deja ocultos.
 */
export function instrumentosHabilitados(
  valor: string | undefined = import.meta.env.VITE_INSTRUMENTOS_HABILITADOS,
): boolean {
  return valor === "true"
}
