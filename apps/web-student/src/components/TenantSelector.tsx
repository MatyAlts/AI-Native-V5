import { useEffect } from "react"
import { SELECTED_TENANT_STORAGE_KEY } from "../auth"
import { elegirTenantInicial } from "../lib/tenantInicial"

interface Universidad {
  id: string
  tenant_id: string
  nombre: string
  codigo: string
}

/**
 * Elige la universidad activa del alumno. No dibuja nada.
 *
 * Hasta el 08/12/2026 era un desplegable «Universidad» (UM / UTN) en el
 * header. Se sacó de la vista del alumno porque no le dice nada: el alumno
 * no elige universidad, cursa en una comisión (revisión de la comisión Test
 * del Pre, 07/12). Lo que NO se sacó es la elección: cada pedido a la API
 * lleva `x-selected-tenant` con este valor (`main.tsx`), y sin él las
 * «Mis materias» no se resuelven. La regla es la de siempre: la última
 * universidad elegida si sigue siendo válida; si no, la primera por nombre
 * (`lib/tenantInicial.ts`).
 *
 * Consecuencia aceptada: una cuenta inscripta en dos universidades queda en
 * una sola y no puede pasar a la otra desde la web del alumno.
 */
export function TenantSelector() {
  useEffect(() => {
    let cancelled = false
    const persistido = localStorage.getItem(SELECTED_TENANT_STORAGE_KEY) ?? ""
    fetch("/api/v1/universidades/mine?limit=100")
      .then((r) => r.json())
      .then((body: { data: Universidad[] }) => {
        if (cancelled) return
        const inicial = elegirTenantInicial(body.data ?? [], persistido)
        if (inicial && inicial !== persistido) {
          localStorage.setItem(SELECTED_TENANT_STORAGE_KEY, inicial)
        }
      })
      .catch(() => {
        /* best-effort */
      })
    return () => {
      cancelled = true
    }
  }, [])

  return null
}
