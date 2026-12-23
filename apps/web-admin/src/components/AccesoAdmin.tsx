/**
 * Muestra el panel solo a cuentas administradoras.
 *
 * El rol lo decide el servidor: se consulta una lectura que exige superadmin o
 * docente_admin. Con 403 no se dibuja ninguna pantalla; con cualquier otro
 * error tampoco, y se ofrece reintentar. No reemplaza los controles del
 * servidor: solo evita mostrar un panel que la cuenta no puede usar.
 */
import { SignOutButton } from "@clerk/clerk-react"
import { type ReactNode, useCallback, useEffect, useState } from "react"
import { HttpError, verificarAccesoAdmin } from "../lib/api"

type Estado = "verificando" | "permitido" | "denegado" | "error"

export function AccesoAdmin({ children }: { children: ReactNode }) {
  const [estado, setEstado] = useState<Estado>("verificando")

  const verificar = useCallback(() => {
    setEstado("verificando")
    verificarAccesoAdmin().then(
      () => setEstado("permitido"),
      (e: unknown) => setEstado(e instanceof HttpError && e.status === 403 ? "denegado" : "error"),
    )
  }, [])

  useEffect(() => {
    verificar()
  }, [verificar])

  if (estado === "permitido") return <>{children}</>

  return (
    <div className="min-h-screen flex flex-col items-center justify-center gap-4 p-6 text-center">
      {estado === "verificando" && <p>Verificando acceso…</p>}
      {estado === "denegado" && (
        <>
          <h1 className="text-lg font-semibold">Tu cuenta no tiene acceso a este panel</h1>
          <p>El panel de administración es solo para cuentas administradoras.</p>
        </>
      )}
      {estado === "error" && (
        <>
          <p role="alert">No pudimos verificar tu acceso.</p>
          <button type="button" className="underline" onClick={verificar}>
            Reintentar
          </button>
        </>
      )}
      {estado !== "verificando" && (
        <SignOutButton redirectUrl="/admin/">
          <button type="button" className="underline">
            Cerrar sesión
          </button>
        </SignOutButton>
      )}
    </div>
  )
}
