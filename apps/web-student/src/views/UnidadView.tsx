/**
 * Pagina de una unidad en el campus del alumno (HU-035):
 * `/curso/$comisionId/unidad/$unidadId?pestana=introduccion|tps`.
 *
 * Sigue el prototipo aprobado (`Unidad.dc.html`, `UnidadTps.dc.html`) y usa
 * todo el ancho: ruta, "Unidad N" (por posicion) arriba del nombre sin el
 * prefijo "Unidad N · ", links a la unidad anterior y siguiente, y dos
 * pestañas: la introduccion que escribio el docente (en el recuadro aislado)
 * y los trabajos practicos PUBLICADOS de esa unidad, con su cantidad.
 *
 * Cada TP es una tarjeta: titulo, cuando se entrego o cuando vence, "Ejercicios
 * X de Y" con una barra (Y sale de `GET /tareas-practicas/<id>/ejercicios`, una
 * query por TP; X de los `ejercicio_estados` completados de su entrega; sin
 * ejercicios no hay barra) y el estado (`lib/estadoTp.ts`). Cada TP lleva al
 * flujo de siempre: `/materia/<materia_id>?tareaId=<tp>` abre ese TP directo.
 *
 * Una unidad que todavia no abrio solo dice cuando abre: ni introduccion (el
 * backend tampoco la manda, `unidad_para_lector`) ni links a TPs.
 *
 * HU-085: si el docente escribio declaraciones en la unidad, al pie de la
 * Introduccion (afuera del recuadro aislado, que no puede habilitar nada)
 * aparece «¿Estás listo para el TP?» con una casilla por declaracion. Hasta
 * confirmarlas todas, los TP de la unidad que el alumno no empezo no son link
 * (`lib/declaracionUnidad.ts::tpHabilitado`). Si no se puede saber si declaro
 * (error del servidor), los TP quedan habilitados: el bloqueo es un empujon,
 * no un control, y no se traba a nadie por una falla nuestra.
 */
import { HelpButton, HtmlAislado } from "@platform/ui"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { type ReactNode, useState } from "react"
import {
  type AvailableTarea,
  type Entrega,
  type TokenGetter,
  declararUnidad,
  getDeclaracionUnidad,
  listEjerciciosTp,
} from "../lib/api"
import { estaEntregada, tituloSinPrefijo } from "../lib/avanceCampus"
import { tieneDeclaraciones, tpHabilitado } from "../lib/declaracionUnidad"
import { type TipoEstadoTp, estadoTp } from "../lib/estadoTp"
import { diaDeInstante, formatearFecha, unidadAbierta } from "../lib/fechaCampus"
import { helpContent } from "../utils/helpContent"
import {
  BarraAvance,
  CampusCargando,
  CampusError,
  CampusPagina,
  CursoNoEncontrado,
  EYEBROW,
  PESTANA,
  PESTANA_ACTIVA,
  PESTANA_INACTIVA,
  RutaCampus,
  Separador,
  TARJETA,
  tpsDeUnidad,
  useCampusComision,
} from "./CursoView"

export type PestanaUnidad = "introduccion" | "tps"

export interface UnidadViewProps {
  comisionId: string
  unidadId: string
  pestana: PestanaUnidad
  getToken: TokenGetter
  /** "YYYY-MM-DD" en Argentina (`hoyCampus()`); inyectable para las pruebas. */
  hoy: string
}

export function UnidadView({ comisionId, unidadId, pestana, getToken, hoy }: UnidadViewProps) {
  const { materias, unidades, tareas, entregas, materia, unidadesOrdenadas, publicadas, porTp } =
    useCampusComision(comisionId, getToken)
  const declaraciones = unidades.data?.find((u) => u.id === unidadId)?.declaraciones ?? null
  const conDeclaracion = tieneDeclaraciones(declaraciones)
  const declaracion = useQuery({
    queryKey: ["campus", "declaracion", unidadId],
    queryFn: () => getDeclaracionUnidad(unidadId, getToken),
    enabled: conDeclaracion,
  })

  if (materias.isLoading || unidades.isLoading) return <CampusCargando />
  if (materias.error) return <CampusError texto="No pudimos cargar tus cursos." />
  if (!materia) return <CursoNoEncontrado />
  if (unidades.error) return <CampusError texto="No pudimos cargar la unidad." />

  const indice = unidadesOrdenadas.findIndex((u) => u.id === unidadId)
  const unidad = unidadesOrdenadas[indice]
  if (!unidad) {
    return (
      <div className="flex-1 flex items-center justify-center p-8">
        <div className="max-w-md text-center space-y-3">
          <p className="text-sm font-medium text-body">Esta unidad no existe en tu curso.</p>
          <Link
            to="/curso/$comisionId"
            params={{ comisionId }}
            className="text-sm underline text-body"
          >
            Volver al curso
          </Link>
        </div>
      </div>
    )
  }

  const abierta = unidadAbierta(unidad.fecha_apertura, hoy)
  const tps = tpsDeUnidad(publicadas, unidad.id)
  const titulo = tituloSinPrefijo(unidad.nombre)
  const anterior = unidadesOrdenadas[indice - 1]
  const siguiente = unidadesOrdenadas[indice + 1]

  return (
    <CampusPagina>
      <header className="flex flex-col gap-2.5 animate-fade-in-down">
        <RutaCampus>
          <Link to="/" className="text-muted hover:text-body no-underline">
            Mis cursos
          </Link>
          <Separador />
          <Link
            to="/curso/$comisionId"
            params={{ comisionId }}
            className="text-muted hover:text-body no-underline"
          >
            {materia.nombre}
          </Link>
        </RutaCampus>
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-col gap-1 min-w-0">
            <span className={EYEBROW}>Unidad {indice + 1}</span>
            <h1 className="text-3xl font-semibold tracking-tight text-ink leading-tight">
              {titulo}
            </h1>
          </div>
          <div className="flex items-center gap-2">
            {anterior && (
              <VecinaUnidad comisionId={comisionId} unidadId={anterior.id} nombre={anterior.nombre}>
                ← Unidad anterior
              </VecinaUnidad>
            )}
            {siguiente && (
              <VecinaUnidad
                comisionId={comisionId}
                unidadId={siguiente.id}
                nombre={siguiente.nombre}
              >
                Siguiente unidad →
              </VecinaUnidad>
            )}
            <HelpButton title={titulo} content={helpContent.campusUnidad} />
          </div>
        </div>
        {unidad.descripcion && (
          <p className="text-sm text-muted leading-relaxed max-w-2xl">{unidad.descripcion}</p>
        )}
        {abierta && (
          <div
            role="tablist"
            aria-label="Secciones de la unidad"
            className="flex flex-wrap gap-1 border-b border-border mt-1"
          >
            <Pestana
              comisionId={comisionId}
              unidadId={unidadId}
              valor="introduccion"
              activa={pestana === "introduccion"}
            >
              Introducción
            </Pestana>
            <Pestana
              comisionId={comisionId}
              unidadId={unidadId}
              valor="tps"
              activa={pestana === "tps"}
            >
              Trabajos prácticos
              <span className="text-[11px] font-semibold px-[7px] py-0.5 rounded-full bg-accent-brand-soft/50 text-accent-brand-deep">
                {tps.length}
              </span>
            </Pestana>
          </div>
        )}
      </header>

      {!abierta ? (
        <div className={`${TARJETA} border-border p-6 text-sm text-body`}>
          Esta unidad abre el {formatearFecha(unidad.fecha_apertura ?? "")}
        </div>
      ) : pestana === "introduccion" ? (
        <section role="tabpanel" aria-label="Introducción">
          {unidad.introduccion_html ? (
            <HtmlAislado html={unidad.introduccion_html} titulo="Introducción de la unidad" />
          ) : (
            <p className="text-sm text-muted">Esta unidad todavía no tiene introducción</p>
          )}
          {conDeclaracion && (
            <ListoParaElTp
              comisionId={comisionId}
              unidadId={unidadId}
              declaraciones={(declaraciones ?? []).filter((d) => d.trim() !== "")}
              declarada={declaracion.data?.declarada ?? false}
              cargando={declaracion.isLoading}
              getToken={getToken}
            />
          )}
        </section>
      ) : (
        <section role="tabpanel" aria-label="Trabajos prácticos" className="flex flex-col gap-3">
          {tareas.isLoading && <p className="text-sm text-muted">Cargando trabajos prácticos...</p>}
          {tareas.error && (
            <p className="text-sm text-danger">No pudimos cargar los trabajos prácticos.</p>
          )}
          {!tareas.isLoading && !tareas.error && tps.length === 0 && (
            <p className="text-sm text-muted">
              Esta unidad todavía no tiene trabajos prácticos publicados.
            </p>
          )}
          {tps.map((tp) => {
            const entrega = porTp.get(tp.id) ?? null
            // Mientras no se sabe si declaro o si ya lo empezo, la tarjeta no
            // es link (sin aviso); con error se habilita (ver docstring).
            const sabiendo =
              conDeclaracion && !entrega && (declaracion.isLoading || entregas.isLoading)
            const habilitado =
              declaracion.isError ||
              entregas.isError ||
              tpHabilitado({
                declaraciones,
                declarada: declaracion.data?.declarada ?? false,
                tieneEntrega: entrega !== null,
              })
            return (
              <TarjetaTp
                key={tp.id}
                tp={tp}
                materiaId={materia.materia_id}
                entrega={entrega}
                getToken={getToken}
                hoy={hoy}
                bloqueo={sabiendo ? "cargando" : habilitado ? null : "falta-declarar"}
                comisionId={comisionId}
                unidadId={unidadId}
              />
            )
          })}
        </section>
      )}
    </CampusPagina>
  )
}

function VecinaUnidad({
  comisionId,
  unidadId,
  nombre,
  children,
}: {
  comisionId: string
  unidadId: string
  nombre: string
  children: ReactNode
}) {
  return (
    <Link
      to="/curso/$comisionId/unidad/$unidadId"
      params={{ comisionId, unidadId }}
      search={{ pestana: "introduccion" }}
      title={nombre}
      className="px-3 py-2 rounded-md bg-surface-alt text-[13px] text-ink no-underline hover:bg-sidebar-bg-edge transition-colors"
    >
      {children}
    </Link>
  )
}

function Pestana({
  comisionId,
  unidadId,
  valor,
  activa,
  children,
}: {
  comisionId: string
  unidadId: string
  valor: PestanaUnidad
  activa: boolean
  children: ReactNode
}) {
  return (
    <Link
      to="/curso/$comisionId/unidad/$unidadId"
      params={{ comisionId, unidadId }}
      search={{ pestana: valor }}
      replace
      role="tab"
      aria-selected={activa}
      className={`${PESTANA} ${activa ? PESTANA_ACTIVA : PESTANA_INACTIVA}`}
    >
      {children}
    </Link>
  )
}

const CHIP: Record<TipoEstadoTp, string> = {
  calificado: "bg-success-soft text-success",
  esperando: "bg-accent-brand-soft/50 text-accent-brand-deep",
  en_curso: "bg-warning-soft text-warning",
  pendiente: "bg-surface-alt text-muted",
}

/**
 * La linea de abajo del titulo: cuando se entrego (si ya se mando) o cuando
 * vence / cerro (`fecha_fin`). Las dos son instantes: se pasan al dia de
 * Argentina antes de comparar o mostrar.
 */
function detalleTp(tp: AvailableTarea, entrega: Entrega | null, hoy: string): string | null {
  if (estaEntregada(entrega)) {
    const dia = diaDeInstante(entrega?.submitted_at)
    return dia ? `Entregado el ${formatearFecha(dia)}` : null
  }
  const fin = diaDeInstante(tp.fecha_fin)
  if (!fin) return null
  return fin >= hoy ? `Vence el ${formatearFecha(fin)}` : `Cerró el ${formatearFecha(fin)}`
}

/**
 * HU-085: por que una tarjeta de TP no es link. `cargando` = todavia no se sabe
 * si el alumno declaro; `falta-declarar` = no confirmo «¿Estás listo para el
 * TP?» y no empezo este TP.
 */
export type BloqueoTp = "cargando" | "falta-declarar" | null

export function TarjetaTp({
  tp,
  materiaId,
  entrega,
  getToken,
  hoy,
  bloqueo = null,
  comisionId,
  unidadId,
}: {
  tp: AvailableTarea
  materiaId: string
  entrega: Entrega | null
  getToken: TokenGetter
  hoy: string
  bloqueo?: BloqueoTp
  comisionId?: string
  unidadId?: string
}) {
  const ejercicios = useQuery({
    queryKey: ["campus", "ejercicios-tp", tp.id],
    queryFn: () => listEjerciciosTp(tp.id, getToken),
    staleTime: 5 * 60 * 1000,
  })
  const estado = estadoTp(entrega)
  const detalle = detalleTp(tp, entrega, hoy)
  const total = Array.isArray(ejercicios.data) ? ejercicios.data.length : 0
  const hechos = Math.min(
    total,
    (entrega?.ejercicio_estados ?? []).filter((e) => e.completado).length,
  )
  const contenido = (
    <>
      <span className="flex flex-col gap-1 flex-[1_1_320px] min-w-0">
        <span className="text-base font-semibold leading-snug">{tp.titulo}</span>
        {detalle && <span className="text-[13px] text-muted">{detalle}</span>}
      </span>
      {total > 0 && (
        <span className="flex flex-col gap-1.5 flex-[0_1_200px] min-w-[140px]">
          <span className="text-xs text-body">{`Ejercicios ${hechos} de ${total}`}</span>
          <BarraAvance valor={hechos} max={total} etiqueta="Ejercicios completados" />
        </span>
      )}
      <span
        className={`shrink-0 whitespace-nowrap text-[13px] font-medium px-3 py-1 rounded-full ${CHIP[estado.tipo]}`}
      >
        {estado.etiqueta}
      </span>
    </>
  )
  if (bloqueo !== null) {
    return (
      <div
        aria-disabled="true"
        className={`${TARJETA} border-border flex flex-col gap-3 px-5 py-[18px] text-ink opacity-90`}
      >
        <div className="flex flex-wrap items-center gap-4">{contenido}</div>
        {bloqueo === "falta-declarar" && (
          <p className="text-[13px] text-body">
            Antes de empezar, completá{" "}
            {comisionId && unidadId ? (
              <Link
                to="/curso/$comisionId/unidad/$unidadId"
                params={{ comisionId, unidadId }}
                search={{ pestana: "introduccion" }}
                className="underline text-accent-brand-deep"
              >
                «¿Estás listo para el TP?»
              </Link>
            ) : (
              <span>«¿Estás listo para el TP?»</span>
            )}{" "}
            al final de la Introducción.
          </p>
        )}
      </div>
    )
  }
  return (
    <Link
      to="/materia/$id"
      params={{ id: materiaId }}
      search={{ tareaId: tp.id }}
      className={`${TARJETA} flex flex-wrap items-center gap-4 px-5 py-[18px] no-underline text-ink hover:border-accent-brand/60 transition-colors ${
        estado.tipo === "en_curso" ? "border-accent-brand/40" : "border-border"
      }`}
    >
      {contenido}
    </Link>
  )
}

/**
 * HU-085: «¿Estás listo para el TP?» al pie de la Introduccion. Lo pone la
 * plataforma, fuera del recuadro aislado. Una casilla por declaracion;
 * «Confirmar» se habilita con todas marcadas y manda el POST.
 */
function ListoParaElTp({
  comisionId,
  unidadId,
  declaraciones,
  declarada,
  cargando,
  getToken,
}: {
  comisionId: string
  unidadId: string
  declaraciones: string[]
  declarada: boolean
  cargando: boolean
  getToken: TokenGetter
}) {
  const qc = useQueryClient()
  const [marcadas, setMarcadas] = useState<ReadonlySet<string>>(new Set())
  const confirmar = useMutation({
    mutationFn: () => declararUnidad(unidadId, [...marcadas], getToken),
    onSuccess: (data) => {
      qc.setQueryData(["campus", "declaracion", unidadId], data)
    },
  })
  const todas = declaraciones.every((d) => marcadas.has(d))
  const alternar = (d: string) =>
    setMarcadas((prev) => {
      const sig = new Set(prev)
      if (sig.has(d)) sig.delete(d)
      else sig.add(d)
      return sig
    })
  const irATps = (
    <Link
      to="/curso/$comisionId/unidad/$unidadId"
      params={{ comisionId, unidadId }}
      search={{ pestana: "tps" }}
      className="underline text-accent-brand-deep"
    >
      Ir a los trabajos prácticos
    </Link>
  )

  // Sin saber todavia si declaro, no se muestra nada (ni casillas que
  // despues desaparecen).
  if (cargando) return null

  return (
    <section
      aria-labelledby="titulo-listo-tp"
      className={`${TARJETA} border-border mt-4 p-5 flex flex-col gap-3`}
    >
      <h2 id="titulo-listo-tp" className="text-base font-semibold text-ink">
        ¿Estás listo para el TP?
      </h2>
      {confirmar.isSuccess ? (
        <p className="text-sm text-body" aria-live="polite">
          ¡Listo! Ya podés ir a los trabajos prácticos de la unidad. {irATps}
        </p>
      ) : declarada ? (
        <p className="text-sm text-body">
          Ya confirmaste que estás listo para los trabajos prácticos de esta unidad. {irATps}
        </p>
      ) : (
        <>
          <p className="text-sm text-muted">
            Marcá cada casilla cuando puedas decir que es cierto. Con todas marcadas se habilitan
            los trabajos prácticos de la unidad.
          </p>
          <ul className="flex flex-col gap-2">
            {declaraciones.map((d) => (
              <li key={d}>
                <label className="flex items-start gap-2 text-sm text-ink cursor-pointer">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={marcadas.has(d)}
                    onChange={() => alternar(d)}
                  />
                  <span>{d}</span>
                </label>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              disabled={!todas || confirmar.isPending}
              onClick={() => confirmar.mutate()}
              className="px-4 py-2 rounded-md bg-accent-brand text-white text-sm font-medium disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {confirmar.isPending ? "Confirmando..." : "Confirmar"}
            </button>
            {confirmar.isError && (
              <p className="text-sm text-danger" role="alert">
                No pudimos guardar tu confirmación. Probá de nuevo.
              </p>
            )}
          </div>
        </>
      )}
    </section>
  )
}
