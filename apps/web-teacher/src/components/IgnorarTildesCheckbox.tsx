/**
 * ignorar-tildes-en-tests · casilla "Ignorar tildes en la salida" del ejercicio.
 * Mockup aprobado el 09/12/2026 (`openspec/changes/ignorar-tildes-en-tests/mockups/`).
 */
import { useEffect, useId, useRef } from "react"
import type { TestCaseEjercicio } from "../lib/api"
import {
  aplicarIgnorarTildes,
  conteoIgnorarTildes,
  estadoIgnorarTildes,
} from "../utils/ignorarTildes"

export function IgnorarTildesCheckbox({
  testCases,
  onChange,
}: {
  testCases: TestCaseEjercicio[]
  onChange: (next: TestCaseEjercicio[]) => void
}) {
  const id = useId()
  const ref = useRef<HTMLInputElement>(null)
  const estado = estadoIgnorarTildes(testCases)
  const { prendidos, total } = conteoIgnorarTildes(testCases)

  // `indeterminate` no es un atributo de HTML: solo se puede poner por JS.
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = estado === "mezcla"
  }, [estado])

  const prendida = estado === "prendida"
  return (
    <div
      data-testid="ignorar-tildes"
      data-estado={estado}
      className={`flex items-start gap-2.5 rounded-md border p-3 ${
        prendida ? "border-accent-brand bg-accent-brand-soft" : "border-border bg-surface"
      }`}
    >
      <input
        ref={ref}
        id={id}
        type="checkbox"
        checked={prendida}
        disabled={estado === "sin_casos"}
        // Desde la mezcla, un clic prende la opcion en todos: es lo que dice el aviso.
        onChange={() => onChange(aplicarIgnorarTildes(testCases, !prendida))}
        className="mt-0.5 h-4 w-4 accent-[var(--color-accent-brand)]"
      />
      <div className="min-w-0">
        <label htmlFor={id} className="text-sm font-medium text-ink">
          Ignorar tildes en la salida
        </label>
        <p className="mt-0.5 text-xs leading-relaxed text-muted">
          Las pruebas aceptan <code>numero</code> por <code>número</code> y <code>ano</code> por{" "}
          <code>año</code>. Las mayúsculas y los espacios siguen contando.
        </p>
        {estado === "mezcla" && (
          <p className="mt-1.5 text-xs text-warning" data-testid="ignorar-tildes-mezcla">
            Prendida en {prendidos} de {total} casos. Marcala para aplicarla a todos.
          </p>
        )}
        {estado === "sin_casos" && (
          <p className="mt-1.5 text-xs text-muted">
            Se aplica a los casos de entrada y salida; este ejercicio todavía no tiene.
          </p>
        )}
      </div>
    </div>
  )
}
