/**
 * Señales de «Mi progreso» en palabras del alumno.
 *
 * `/student/me/alerts` devuelve las alertas de ADR-022 con el texto del panel
 * docente. Este módulo decide qué ve el alumno de cada una.
 */

type Severidad = "low" | "medium" | "high"

export interface AlertaBackend {
  code: string
  severity: Severidad
}

/** Lo que el alumno lee de una señal: nunca el texto del backend. */
export interface SeñalAlumno {
  key: string
  severity: Severidad
  title: string
  detail: string
}

// El backend (platform_ops/cii_alerts.py) escribe `title`/`detail` para el
// DOCENTE («vale la pena conversar con el estudiante», «está entre el 25% de la
// comisión que avanza más despacio»). Mostrado tal cual, el alumno leía un
// ranking en una página que promete que no lo es (revisión del Pre, 07/12/2026).
// Acá cada código tiene su versión en segunda persona y sin comparar con nadie.
// Las dos alertas de cohorte dicen lo mismo al alumno, así que van al mismo
// texto y se muestran una sola vez. Un código desconocido NO se muestra: es
// preferible no avisar a filtrarle al alumno un texto pensado para el docente.
const SEÑAL_ALUMNO: Record<string, { key: string; title: string; detail: string }> = {
  regresion_vs_cohorte: {
    key: "ritmo",
    title: "Tomate tu tiempo, y pedí ayuda si la necesitás",
    detail:
      "Tu forma de trabajar con el tutor viene cambiando despacio. No es una nota: cada uno tiene su ritmo. Si algo te traba, contale al tutor cómo lo estás pensando o escribile a tu docente.",
  },
  bottom_quartile: {
    key: "ritmo",
    title: "Tomate tu tiempo, y pedí ayuda si la necesitás",
    detail:
      "Tu forma de trabajar con el tutor viene cambiando despacio. No es una nota: cada uno tiene su ritmo. Si algo te traba, contale al tutor cómo lo estás pensando o escribile a tu docente.",
  },
  slope_negativo_significativo: {
    key: "reflexion",
    title: "En tus últimos ejercicios pensaste menos con el tutor",
    detail:
      "Al principio razonabas más junto al tutor. Antes de pedirle algo, probá contarle qué pensaste y dónde te trabaste: así te ayuda mejor.",
  },
}

const SEVERIDAD_ORDEN: Record<Severidad, number> = { low: 0, medium: 1, high: 2 }

export function señalesParaAlumno(alerts: AlertaBackend[]): SeñalAlumno[] {
  const porKey = new Map<string, SeñalAlumno>()
  for (const a of alerts) {
    const texto = SEÑAL_ALUMNO[a.code]
    if (!texto) continue
    const previa = porKey.get(texto.key)
    if (!previa || SEVERIDAD_ORDEN[a.severity] > SEVERIDAD_ORDEN[previa.severity]) {
      porKey.set(texto.key, { ...texto, severity: a.severity })
    }
  }
  return [...porKey.values()]
}
