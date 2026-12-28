import type { EjercicioEstado } from "../lib/api"

/**
 * Etiqueta del estado de un ejercicio en la corrección (HU-063 C05).
 *
 * Cerrar con pruebas en rojo completa el ejercicio (decisión C de Juani,
 * 30/11/2026), así que «completado» ya no quiere decir «resuelto». El conteo
 * del último Probar es lo que los distingue: «Completado · 1/3 pruebas». Con
 * todas en verde, o sin conteo (entregas viejas, cierre sin haber probado),
 * dice «Completado» a secas.
 */
export function etiquetaEstadoEjercicio(estado: EjercicioEstado): string {
  if (!estado.completado) return "Pendiente"
  const pasadas = estado.pruebas_pasadas
  const total = estado.pruebas_total
  if (pasadas != null && total != null && pasadas < total) {
    return `Completado · ${pasadas}/${total} pruebas`
  }
  return "Completado"
}

/** Pastilla de pruebas de un ejercicio en la corrección (ADR-066). */
export interface PastillaPruebas {
  /** `verificado`: lo corrió el servidor. `declarado`: lo informó el navegador. */
  origen: "verificado" | "declarado"
  /** Solo con `verificado`: verde o rojo. El declarado no afirma ninguno. */
  tono: "ok" | "mal" | "neutro"
  texto: string
  title: string
}

export interface DetallePruebas {
  servidor: { texto: string; tono: "ok" | "mal" | "neutro" }
  /** Último «Probar» del alumno; `null` si no declaró nada. */
  alumno: string | null
  /** Por qué no hay verificación, en lenguaje llano. `null` si la hay. */
  nota: string | null
}

const NOTA_SIN_PRUEBAS = "El servidor no tiene pruebas que pueda correr para este ejercicio."
const NOTA_NO_PUDO =
  "El servidor no pudo correr las pruebas de este ejercicio. No dice nada sobre el código del alumno."

const NOTA_POR_MOTIVO: Record<string, string> = {
  pendiente:
    "El servidor está corriendo las pruebas. Mientras tanto, el número es el que vio el alumno.",
  casos_no_ejecutados: NOTA_SIN_PRUEBAS,
  sin_casos: NOTA_SIN_PRUEBAS,
  sin_ejercicio: NOTA_SIN_PRUEBAS,
  cupo_agotado: NOTA_NO_PUDO,
  ejecucion_no_disponible: NOTA_NO_PUDO,
  falla_de_infraestructura: NOTA_NO_PUDO,
  codigo_no_entregado:
    "El ejercicio se cerró, pero el trabajo todavía no se entregó. Las pruebas se verifican al entregar.",
}

const NOTA_SIN_DATO = "El servidor no corrió las pruebas de este ejercicio."

/**
 * Qué muestra la corrección sobre las pruebas de un ejercicio.
 *
 * El conteo que vale lo decide la API (`pruebas_vigentes`); acá solo se elige
 * cómo se dibuja. Con verificación del servidor, verde o rojo con tilde. Sin
 * ella, el número declarado queda neutro y dice «sin verificar»: ningún motivo
 * de falta de verificación se muestra como pruebas falladas. Sin ningún
 * conteo, `null` (no hay pastilla ni recuadro).
 */
export function pruebasDeEjercicio(
  estado: EjercicioEstado,
): { pastilla: PastillaPruebas; detalle: DetallePruebas } | null {
  const ver = estado.verificacion_servidor ?? null
  const dPas = estado.pruebas_pasadas
  const dTot = estado.pruebas_total
  const declarado = dPas != null && dTot != null && dTot > 0
  const alumno = declarado ? `${dPas} de ${dTot}` : null

  if (ver?.estado === "ok") {
    if (ver.compila === false) {
      const title = "El servidor no pudo compilar el código entregado."
      return {
        pastilla: { origen: "verificado", tono: "mal", texto: "No compila", title },
        detalle: { servidor: { texto: "No compila", tono: "mal" }, alumno, nota: null },
      }
    }
    const vig = estado.pruebas_vigentes
    const deServidor = vig?.origen === "verificado_por_servidor"
    const pas = deServidor ? vig?.pasadas : ver.pasadas
    const tot = deServidor ? vig?.total : ver.total
    if (pas != null && tot != null && tot > 0) {
      const tono = pas >= tot ? "ok" : "mal"
      return {
        pastilla: {
          origen: "verificado",
          tono,
          texto: `${pas} de ${tot} pruebas`,
          title: "Corrido en el servidor con el código entregado, contra todos los casos.",
        },
        detalle: { servidor: { texto: `${pas} de ${tot}`, tono }, alumno, nota: null },
      }
    }
  }

  if (!declarado) return null
  const pendiente = ver?.estado === "sin_verificar" && ver.motivo === "pendiente"
  const nota = (ver?.motivo && NOTA_POR_MOTIVO[ver.motivo]) || NOTA_SIN_DATO
  return {
    pastilla: {
      origen: "declarado",
      tono: "neutro",
      texto: `${dPas} de ${dTot} pruebas · ${pendiente ? "verificando" : "sin verificar"}`,
      title: nota,
    },
    detalle: {
      servidor: { texto: pendiente ? "Verificando" : "Sin verificar", tono: "neutro" },
      alumno,
      nota,
    },
  }
}
