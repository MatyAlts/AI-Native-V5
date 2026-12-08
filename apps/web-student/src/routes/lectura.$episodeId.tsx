/**
 * «Ver lo que hiciste»: /lectura/$episodeId?intentos=a,b,c (change
 * `alumno-ve-entrega-solo-lectura`). Fuera de `/episodio/...` a propósito: así
 * lleva la barra «Mis cursos» y no comparte ruta con el episodio en curso.
 */
import { createFileRoute, useNavigate, useRouter } from "@tanstack/react-router"
import { EpisodioLectura } from "../components/EpisodioLectura"
import { leerIntentos } from "../lib/intentosEjercicio"

export const Route = createFileRoute("/lectura/$episodeId")({
  validateSearch: (search: Record<string, unknown>): { intentos?: string } =>
    typeof search.intentos === "string" ? { intentos: search.intentos } : {},
  component: LecturaPage,
})

function LecturaPage() {
  const { episodeId } = Route.useParams()
  const { intentos } = Route.useSearch()
  const { getToken } = Route.useRouteContext()
  const navigate = useNavigate()
  const router = useRouter()
  const lista = leerIntentos(intentos)
  return (
    <EpisodioLectura
      episodeId={episodeId}
      intentos={lista.includes(episodeId) ? lista : [...lista, episodeId]}
      getToken={getToken}
      onElegirIntento={(id) =>
        void navigate({
          to: "/lectura/$episodeId",
          params: { episodeId: id },
          search: intentos ? { intentos } : {},
          replace: true,
        })
      }
      onVolver={() => {
        if (window.history.length > 1) router.history.back()
        else void navigate({ to: "/" })
      }}
      onEpisodioAbierto={(id) =>
        void navigate({ to: "/episodio/$id", params: { id }, replace: true })
      }
    />
  )
}
