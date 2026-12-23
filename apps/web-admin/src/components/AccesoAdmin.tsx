/**
 * Muestra el panel solo a cuentas administradoras.
 *
 * El rol lo decide el servidor: se consulta una lectura que exige superadmin o
 * docente_admin. Con 403 no se dibuja ninguna pantalla; con cualquier otro
 * error tampoco, y se ofrece reintentar. No reemplaza los controles del
 * servidor: solo evita mostrar un panel que la cuenta no puede usar.
 */
import { SignOutButton, useUser } from "@clerk/clerk-react"
import { Button, Card } from "@platform/ui"
import { type ReactNode, useCallback, useEffect, useState } from "react"
import { HttpError, verificarAccesoAdmin } from "../lib/api"

type Estado = "verificando" | "permitido" | "denegado" | "error"

export function AccesoAdmin({ children }: { children: ReactNode }) {
  const { user } = useUser()
  // La key vuelve a comprobar si cambia la cuenta sin recargar la pagina.
  return (
    <Comprobacion key={user?.id} email={user?.primaryEmailAddress?.emailAddress}>
      {children}
    </Comprobacion>
  )
}

function Comprobacion({ email, children }: { email: string | undefined; children: ReactNode }) {
  const [estado, setEstado] = useState<Estado>("verificando")

  const verificar = useCallback(() => {
    setEstado("verificando")
    verificarAccesoAdmin().then(
      () => setEstado("permitido"),
      // Solo el 403 es "sin acceso". Un 401 puede ser el token de Clerk que
      // todavia no llego: no hay que dejar afuera a un admin por eso.
      (e: unknown) => setEstado(e instanceof HttpError && e.status === 403 ? "denegado" : "error"),
    )
  }, [])

  useEffect(() => {
    verificar()
  }, [verificar])

  if (estado === "permitido") return <>{children}</>

  return (
    <div className="min-h-screen flex items-center justify-center bg-surface-alt px-4 py-6">
      <main className="w-full max-w-[420px]">
        <div className="mb-6 flex items-center justify-center gap-2 text-sm">
          <img src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" className="h-6 w-6" />
          <span className="font-semibold text-ink">Active Socrático</span>
          <span className="text-muted">Administración</span>
        </div>
        {estado === "verificando" && (
          <output className="flex flex-col items-center gap-3 text-sm font-medium text-body">
            <span
              aria-hidden="true"
              className="h-5 w-5 animate-spin rounded-full border-2 border-border-soft border-t-accent-brand motion-reduce:animate-none"
            />
            Comprobando acceso…
          </output>
        )}
        {estado === "denegado" && (
          <Aviso
            titulo="Tu cuenta no tiene acceso al panel de administración"
            texto="Si necesitás entrar, pedile el acceso a quien administra la plataforma. Si tenés otra cuenta, cerrá sesión y entrá con esa."
            email={email}
          >
            <CerrarSesion variant="primary" />
          </Aviso>
        )}
        {estado === "error" && (
          <div role="alert">
            <Aviso
              titulo="No pudimos comprobar tu acceso"
              texto="Algo falló al consultar el servidor. No quiere decir que tu cuenta no tenga acceso: probá de nuevo en un momento."
              email={email}
            >
              <Button type="button" className={BOTON} onClick={verificar}>
                Reintentar
              </Button>
              <CerrarSesion variant="secondary" />
            </Aviso>
          </div>
        )}
      </main>
    </div>
  )
}

const BOTON = "min-h-10 w-full sm:w-auto"

function CerrarSesion({ variant }: { variant: "primary" | "secondary" }) {
  return (
    <SignOutButton redirectUrl="/admin/">
      <Button type="button" variant={variant} className={BOTON}>
        Cerrar sesión
      </Button>
    </SignOutButton>
  )
}

function Aviso({
  titulo,
  texto,
  email,
  children,
}: {
  titulo: string
  texto: string
  email: string | undefined
  children: ReactNode
}) {
  return (
    <Card className="p-6 text-sm text-body">
      <h1 className="mb-2 text-balance text-lg font-semibold leading-snug tracking-tight text-ink">
        {titulo}
      </h1>
      <p className="text-pretty leading-relaxed">{texto}</p>
      {email && (
        <p className="mt-4 border-t border-border-soft pt-4 text-xs text-muted">
          Entraste con
          <strong className="block text-sm font-medium text-ink [overflow-wrap:anywhere]">
            {email}
          </strong>
        </p>
      )}
      <div className="mt-6 flex flex-wrap gap-2">{children}</div>
    </Card>
  )
}
