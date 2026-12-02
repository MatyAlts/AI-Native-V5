/**
 * Ventana «Importar ejercicio desde JSON» del banco de ejercicios (HU-082).
 *
 * El docente genera el ejercicio con SU PROPIA IA (ChatGPT, Claude, etc.)
 * usando uno de los prompts de `utils/promptsEjercicios.ts` y pega el JSON
 * resultante. Se crea con el endpoint de create existente (uno por ejercicio).
 *
 * Si algún ejercicio del JSON no trae `language`, no se importa nada hasta que
 * el docente elija el lenguaje: antes se importaba como Python sin avisar, y un
 * ejercicio de PSeInt quedaba con pruebas que no corren (corrida 07).
 */
import { Modal } from "@platform/ui"
import { Upload } from "lucide-react"
import { useState } from "react"
import { type EjercicioCreate, type Language, createEjercicio } from "../lib/api"
import { PROMPT_EJERCICIO_PSEINT, PROMPT_EJERCICIO_PYTHON } from "../utils/promptsEjercicios"

interface Props {
  materiaId: string | null
  getToken: () => Promise<string | null>
  onClose: () => void
  onImported: () => void
}

type LenguajeElegible = Extract<Language, "python" | "pseint">

const PROMPTS: Record<LenguajeElegible, { etiqueta: string; texto: string }> = {
  python: { etiqueta: "Python", texto: PROMPT_EJERCICIO_PYTHON },
  pseint: { etiqueta: "PSeInt", texto: PROMPT_EJERCICIO_PSEINT },
}

export function ImportarEjerciciosJson({ materiaId, getToken, onClose, onImported }: Props) {
  const [jsonText, setJsonText] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<string | null>(null)
  const [importing, setImporting] = useState(false)
  const [copied, setCopied] = useState<LenguajeElegible | null>(null)
  const [faltaLenguaje, setFaltaLenguaje] = useState(false)
  const [lenguaje, setLenguaje] = useState<LenguajeElegible | "">("")

  function cambiarJson(texto: string) {
    setJsonText(texto)
    setError(null)
    setFaltaLenguaje(false)
    setLenguaje("")
  }

  async function copyPrompt(cual: LenguajeElegible) {
    try {
      await navigator.clipboard.writeText(PROMPTS[cual].texto)
      setCopied(cual)
      setTimeout(() => setCopied(null), 1500)
    } catch {
      setError("No se pudo copiar automaticamente; vuelve a intentarlo.")
    }
  }

  async function handleImport() {
    setError(null)
    setResult(null)
    let parsed: unknown
    try {
      parsed = JSON.parse(jsonText)
    } catch (e) {
      setError(`El JSON no es valido: ${String(e)}`)
      return
    }
    const items: EjercicioCreate[] = Array.isArray(parsed)
      ? (parsed as EjercicioCreate[])
      : [parsed as EjercicioCreate]
    if (items.length === 0) {
      setError("No encontre ningun ejercicio en el JSON.")
      return
    }
    const sinLenguaje = items.filter((item) => !item.language).length
    if (sinLenguaje > 0 && !lenguaje) {
      setFaltaLenguaje(true)
      return
    }
    setImporting(true)
    let ok = 0
    const errs: string[] = []
    for (const [i, item] of items.entries()) {
      try {
        await createEjercicio(
          {
            ...item,
            materia_id: materiaId,
            ...(item.language ? {} : lenguaje ? { language: lenguaje } : {}),
          },
          getToken,
        )
        ok++
      } catch (e) {
        errs.push(`Ejercicio ${i + 1}: ${String(e)}`)
      }
    }
    setImporting(false)
    onImported()
    if (errs.length === 0) {
      setResult(`Listo: ${ok} ejercicio${ok !== 1 ? "s" : ""} importado${ok !== 1 ? "s" : ""}.`)
      setJsonText("")
      setFaltaLenguaje(false)
      setLenguaje("")
    } else {
      setResult(`Importados ${ok}. Con errores:\n${errs.join("\n")}`)
    }
  }

  return (
    <Modal isOpen={true} onClose={onClose} title="Importar ejercicio desde JSON" size="md">
      <div className="space-y-3 text-sm">
        <div className="border border-border rounded p-3 space-y-2">
          <p className="font-medium">
            No tenes el JSON? Copia el prompt del lenguaje y pegalo en tu IA (ChatGPT, Claude, etc.)
          </p>
          <div className="flex flex-wrap gap-2">
            {(Object.keys(PROMPTS) as LenguajeElegible[]).map((cual) => (
              <button
                key={cual}
                type="button"
                onClick={() => copyPrompt(cual)}
                className="flex items-center gap-1.5 border border-border rounded px-3 py-1 text-xs hover:bg-canvas"
              >
                {copied === cual ? "Copiado!" : `Copiar prompt de ${PROMPTS[cual].etiqueta}`}
              </button>
            ))}
          </div>
          <p className="text-xs text-muted">
            Agrega tu consigna al final del prompt y trae aca el JSON que te devuelva.
          </p>
        </div>

        <div>
          <label htmlFor="import-json-textarea" className="block text-xs text-muted mb-1">
            Pega el JSON del ejercicio
          </label>
          <textarea
            id="import-json-textarea"
            value={jsonText}
            onChange={(e) => cambiarJson(e.target.value)}
            rows={10}
            className="w-full border border-border rounded px-2 py-1 font-mono text-xs"
            placeholder={
              '{ "titulo": "...", "enunciado_md": "...", "language": "python", "unidad_tematica": "...", ... }'
            }
          />
        </div>

        <div className="flex items-center gap-2">
          <label htmlFor="import-json-file" className="text-xs text-muted">
            o subi un archivo:
          </label>
          <input
            id="import-json-file"
            type="file"
            accept=".json,application/json"
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (!f) return
              f.text()
                .then(cambiarJson)
                .catch(() => setError("No se pudo leer el archivo."))
            }}
            className="text-xs"
          />
        </div>

        {faltaLenguaje && (
          <div className="text-amber-800 bg-amber-50 border border-amber-200 rounded p-2 space-y-2">
            <p>
              Falta el lenguaje en algun ejercicio del JSON (el campo "language"). Elegilo para
              importarlo; si no, se tomaria como Python y un ejercicio de PSeInt quedaria con
              pruebas que no corren.
            </p>
            <div className="flex items-center gap-2">
              <label htmlFor="import-json-lenguaje" className="text-xs">
                Lenguaje de los ejercicios sin "language"
              </label>
              <select
                id="import-json-lenguaje"
                value={lenguaje}
                onChange={(e) => setLenguaje(e.target.value as LenguajeElegible | "")}
                className="border border-border rounded px-2 py-1 text-xs bg-white"
              >
                <option value="">Elegi uno</option>
                <option value="python">Python</option>
                <option value="pseint">PSeInt</option>
              </select>
            </div>
          </div>
        )}

        {error && (
          <div className="text-red-600 bg-red-50 border border-red-200 rounded p-2 whitespace-pre-wrap">
            {error}
          </div>
        )}
        {result && (
          <div className="text-emerald-700 bg-emerald-50 border border-emerald-200 rounded p-2 whitespace-pre-wrap">
            {result}
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2 border-t border-border">
          <button
            type="button"
            onClick={onClose}
            className="px-3 py-1.5 border border-border rounded hover:bg-canvas"
          >
            Cerrar
          </button>
          <button
            type="button"
            onClick={handleImport}
            disabled={importing || !jsonText.trim() || !materiaId}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-accent-brand text-white rounded hover:opacity-90 disabled:opacity-50"
          >
            <Upload className="w-4 h-4" />
            {importing ? "Importando..." : "Importar"}
          </button>
        </div>
      </div>
    </Modal>
  )
}
