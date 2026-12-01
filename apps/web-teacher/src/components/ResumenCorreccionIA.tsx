/**
 * Resumen de las correcciones asistidas de una entrega.
 *
 * **Este componente MUESTRA. No decide.** No escribe en `calificaciones`, no
 * guarda nada, y el boton "Usar como base" rellena el campo de nota y deja el
 * foco ahi — el docente tiene que apretar Calificar como siempre.
 *
 * Tres cosas que la pantalla hace y que parecen detalles:
 *
 * 1. **Muestra el calculo, no solo el resultado.** El docente tiene que poder
 *    ver de donde sale el numero que va a usar como base.
 * 2. **Si falta una correccion, no promedia.** Nombra los que faltan en vez
 *    de dar un numero que se lee como la nota del TP y no lo es.
 * 3. **El desglose de Active-IA se muestra SOLO, tal cual vino.** Pasarlo a
 *    la rubrica es aparte: "Completar criterios desde Active-IA" (HU-013) y
 *    "Usar como base" delegan en `sugerirPuntajesDesdeCorrecciones`, que solo
 *    llena casilleros vacios con nombre y maximo iguales.
 */
import { HelpButton } from "@platform/ui"
import { AlertTriangle, Calculator } from "lucide-react"
import { useState } from "react"
import type { CasoDePruebaCorreccion, CorreccionIA } from "../lib/api"
import { type EjercicioDelTP, chequearAritmetica, resumirCorrecciones } from "../utils/correccionIA"
import { helpContent } from "../utils/helpContent"

interface Props {
  ejercicios: EjercicioDelTP[]
  correcciones: CorreccionIA[]
  /** Rellena el campo de nota. NO guarda: eso lo hace el form de siempre. */
  onUsarComoBase: (nota10: number) => void
  /**
   * HU-013: completa los puntos por criterio con los ejercicios ya corregidos,
   * aunque falten otros. No toca la nota final ni guarda. Devuelve lo que
   * hizo para mostrarlo. Sin esta prop el boton no aparece (TP sin rubrica).
   */
  onCompletarCriterios?: (() => ResultadoCompletarCriterios) | undefined
}

/** Lo que el componente necesita para el aviso de "Completar criterios". */
export interface ResultadoCompletarCriterios {
  completados: number
  total: number
  /** Casilleros que ya tenian valor y no se tocaron. */
  yaConValor: number
  /** Titulos de los ejercicios con rubrica sin correccion terminada. */
  faltantes: string[]
}

export function ResumenCorreccionIA({
  ejercicios,
  correcciones,
  onUsarComoBase,
  onCompletarCriterios,
}: Props) {
  const r = resumirCorrecciones(ejercicios, correcciones)
  const [resultado, setResultado] = useState<ResultadoCompletarCriterios | null>(null)
  const hayDesglose = correcciones.some(
    (c) => c.estado === "done" && Array.isArray(c.desglose) && c.desglose.length > 0,
  )

  // Decision de producto (Juani, 2026-09-24): la sugerencia se presenta SIEMPRE
  // como "Active-IA", aunque bajo el capo corra el corrector propio. Es branding
  // del producto y revierte el ajuste BUG-11 que la atribuia al motor real.
  const motorLabel = "Active-IA"

  // Sin ninguna correccion terminada no hay nada que resumir, y una card
  // vacia que dice "faltan 4" antes de que el docente pida la primera seria
  // ruido.
  if (r.terminos.length === 0 && !hayDesglose) return null

  return (
    <section
      className="rounded-xl border border-border bg-surface p-4 space-y-3"
      data-testid="resumen-correccion-ia"
    >
      <div className="flex items-center gap-2">
        <Calculator size={14} className="text-muted" aria-hidden="true" />
        <p className="text-xs font-mono uppercase tracking-wider text-muted">
          Sugerencia de {motorLabel}
        </p>
        <span className="ml-auto">
          <HelpButton
            title="La sugerencia de Active-IA"
            content={helpContent.correccionSugerida}
            size="sm"
          />
        </span>
      </div>

      <ul className="space-y-1 text-xs" data-testid="resumen-terminos">
        {r.terminos.map((t) => (
          <li key={t.orden} className="flex items-baseline justify-between gap-3">
            <span className="text-body">{t.titulo}</span>
            <span className="font-mono text-muted">
              {t.nota100}/100 x {(t.pesoNormalizado * 100).toFixed(0)}%
            </span>
          </li>
        ))}
      </ul>

      {r.promedio100 === null ? (
        <div
          className="rounded-lg border border-warning/30 bg-warning-soft p-3 text-xs text-warning"
          data-testid="resumen-sin-promedio"
        >
          No se puede promediar: falta la corrección de <strong>{r.faltantes.join(", ")}</strong>.
          Un promedio sobre los que estan se lee como la nota del TP, y no lo es.
        </div>
      ) : (
        <div className="space-y-2">
          {/* El calculo a la vista, no el resultado pelado. */}
          <p className="font-mono text-xs text-muted" data-testid="resumen-calculo">
            {r.terminos.map((t) => `${t.nota100} x ${t.pesoNormalizado.toFixed(2)}`).join("  +  ")}{" "}
            = <strong className="text-body">{r.promedio100.toFixed(2)}/100</strong>
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-sm text-body">
              Promedio de la IA: <strong data-testid="resumen-propuesta">{r.propuesta10}</strong>
              /10
            </p>
            <button
              type="button"
              onClick={() => r.propuesta10 !== null && onUsarComoBase(r.propuesta10)}
              data-testid="resumen-usar-como-base"
              className="rounded border border-subtle px-3 py-1.5 text-xs text-secondary hover:bg-surface-hover"
            >
              Usar como base
            </button>
            <span className="text-xs text-muted">Rellena el campo. No guarda nada.</span>
          </div>
        </div>
      )}

      {onCompletarCriterios && hayDesglose && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => setResultado(onCompletarCriterios())}
              data-testid="completar-criterios-ia"
              className="rounded border border-subtle px-3 py-1.5 text-xs text-secondary hover:bg-surface-hover"
            >
              Completar criterios desde {motorLabel}
            </button>
            <span className="text-xs text-muted">
              Solo los casilleros vacios. No toca la nota ni guarda nada.
            </span>
          </div>
          {resultado && (
            <p className="text-xs text-body" data-testid="completar-criterios-resultado">
              Se completaron {resultado.completados} de {resultado.total} criterios.
              {resultado.yaConValor > 0 &&
                (resultado.yaConValor === 1
                  ? ` 1 ya tenia valor y no se toco (borralo si queres reemplazarlo con lo de ${motorLabel}).`
                  : ` ${resultado.yaConValor} ya tenian valor y no se tocaron (borralos si queres reemplazarlos con lo de ${motorLabel}).`)}
              {resultado.faltantes.length > 0 &&
                ` Falta la corrección de: ${resultado.faltantes.join(", ")}.`}
            </p>
          )}
        </div>
      )}

      <Desgloses correcciones={correcciones} />

      {/* Los modos de fallo MEDIDOS de este motor. No es un disclaimer
          generico: cada uno tiene un caso control detras. */}
      <details className="text-xs text-muted">
        <summary className="cursor-pointer">Qué hace bien y qué no este motor</summary>
        <ul className="mt-2 list-disc list-inside space-y-1">
          <li>
            <strong>Cuenta presencia, no vinculo.</strong> Le dio 100/100 a una entrega con "3
            categorías OK" y "10 productos OK" donde ningún producto quedaba vinculado a ninguna
            categoría.
          </li>
          <li>
            <strong>Elogia lo hardcodeado.</strong> Puntaje completo a una "búsqueda" que era{" "}
            <code>if puntajes[i] == 990</code>.
          </li>
          <li>
            <strong>Puede recomendar lo que la cátedra prohíbe.</strong> Sugirió try/except en
            Programación 1, donde la consigna lo veda.
          </li>
          <li>
            Gana donde tiene la rúbrica cargada y el humano no la leyó. Pierde donde hay que
            entender si el programa <em>responde la pregunta</em>.
          </li>
          <li>
            <strong>El chequeo de suma no lo cubre todo.</strong> Verifica que los criterios sumen
            el total, y nada más. El 2026-08-17 una rúbrica declaraba una reducción del 30% que el
            motor no aplicó: los criterios sumaban exacto y la nota estaba mal igual.{" "}
            <em>Que el desglose cierre no prueba que la nota sea correcta.</em>
          </li>
        </ul>
      </details>
    </section>
  )
}

/**
 * El desglose de cada correccion, tal como lo devolvio Active-IA.
 *
 * Deliberadamente NO se cruza con la rubrica local. `mapSavedToInputs`
 * empareja criterios por string, y dos criterios que se llaman parecido
 * terminarian con el puntaje cambiado sin que nadie lo note. Lado a lado.
 */
function Desgloses({ correcciones }: { correcciones: CorreccionIA[] }) {
  const conDesglose = correcciones.filter(
    (c) => c.estado === "done" && ((c.desglose && c.desglose.length > 0) || casosDe(c).length > 0),
  )
  if (conDesglose.length === 0) return null

  return (
    <div className="space-y-2" data-testid="resumen-desgloses">
      {conDesglose.map((c) => {
        const chequeo = chequearAritmetica(c.desglose, c.nota_100)
        return (
          <div key={c.id} className="rounded-lg border border-border-soft p-2">
            <p className="mb-1 text-[10px] font-mono uppercase tracking-wider text-muted-soft">
              {/* Sin el id interno de la rubrica ("nativa:<hash>"), HU-022 F31. */}
              Ejercicio {c.orden} · rúbrica del ejercicio
            </p>
            <ul className="space-y-0.5 text-xs">
              {c.desglose.map((criterio, i) => {
                // `sin_ejecucion` lo estampa el backend con los criterios que
                // Active-IA cerro en 0 porque el código no compilaba (§3.2 de
                // su contrato). "No lo hizo" y "no se pudo verificar" son dos
                // cosas distintas, y solo una es culpa del alumno: mostrarlas
                // iguales es el mismo modo de falla que le reportamos al motor.
                const sinVerificar = criterio.sin_ejecucion === true
                // HU-068 (C10): el por que de cada criterio, tal como lo escribio
                // el motor.
                const justificacion =
                  typeof criterio.justificacion === "string" ? criterio.justificacion.trim() : ""
                return (
                  <li
                    key={`${c.id}-${i}`}
                    className="flex flex-wrap items-baseline justify-between gap-x-3"
                  >
                    <span className={sinVerificar ? "text-muted" : "text-body"}>
                      {String(criterio.nombre ?? criterio.criterio ?? `Criterio ${i + 1}`)}
                    </span>
                    {sinVerificar ? (
                      <span
                        className="shrink-0 font-mono text-[10px] uppercase tracking-wider text-warning"
                        title="El código no compilaba, así que ninguna corrida respalda este criterio. El cero no dice que el alumno no lo haya hecho."
                        data-testid={`criterio-sin-verificar-${c.orden}-${i}`}
                      >
                        sin verificar
                      </span>
                    ) : (
                      <span className="font-mono text-muted">
                        {String(criterio.puntaje ?? criterio.puntos ?? criterio.score ?? "—")}
                      </span>
                    )}
                    {justificacion && (
                      <p className="basis-full text-[11px] leading-relaxed text-muted">
                        {justificacion}
                      </p>
                    )}
                  </li>
                )
              })}
            </ul>
            <CasosEjecutados correccion={c} />
            {c.desglose.some((cr) => cr.sin_ejecucion === true) && (
              <p
                className="mt-2 flex items-start gap-1.5 text-xs text-warning"
                data-testid={`resumen-sin-verificar-${c.orden}`}
              >
                <AlertTriangle size={12} className="mt-0.5 shrink-0" aria-hidden="true" />
                <span>
                  Los criterios marcados <strong>no se pudieron verificar</strong> porque el código
                  no compilaba. Su cero no dice que el alumno no lo haya hecho — dice que no habia
                  con que comprobarlo.
                </span>
              </p>
            )}
            {chequeo?.indeterminado && (
              <p
                className="mt-2 flex items-start gap-1.5 text-xs text-warning"
                data-testid={`resumen-indeterminado-${c.orden}`}
              >
                <AlertTriangle size={12} className="mt-0.5 shrink-0" aria-hidden="true" />
                <span>
                  No pude sumar los criterios de este desglose: vino en un formato que no reconozco.{" "}
                  <strong>No es que cierre</strong> — es que no lo pude chequear.
                </span>
              </p>
            )}
            {chequeo?.difiere && (
              <p
                className="mt-2 flex items-start gap-1.5 text-xs text-warning"
                data-testid={`resumen-no-cierra-${c.orden}`}
              >
                <AlertTriangle size={12} className="mt-0.5 shrink-0" aria-hidden="true" />
                <span>
                  Los criterios suman{" "}
                  <strong>
                    {chequeo.sumaMax !== null ? `${chequeo.suma}/${chequeo.sumaMax}` : chequeo.suma}
                  </strong>{" "}
                  pero la nota dice <strong>{chequeo.total}</strong>. Ya pasó: una rúbrica declaraba
                  una reduccion del 30% y el motor devolvio la suma limpia. Revisa el desglose antes
                  de usar este numero.
                </span>
              </p>
            )}
          </div>
        )
      })}
    </div>
  )
}

function casosDe(c: CorreccionIA): CasoDePruebaCorreccion[] {
  const casos = c.tests_snapshot?.casos
  return Array.isArray(casos) ? casos : []
}

/**
 * HU-068 (C10): los casos de prueba que corrieron antes de pedir la
 * correccion, con su resultado. Los ocultos se rotulan como ocultos (no traen
 * la salida esperada). Sin casos (correcciones viejas, lenguaje no ejecutado)
 * no se muestra nada: el aviso de "pruebas no ejecutadas" es de HU-015.
 */
function CasosEjecutados({ correccion }: { correccion: CorreccionIA }) {
  const casos = casosDe(correccion)
  if (casos.length === 0) return null
  return (
    <div
      className="mt-2 border-t border-border-soft pt-2"
      data-testid={`resumen-casos-${correccion.orden}`}
    >
      <p className="mb-1 text-[10px] font-mono uppercase tracking-wider text-muted-soft">
        Casos de prueba ejecutados
      </p>
      <ul className="space-y-0.5 text-xs">
        {casos.map((caso, i) => {
          const oculto = caso.es_publico === false
          return (
            <li
              key={`${correccion.id}-caso-${caso.id ?? i}`}
              className="flex items-baseline justify-between gap-3"
            >
              <span className="text-body">
                {caso.nombre || `Caso ${i + 1}`}
                {oculto && <span className="ml-1 text-muted">(oculto)</span>}
              </span>
              <span
                className={`shrink-0 font-mono ${caso.paso === true ? "text-success" : "text-danger"}`}
              >
                {caso.paso === true ? "pasó" : "no pasó"}
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
