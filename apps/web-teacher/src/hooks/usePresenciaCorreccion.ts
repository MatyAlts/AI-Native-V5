/**
 * Cartel "X la esta corrigiendo" (change concurrencia-correcciones-docentes, D9).
 *
 * Mientras `activo` (el formulario de corrección está abierto para editar), avisa
 * al servidor al montar y cada 30 s, y con cada respuesta actualiza la lista de
 * OTROS docentes presentes. Al desmontar, cambiar de entrega o cerrar la pestaña
 * (`pagehide`, con `keepalive`) retira el aviso.
 *
 * Es un aviso: si un latido falla, no se muestra nada y el formulario sigue igual.
 * El servidor cuenta a un docente como presente hasta 90 s después de su último
 * aviso, así que un latido perdido o una pestaña en segundo plano (el navegador
 * espacia los timers a uno por minuto) no lo hace desaparecer.
 *
 * `getToken` se lee de un ref y no entra en las dependencias del effect: si el
 * caller lo pasa como closure inline, cada render reiniciaría el latido (gotcha
 * del repo: loops de requests por closures en deps de `useEffect`).
 */
import { useEffect, useRef, useState } from "react"
import { type PresenciaOtro, anunciarPresencia, retirarPresencia } from "../lib/api"

export const LATIDO_PRESENCIA_MS = 30_000

export function usePresenciaCorreccion(
  entregaId: string | null,
  getToken: () => Promise<string | null>,
  activo: boolean,
): PresenciaOtro[] {
  const [otros, setOtros] = useState<PresenciaOtro[]>([])
  const tokenRef = useRef(getToken)
  tokenRef.current = getToken

  useEffect(() => {
    if (!entregaId || !activo) {
      setOtros([])
      return
    }
    let vigente = true
    const token = () => tokenRef.current()

    const avisar = async () => {
      try {
        const lista = await anunciarPresencia(entregaId, token)
        if (vigente) setOtros(lista)
      } catch {
        /* un aviso perdido no rompe nada: el próximo latido lo repone */
      }
    }
    void avisar()
    const intervalo = window.setInterval(() => void avisar(), LATIDO_PRESENCIA_MS)

    const alCerrar = () => {
      void retirarPresencia(entregaId, token, { keepalive: true }).catch(() => {})
    }
    window.addEventListener("pagehide", alCerrar)

    return () => {
      vigente = false
      window.clearInterval(intervalo)
      window.removeEventListener("pagehide", alCerrar)
      setOtros([])
      void retirarPresencia(entregaId, token).catch(() => {})
    }
  }, [entregaId, activo])

  return otros
}
