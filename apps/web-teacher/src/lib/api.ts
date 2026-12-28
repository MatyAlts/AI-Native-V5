/**
 * Cliente API del web-teacher.
 *
 * F8: usa OIDC real con useAuthenticatedFetch. Todas las funciones toman
 * un TokenGetter como primer parámetro.
 */

// Categorias canonicas del CONTINUO ordinal (Protocolo B). Estas 3 tienen un
// orden superficial↔reflexiva (APPROPRIATION_ORDINAL en classifier-service /
// platform-ops). Deben coincidir con classifier-service.
export type AppropriationCanonical =
  | "delegacion_pasiva"
  | "apropiacion_superficial"
  | "apropiacion_reflexiva"

// Eje ORTOGONAL al continuo: el alumno trabajo sin apoyarse en el tutor. NO
// tiene ordinal (no entra en APPROPRIATION_ORDINAL) — se ignora en curvas/slopes
// longitudinales y se pinta en GRIS. Debe coincidir con classifier-service.
export type AppropriationAutonomo = "autonomo"

// Sumidero (B2b, v4.1.0): el arbol corrio y no pudo decidir un eje. NO tiene
// ordinal (no entra en APPROPRIATION_ORDINAL) — es ausencia de medicion, no
// un punto del continuo. Debe coincidir con classifier-service.
export type AppropriationSinClasificar = "sin_clasificar"

// Subgrupos diagnosticos (capa de analisis sobre episodios ya clasificados).
// Deben coincidir con classifier-service/services/subgrupo.py.
export type AppropriationSubgroup =
  | "autonomo_competente"
  | "autonomo_trabado"
  | "escribe_sin_validar"
  | "desenganchado"
  | "colaborador_reflexivo"
  | "colaborador_funcional"
  | "dependiente"
  | "indeterminado"

// Niveles cognitivos del Protocolo A.
export type CognitiveLevelLabel = "N1" | "N2" | "N3" | "N4"

// La etiqueta OFICIAL del classifier es una de las 3 canonicas del continuo o el
// eje ortogonal `autonomo`. (classification.appropriation, trajectories,
// displays, etc. usan este tipo).
export type AppropriationLabel =
  | AppropriationCanonical
  | AppropriationAutonomo
  | AppropriationSinClasificar

// Etiqueta para RATING inter-rater (kappa): ademas de las etiquetas oficiales
// admite subgrupos diagnosticos y niveles N1-N4 (protocolos configurables).
export type RatingLabel = AppropriationLabel | AppropriationSubgroup | CognitiveLevelLabel

export interface TrajectoryPoint {
  episode_id: string
  classified_at: string
  appropriation: AppropriationLabel
  // `features.subgrupo.key` (aditivo, informativo; ausente en backends viejos).
  subgrupo_key?: string | null
  // HU-007: lo calcula el backend (`platform_ops.pasiva_por_sobreuso`); la UI no
  // recalcula la regla. Ausente en backends viejos = false (delegacion).
  pasiva_por_sobreuso?: boolean
}

export interface StudentTrajectory {
  student_pseudonym: string
  n_episodes: number
  first_classification: AppropriationLabel | null
  last_classification: AppropriationLabel | null
  max_appropriation_reached: AppropriationLabel | null
  progression_label: "mejorando" | "estable" | "empeorando" | "insuficiente"
  tercile_means: [number, number, number] | null
  points: TrajectoryPoint[]
}

export interface CohortProgression {
  comision_id: string
  n_students: number
  n_students_with_enough_data: number
  mejorando: number
  estable: number
  empeorando: number
  insuficiente: number
  net_progression_ratio: number
  trajectories: StudentTrajectory[]
}

export interface KappaRating {
  episode_id: string
  rater_a: RatingLabel
  rater_b: RatingLabel
}

export interface KappaResult {
  kappa: number
  n_episodes: number
  observed_agreement: number
  expected_agreement: number
  interpretation: string
  per_class_agreement: Record<string, number>
  confusion_matrix: Record<string, Record<string, number>>
  // Estadisticos adicionales (defensa ante paradoja de prevalencia).
  ac1: number
  ac1_interpretation: string
  kappa_se: number
  kappa_ci_95: [number, number]
}

export interface ExportJobStatus {
  job_id: string
  status: "pending" | "running" | "succeeded" | "failed"
  comision_id: string
  requested_at: string
  period_days: number
  include_prompts: boolean
  salt_hash: string
  cohort_alias: string
  started_at: string | null
  completed_at: string | null
  error: string | null
}

export type TokenGetter = () => Promise<string | null>

export async function authHeaders(getToken?: TokenGetter): Promise<Record<string, string>> {
  const headers: Record<string, string> = { "Content-Type": "application/json" }
  if (getToken) {
    const token = await getToken()
    if (token) headers.Authorization = `Bearer ${token}`
  }
  return headers
}

export async function throwIfNotOk(r: Response): Promise<void> {
  if (r.ok) return
  const raw = await r.text()
  let detail: unknown = raw
  try {
    const body = JSON.parse(raw)
    detail = body.detail ?? body.title ?? raw
  } catch {
    /* not JSON, use raw text */
  }
  // BUG-18: `detail` puede ser un array de errores de validacion de FastAPI
  // (422). Interpolarlo directo en el template string lo colapsaba a
  // "[object Object]" y perdia toda la info util. Serializamos para el
  // mensaje legible y adjuntamos el valor crudo como `.detail` para que
  // consumidores como `formatApiError` puedan armar un mensaje por campo.
  const mensaje =
    Array.isArray(detail) || (detail && typeof detail === "object")
      ? JSON.stringify(detail)
      : String(detail)
  const err = new Error(`${r.status}: ${mensaje}`) as Error & { detail?: unknown; status?: number }
  err.detail = detail
  err.status = r.status
  throw err
}

// ── Progression ───────────────────────────────────────────────────────

export async function getCohortProgression(
  comisionId: string,
  getToken?: TokenGetter,
): Promise<CohortProgression> {
  const r = await fetch(`/api/v1/analytics/cohort/${comisionId}/progression`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

// ── Student profiles (auto-llenado desde Clerk via web-student) ───────

export interface StudentProfile {
  student_pseudonym: string
  full_name: string | null
  email: string | null
  updated_at: string | null
}

export async function listStudentProfiles(
  comisionId: string,
  getToken?: TokenGetter,
): Promise<StudentProfile[]> {
  const r = await fetch(`/api/v1/comisiones/${comisionId}/students/profiles`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

// ── Kappa ─────────────────────────────────────────────────────────────

export async function computeKappa(
  ratings: KappaRating[],
  getToken?: TokenGetter,
): Promise<KappaResult> {
  const r = await fetch("/api/v1/analytics/kappa", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify({ ratings }),
  })
  await throwIfNotOk(r)
  return r.json()
}

// Episodios REALES de una comision para el inter-rater (reemplaza los demo).
export interface KappaSampleEpisode {
  episode_id: string
  clasificacion_ia: AppropriationLabel
}

export async function getKappaSample(
  comisionId: string,
  getToken?: TokenGetter,
  limit = 30,
): Promise<{ comision_id: string; episodes: KappaSampleEpisode[] }> {
  const r = await fetch(`/api/v1/analytics/kappa/sample?comision_id=${comisionId}&limit=${limit}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

// ── Inter-rater (codificación a ciegas + agregación κ) ────────────────

export interface InterraterSample {
  n: number
  episodes: { episode_id: string; comision_id: string }[]
}

/**
 * Corpus a codificar A CIEGAS, GLOBAL de materia: SOLO episodios con-tutor y
 * BALANCEADO (tope `perEje` por eje, default 50). El front resuelve la materia a
 * sus comisiones (`comisionesApi.listByMateria`) y las pasa todas, para que TODOS
 * los codificadores reciban el MISMO set (overlap → κ).
 */
export async function getInterraterSample(
  comisionIds: string[],
  getToken?: TokenGetter,
  perEje = 50,
): Promise<InterraterSample> {
  const qs = new URLSearchParams({ per_eje: String(perEje) })
  for (const id of comisionIds) qs.append("comision_id", id)
  const r = await fetch(`/api/v1/interrater/sample?${qs.toString()}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function saveInterraterRating(
  body: {
    episode_id: string
    comision_id: string
    materia_id: string
    label: string
    protocol?: string
    notes?: string | undefined
  },
  getToken?: TokenGetter,
): Promise<void> {
  const r = await fetch("/api/v1/interrater/ratings", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
}

export interface InterraterProgress {
  materia_id: string
  rated_episode_ids: string[]
}

export async function getInterraterProgress(
  materiaId: string,
  getToken?: TokenGetter,
): Promise<InterraterProgress> {
  const r = await fetch(`/api/v1/interrater/my-progress?materia_id=${materiaId}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export interface InterraterPair {
  rater_a: string
  rater_b: string
  n_episodes: number
  kappa: number | null
  interpretation: string | null
}

export interface InterraterAggregate {
  materia_id: string
  protocol: string
  n_raters: number
  n_episodes_codificados: number
  distribution: Record<string, number>
  pares_humano_humano: InterraterPair[]
  pares_maquina_humano: InterraterPair[]
}

export async function getInterraterAggregate(
  materiaId: string,
  protocol = "ejes",
  getToken?: TokenGetter,
): Promise<InterraterAggregate> {
  const r = await fetch(
    `/api/v1/analytics/interrater/aggregate?materia_id=${materiaId}&protocol=${protocol}`,
    { headers: await authHeaders(getToken) },
  )
  await throwIfNotOk(r)
  return r.json()
}

// ── Export dataset ────────────────────────────────────────────────────

export async function requestCohortExport(
  params: {
    comision_id: string
    period_days?: number
    include_prompts?: boolean
    salt: string
    cohort_alias?: string
  },
  getToken?: TokenGetter,
): Promise<{ job_id: string; status: string }> {
  const r = await fetch("/api/v1/analytics/cohort/export", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(params),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function getExportStatus(
  jobId: string,
  getToken?: TokenGetter,
): Promise<ExportJobStatus> {
  const r = await fetch(`/api/v1/analytics/cohort/export/${jobId}/status`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function downloadExport(jobId: string, getToken?: TokenGetter): Promise<unknown> {
  const r = await fetch(`/api/v1/analytics/cohort/export/${jobId}/download`, {
    headers: await authHeaders(getToken),
  })
  if (r.status === 425) throw new Error("Job aún no terminado")
  await throwIfNotOk(r)
  return r.json()
}

// ── Tareas Prácticas (TPs) ────────────────────────────────────────────

export type TareaEstado = "draft" | "published" | "archived"

export interface TareaPractica {
  id: string
  tenant_id: string
  comision_id: string
  codigo: string
  titulo: string
  enunciado: string // markdown
  fecha_inicio: string | null // ISO 8601
  fecha_fin: string | null
  peso: string // decimal serializado como string
  rubrica: Record<string, unknown> | null
  estado: TareaEstado
  /** Lenguaje de la TP. Todos sus ejercicios de banco deben coincidir: el
   * backend rechaza la mezcla al agregar (422) y al publicar. */
  language?: Language
  version: number
  parent_tarea_id: string | null
  template_id: string | null
  has_drift: boolean
  created_by: string
  created_at: string
  updated_at: string
  // ADR-034 — test cases (nullable — older TPs sin test_cases)
  test_cases?: Array<{
    id: string
    name: string
    type: string
    code: string
    expected: string | null
    is_public: boolean
    weight: number
  }> | null
  // Unidades de trazabilidad — FK nullable a la unidad de la comision (ADR-041)
  unidad_id: string | null
  // El docente decide si el alumno puede pausar/retomar episodios de esta TP.
  permite_pausa: boolean
  // Ejercicios asociados a la TP via tp_ejercicios (banco reusable, ADR-047).
  // Opcional: solo presente en endpoints que populan la relacion (ej. GET /tareas-practicas/{id}?include=ejercicios).
  ejercicios?: Array<{
    id: string
    titulo: string
    enunciado: string
    orden: number
  }> | null
}

export interface TareaPracticaCreate {
  comision_id: string
  codigo: string
  titulo: string
  enunciado: string
  /** Lenguaje de la TP. El backend lo acepta desde siempre
   * (`tarea_practica_service.py:94`) pero este formulario no lo mandaba, asi que
   * TODA TP nacia `python` y agregarle un ejercicio Java devolvia 422 por mezcla:
   * una TP en Java era imposible de crear desde la UI. Detectado el 2026-08-05,
   * el mismo dia que Java empezo a ejecutar en produccion. */
  language?: Language
  fecha_inicio?: string | null
  fecha_fin?: string | null
  peso?: string
  rubrica?: Record<string, unknown> | null
  created_via_ai?: boolean
  template_id?: string | null
  permite_pausa?: boolean
}

export interface TareaPracticaUpdate {
  codigo?: string
  titulo?: string
  enunciado?: string
  fecha_inicio?: string | null
  fecha_fin?: string | null
  peso?: string
  rubrica?: Record<string, unknown> | null
  unidad_id?: string | null
  permite_pausa?: boolean
}

export interface TareaPracticaListResponse {
  data: TareaPractica[]
  meta: { cursor_next: string | null }
}

export interface TareaPracticaVersionRef {
  id: string
  version: number
  estado: TareaEstado
  titulo: string
  created_at: string
  is_current: boolean
}

export async function listTareasPracticas(
  params: {
    comision_id: string
    estado?: TareaEstado
    cursor?: string
    limit?: number
  },
  getToken?: TokenGetter,
): Promise<TareaPracticaListResponse> {
  const qs = new URLSearchParams({ comision_id: params.comision_id })
  if (params.estado) qs.set("estado", params.estado)
  if (params.cursor) qs.set("cursor", params.cursor)
  if (params.limit) qs.set("limit", String(params.limit))
  const r = await fetch(`/api/v1/tareas-practicas?${qs.toString()}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function getTareaPractica(id: string, getToken?: TokenGetter): Promise<TareaPractica> {
  const r = await fetch(`/api/v1/tareas-practicas/${id}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function createTareaPractica(
  body: TareaPracticaCreate,
  getToken?: TokenGetter,
): Promise<TareaPractica> {
  const r = await fetch("/api/v1/tareas-practicas", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function updateTareaPractica(
  id: string,
  patch: TareaPracticaUpdate,
  getToken?: TokenGetter,
): Promise<TareaPractica> {
  const r = await fetch(`/api/v1/tareas-practicas/${id}`, {
    method: "PATCH",
    headers: await authHeaders(getToken),
    body: JSON.stringify(patch),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function deleteTareaPractica(id: string, getToken?: TokenGetter): Promise<void> {
  const r = await fetch(`/api/v1/tareas-practicas/${id}`, {
    method: "DELETE",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
}

export async function publishTareaPractica(
  id: string,
  getToken?: TokenGetter,
): Promise<TareaPractica> {
  const r = await fetch(`/api/v1/tareas-practicas/${id}/publish`, {
    method: "POST",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function archiveTareaPractica(
  id: string,
  getToken?: TokenGetter,
): Promise<TareaPractica> {
  const r = await fetch(`/api/v1/tareas-practicas/${id}/archive`, {
    method: "POST",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function newVersionTareaPractica(
  id: string,
  patch: TareaPracticaUpdate,
  getToken?: TokenGetter,
): Promise<TareaPractica> {
  const r = await fetch(`/api/v1/tareas-practicas/${id}/new-version`, {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(patch),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function listVersionsTareaPractica(
  id: string,
  getToken?: TokenGetter,
): Promise<TareaPracticaVersionRef[]> {
  const r = await fetch(`/api/v1/tareas-practicas/${id}/versions`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export const tareasPracticasApi = {
  list: listTareasPracticas,
  get: getTareaPractica,
  create: createTareaPractica,
  update: updateTareaPractica,
  delete: deleteTareaPractica,
  publish: publishTareaPractica,
  archive: archiveTareaPractica,
  newVersion: newVersionTareaPractica,
  versions: listVersionsTareaPractica,
}

// ── TP Generate con IA (ADR-036) ─────────────────────────────────────

export type DificultadIA = "basica" | "intermedia" | "avanzada"

export interface GenerateTPRequest {
  materia_id: string
  descripcion_nl: string
  num_ejercicios?: number
  dificultad?: DificultadIA
  contexto?: string
  comision_id?: string
  template_id?: string
}

export interface TestCaseIA {
  id?: string
  name?: string
  type?: string
  code?: string
  expected?: string
  is_public?: boolean
  weight?: number
}

export interface EjercicioGenerado {
  titulo: string
  enunciado: string
  inicial_codigo: string
  rubrica: Record<string, unknown>
  test_cases: TestCaseIA[]
}

export interface GenerateTPResponse {
  ejercicios: EjercicioGenerado[]
  prompt_version: string
  model_used: string
  provider_used: string
  tokens_input: number
  tokens_output: number
  rag_chunks_used: number
  rag_chunks_hash: string | null
}

export async function generateTPWithAI(
  body: GenerateTPRequest,
  getToken?: TokenGetter,
): Promise<GenerateTPResponse> {
  const r = await fetch("/api/v1/tareas-practicas/generate", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

// ── Comisiones ────────────────────────────────────────────────────────

export interface Comision {
  id: string
  tenant_id: string
  materia_id: string
  periodo_id: string
  codigo: string
  /**
   * Nombre legible de la comisión (ej. "A-Mañana"). NOT NULL en el
   * backend (`ComisionBase.nombre: str` en
   * `apps/academic-service/src/academic_service/schemas/comision.py`),
   * propagado desde el modelo SQLAlchemy `Comision.nombre` (String(100),
   * nullable=False). El contrato TS estaba en drift (faltaba el campo);
   * el frontend leía `(c as any).nombre` como escape hatch — eliminado.
   */
  nombre: string
  // Materia de la comisión (lo devuelve /comisiones/mis) — para distinguir
  // comisiones de distintas materias en la UI (Prog 1 vs Prog 2).
  materia_nombre?: string | null
  materia_codigo?: string | null
  cupo_maximo: number
  /**
   * Código con el que los alumnos se inscriben. El backend lo manda solo a
   * quien es staff de ESTA comisión (o supervisión); para el resto viene `null`.
   */
  invite_code?: string | null
  horario: Record<string, unknown>
  ai_budget_monthly_usd: string
  curso_config_hash: string | null
  created_at: string
  deleted_at: string | null
}

/**
 * Devuelve las comisiones donde el user actual tiene un rol activo
 * (docente, jtp, ayudante…) según `usuarios_comision`. Backend:
 * `GET /api/v1/comisiones/mis`.
 *
 * Respuesta: la API académica usa `{data, meta}`; lo normalizamos al
 * shape `{items, next_cursor}` que ya consumen el resto de los selectors
 * del web-teacher (materiales, TPs).
 */
export async function listMyComisiones(
  getToken?: TokenGetter,
): Promise<{ items: Comision[]; next_cursor: string | null }> {
  const r = await fetch("/api/v1/comisiones/mis", {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  const body = (await r.json()) as {
    data: Comision[]
    meta: { cursor_next: string | null }
  }
  return { items: body.data, next_cursor: body.meta.cursor_next }
}

/**
 * TODAS las comisiones de una materia en el tenant (no solo las del docente
 * actual). Backend: `GET /api/v1/comisiones?materia_id=` (permiso comision:read,
 * tenant-scoped por RLS). Se usa para el scope global de materia de la
 * codificación inter-jueces: todos los codificadores resuelven la materia al
 * MISMO conjunto de comisiones.
 */
export async function listComisionesByMateria(
  materiaId: string,
  getToken?: TokenGetter,
): Promise<Comision[]> {
  const r = await fetch(`/api/v1/comisiones?materia_id=${materiaId}&limit=200`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  const body = (await r.json()) as { data: Comision[]; meta: { cursor_next: string | null } }
  return body.data
}

/**
 * Reemplaza el código de invitación de la comisión por uno nuevo; el anterior
 * deja de servir. Backend: `POST /api/v1/comisiones/{id}/invite-code/rotate`
 * (staff de esa comisión o supervisión). Devuelve la comisión con el código
 * nuevo.
 */
export async function rotarCodigoDeInvitacion(
  comisionId: string,
  getToken?: TokenGetter,
): Promise<Comision> {
  const r = await fetch(`/api/v1/comisiones/${comisionId}/invite-code/rotate`, {
    method: "POST",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return (await r.json()) as Comision
}

export const comisionesApi = {
  listMine: listMyComisiones,
  listByMateria: listComisionesByMateria,
  rotarCodigo: rotarCodigoDeInvitacion,
}

// ── Tareas Prácticas Templates (ADR-016) ──────────────────────────────

/**
 * Plantilla canonica de TP a nivel (materia, periodo). La catedra edita
 * aca; el servicio fan-out-ea `TareaPractica` (instancia) en cada comision
 * que comparte (materia, periodo). Cada instancia tiene su `problema_id`
 * estable para la cadena CTR; el template solo provee la fuente de
 * enunciado/rubrica/peso.
 */
/**
 * Plantilla = brief pedagógico (consigna + meta). NO es una copia del TP.
 * Sirve como prompt para que el docente o la IA generen el TP en cada
 * comisión. Sin fan-out automático (refactor 2026-05-12).
 */
export interface TareaPracticaTemplate {
  id: string
  tenant_id: string
  materia_id: string
  periodo_id: string
  codigo: string
  titulo: string
  consigna: string // directiva pedagógica: qué debe cubrir el TP
  peso: string // decimal serializado como string
  estado: TareaEstado
  version: number
  parent_template_id: string | null
  created_by: string
  created_at: string
  deleted_at: string | null
}

export interface TareaPracticaTemplateCreate {
  materia_id: string
  periodo_id: string
  codigo: string
  titulo: string
  consigna: string
  peso?: string
}

/**
 * Update parcial. `materia_id`, `periodo_id`, `codigo` y `version` son
 * inmutables (se versiona via new-version, no se re-ancla). `estado`
 * muta solo via publish/archive endpoints dedicados.
 */
export interface TareaPracticaTemplateUpdate {
  titulo?: string
  consigna?: string
  peso?: string
}

export interface TareaPracticaTemplateVersionRef {
  id: string
  version: number
  estado: TareaEstado
  created_at: string
  is_current: boolean
}

export interface TareaPracticaTemplateNewVersionBody {
  patch: TareaPracticaTemplateUpdate
}

export interface TareaPracticaTemplatePrompt {
  template_id: string
  codigo: string
  titulo: string
  prompt: string
}

export async function listTareasPracticasTemplates(
  params: {
    materia_id?: string
    periodo_id?: string
    estado?: TareaEstado
  },
  getToken?: TokenGetter,
): Promise<TareaPracticaTemplate[]> {
  const qs = new URLSearchParams()
  if (params.materia_id) qs.set("materia_id", params.materia_id)
  if (params.periodo_id) qs.set("periodo_id", params.periodo_id)
  if (params.estado) qs.set("estado", params.estado)
  const suffix = qs.toString() ? `?${qs.toString()}` : ""
  const r = await fetch(`/api/v1/tareas-practicas-templates${suffix}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function getTareaPracticaTemplate(
  id: string,
  getToken?: TokenGetter,
): Promise<TareaPracticaTemplate> {
  const r = await fetch(`/api/v1/tareas-practicas-templates/${id}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function createTareaPracticaTemplate(
  body: TareaPracticaTemplateCreate,
  getToken?: TokenGetter,
): Promise<TareaPracticaTemplate> {
  const r = await fetch("/api/v1/tareas-practicas-templates", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function updateTareaPracticaTemplate(
  id: string,
  patch: TareaPracticaTemplateUpdate,
  getToken?: TokenGetter,
): Promise<TareaPracticaTemplate> {
  const r = await fetch(`/api/v1/tareas-practicas-templates/${id}`, {
    method: "PATCH",
    headers: await authHeaders(getToken),
    body: JSON.stringify(patch),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function deleteTareaPracticaTemplate(
  id: string,
  getToken?: TokenGetter,
): Promise<void> {
  const r = await fetch(`/api/v1/tareas-practicas-templates/${id}`, {
    method: "DELETE",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
}

export async function publishTareaPracticaTemplate(
  id: string,
  getToken?: TokenGetter,
): Promise<TareaPracticaTemplate> {
  const r = await fetch(`/api/v1/tareas-practicas-templates/${id}/publish`, {
    method: "POST",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function archiveTareaPracticaTemplate(
  id: string,
  getToken?: TokenGetter,
): Promise<TareaPracticaTemplate> {
  const r = await fetch(`/api/v1/tareas-practicas-templates/${id}/archive`, {
    method: "POST",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function newVersionTareaPracticaTemplate(
  id: string,
  body: TareaPracticaTemplateNewVersionBody,
  getToken?: TokenGetter,
): Promise<TareaPracticaTemplate> {
  const r = await fetch(`/api/v1/tareas-practicas-templates/${id}/new-version`, {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function getTareaPracticaTemplateInstances(
  id: string,
  getToken?: TokenGetter,
): Promise<TareaPractica[]> {
  const r = await fetch(`/api/v1/tareas-practicas-templates/${id}/instances`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function listVersionsTareaPracticaTemplate(
  id: string,
  getToken?: TokenGetter,
): Promise<TareaPracticaTemplateVersionRef[]> {
  const r = await fetch(`/api/v1/tareas-practicas-templates/${id}/versions`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function exportPromptTareaPracticaTemplate(
  id: string,
  getToken?: TokenGetter,
): Promise<TareaPracticaTemplatePrompt> {
  const r = await fetch(`/api/v1/tareas-practicas-templates/${id}/prompt`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export const tareasPracticasTemplatesApi = {
  list: listTareasPracticasTemplates,
  get: getTareaPracticaTemplate,
  create: createTareaPracticaTemplate,
  update: updateTareaPracticaTemplate,
  delete: deleteTareaPracticaTemplate,
  publish: publishTareaPracticaTemplate,
  archive: archiveTareaPracticaTemplate,
  newVersion: newVersionTareaPracticaTemplate,
  instances: getTareaPracticaTemplateInstances,
  versions: listVersionsTareaPracticaTemplate,
  exportPrompt: exportPromptTareaPracticaTemplate,
}

// ── Catalogo academico (para el selector cascada Univ → ... → Periodo) ─

export interface Universidad {
  id: string
  nombre: string
  codigo: string
  dominio_email: string | null
  keycloak_realm: string
  created_at: string
  deleted_at: string | null
}

export interface Facultad {
  id: string
  tenant_id: string
  universidad_id: string
  nombre: string
  codigo: string
  decano_user_id: string | null
  created_at: string
  deleted_at: string | null
}

export interface Carrera {
  id: string
  tenant_id: string
  universidad_id: string
  facultad_id: string
  nombre: string
  codigo: string
  duracion_semestres: number
  modalidad: "presencial" | "virtual" | "hibrida"
  director_user_id: string | null
  created_at: string
  deleted_at: string | null
}

export interface Plan {
  id: string
  tenant_id: string
  carrera_id: string
  version: string
  año_inicio: number
  ordenanza: string | null
  vigente: boolean
  created_at: string
  deleted_at: string | null
}

export interface Materia {
  id: string
  tenant_id: string
  plan_id: string
  nombre: string
  codigo: string
  horas_totales: number
  cuatrimestre_sugerido: number
  objetivos: string | null
  correlativas_cursar: string[]
  correlativas_rendir: string[]
  created_at: string
  deleted_at: string | null
}

export interface Periodo {
  id: string
  tenant_id: string
  codigo: string
  nombre: string
  fecha_inicio: string
  fecha_fin: string
  estado: "abierto" | "cerrado"
  created_at: string
}

interface ListMetaDto {
  cursor_next: string | null
}
interface ListDto<T> {
  data: T[]
  meta: ListMetaDto
}

async function fetchList<T>(path: string, getToken?: TokenGetter): Promise<T[]> {
  const r = await fetch(path, { headers: await authHeaders(getToken) })
  await throwIfNotOk(r)
  const body = (await r.json()) as ListDto<T>
  return body.data
}

export async function listUniversidades(getToken?: TokenGetter): Promise<Universidad[]> {
  return fetchList<Universidad>("/api/v1/universidades?limit=200", getToken)
}

export async function listFacultades(
  universidadId: string,
  getToken?: TokenGetter,
): Promise<Facultad[]> {
  return fetchList<Facultad>(
    `/api/v1/facultades?universidad_id=${universidadId}&limit=200`,
    getToken,
  )
}

export async function listCarreras(facultadId: string, getToken?: TokenGetter): Promise<Carrera[]> {
  return fetchList<Carrera>(`/api/v1/carreras?facultad_id=${facultadId}&limit=200`, getToken)
}

export async function listPlanes(carreraId: string, getToken?: TokenGetter): Promise<Plan[]> {
  return fetchList<Plan>(`/api/v1/planes?carrera_id=${carreraId}&limit=200`, getToken)
}

export async function listMaterias(planId: string, getToken?: TokenGetter): Promise<Materia[]> {
  const materias = await fetchList<Materia>(
    `/api/v1/materias?plan_id=${planId}&limit=200`,
    getToken,
  )
  // Orden pedagógico para todos los dropdowns/listas del panel docente:
  // por cuatrimestre y luego por código (antes salían mezcladas).
  return materias.sort(
    (a, b) => a.cuatrimestre_sugerido - b.cuatrimestre_sugerido || a.codigo.localeCompare(b.codigo),
  )
}

export async function listPeriodos(getToken?: TokenGetter): Promise<Periodo[]> {
  return fetchList<Periodo>("/api/v1/periodos?limit=200", getToken)
}

export const catalogoApi = {
  universidades: listUniversidades,
  facultades: listFacultades,
  carreras: listCarreras,
  planes: listPlanes,
  materias: listMaterias,
  periodos: listPeriodos,
}

// ── Unidades de Trazabilidad ──────────────────────────────────────────

export interface Unidad {
  id: string
  tenant_id: string
  comision_id: string
  nombre: string
  orden: number
  descripcion: string | null
  /** HU-033: introduccion del campus en HTML (se muestra en `HtmlAislado`). */
  introduccion_html?: string | null
  /** HU-033: fecha sin hora ("2027-03-09"); null = abierta. No pasarla por `new Date`. */
  fecha_apertura?: string | null
  /** HU-085: «¿Estás listo para el TP?», lo que el alumno declara saber antes
   * del TP. Null o vacia = sin declaracion (los TP se habilitan como siempre). */
  declaraciones?: string[] | null
  created_by: string
  created_at: string
  updated_at: string
}

export interface UnidadCreate {
  comision_id: string
  nombre: string
  orden: number
  descripcion?: string | null
}

export interface UnidadUpdate {
  nombre?: string
  descripcion?: string | null
  orden?: number
  introduccion_html?: string | null
  fecha_apertura?: string | null
  /** HU-085: `[]` = sin declaracion. */
  declaraciones?: string[]
}

export interface UnidadReorderItem {
  id: string
  orden: number
}

export interface UnidadListResponse {
  data: Unidad[]
  meta: { cursor_next: string | null }
}

export async function listUnidades(comisionId: string, getToken?: TokenGetter): Promise<Unidad[]> {
  const r = await fetch(`/api/v1/unidades?comision_id=${comisionId}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  const body = (await r.json()) as UnidadListResponse
  return body.data
}

export async function createUnidad(body: UnidadCreate, getToken?: TokenGetter): Promise<Unidad> {
  const r = await fetch("/api/v1/unidades", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function updateUnidad(
  id: string,
  patch: UnidadUpdate,
  getToken?: TokenGetter,
): Promise<Unidad> {
  const r = await fetch(`/api/v1/unidades/${id}`, {
    method: "PATCH",
    headers: await authHeaders(getToken),
    body: JSON.stringify(patch),
  })
  await throwIfNotOk(r)
  return r.json()
}

/** HU-085: un alumno que ya confirmo «¿Estás listo para el TP?». */
export interface DeclaracionAlumno {
  student_pseudonym: string
  declarada_at: string
}

/** HU-085: quienes declararon en la unidad (solo staff de la comision). */
export async function listDeclaracionesUnidad(
  unidadId: string,
  getToken?: TokenGetter,
): Promise<DeclaracionAlumno[]> {
  const r = await fetch(`/api/v1/unidades/${unidadId}/declaraciones`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  const body = (await r.json()) as { data: DeclaracionAlumno[] }
  return body.data
}

export async function deleteUnidad(id: string, getToken?: TokenGetter): Promise<void> {
  const r = await fetch(`/api/v1/unidades/${id}`, {
    method: "DELETE",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
}

export async function reorderUnidades(
  comisionId: string,
  order: UnidadReorderItem[],
  getToken?: TokenGetter,
): Promise<Unidad[]> {
  const r = await fetch("/api/v1/unidades/reorder", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify({ comision_id: comisionId, items: order }),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function assignTPToUnidad(
  tpId: string,
  unidadId: string | null,
  getToken?: TokenGetter,
): Promise<TareaPractica> {
  const r = await fetch(`/api/v1/tareas-practicas/${tpId}`, {
    method: "PATCH",
    headers: await authHeaders(getToken),
    body: JSON.stringify({ unidad_id: unidadId }),
  })
  await throwIfNotOk(r)
  return r.json()
}

export const unidadesApi = {
  list: listUnidades,
  create: createUnidad,
  update: updateUnidad,
  delete: deleteUnidad,
  reorder: reorderUnidades,
  assignTP: assignTPToUnidad,
}

// ── Campus del curso (HU-033) ─────────────────────────────────────────

export interface Bienvenida {
  html: string | null
}

export async function getBienvenida(
  comisionId: string,
  getToken?: TokenGetter,
): Promise<Bienvenida> {
  const r = await fetch(`/api/v1/comisiones/${comisionId}/bienvenida`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function putBienvenida(
  comisionId: string,
  html: string | null,
  getToken?: TokenGetter,
): Promise<Bienvenida> {
  const r = await fetch(`/api/v1/comisiones/${comisionId}/bienvenida`, {
    method: "PUT",
    headers: await authHeaders(getToken),
    body: JSON.stringify({ html }),
  })
  await throwIfNotOk(r)
  return r.json()
}

// ── Plantillas de campus (HU-036) ─────────────────────────────────────

export interface PlantillaCampus {
  id: string
  nombre: string
  materia_id: string
  created_at: string
}

export interface AplicacionPlantilla {
  unidades_creadas: number
  unidades_omitidas: string[]
  tps_creados: number
  bienvenida_aplicada: boolean
  /** Codigos de TP que no se crearon porque ya existian en la comision. */
  tps_omitidos?: string[]
}

/** Plantillas de la materia de la comision (requiere ser staff de ella). */
export async function listPlantillasCampus(
  comisionId: string,
  getToken?: TokenGetter,
): Promise<PlantillaCampus[]> {
  return fetchList<PlantillaCampus>(
    `/api/v1/plantillas-campus?comision_id=${encodeURIComponent(comisionId)}`,
    getToken,
  )
}

/** Guarda el campus de la comision como plantilla de su materia. */
export async function guardarPlantillaCampus(
  comisionId: string,
  nombre: string,
  getToken?: TokenGetter,
): Promise<PlantillaCampus> {
  const r = await fetch("/api/v1/plantillas-campus", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify({ comision_id: comisionId, nombre }),
  })
  await throwIfNotOk(r)
  return r.json()
}

/** Aplica la plantilla a la comision: no pisa lo existente, TPs en borrador. */
export async function aplicarPlantillaCampus(
  plantillaId: string,
  comisionId: string,
  getToken?: TokenGetter,
): Promise<AplicacionPlantilla> {
  const r = await fetch(`/api/v1/plantillas-campus/${plantillaId}/aplicar`, {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify({ comision_id: comisionId }),
  })
  await throwIfNotOk(r)
  return r.json()
}

// ── ADR-020: Distribución N1-N4 por episodio ─────────────────────────

export type NLevel = "N1" | "N2" | "N3" | "N4" | "meta"

export interface NLevelDistribution {
  episode_id: string
  labeler_version: string
  distribution_seconds: Record<NLevel, number>
  distribution_ratio: Record<NLevel, number>
  total_events_per_level: Record<NLevel, number>
  /**
   * HU-072: frases del alumno que expresan desanimo o ganas de abandonar, tal
   * cual las escribio (`platform_ops.senales_de_desanimo`). Senal para
   * acompanar, no parte del veredicto. Ausente = sin citas.
   */
  desanimo?: string[]
}

export async function getEpisodeNLevelDistribution(
  episodeId: string,
  getToken?: TokenGetter,
): Promise<NLevelDistribution> {
  const r = await fetch(`/api/v1/analytics/episode/${episodeId}/n-level-distribution`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

// ── Clasificación de apropiación del episodio (output del árbol N4) ──
// AppropriationLabel ya esta declarado en la cabecera del archivo (linea 8).

// Subgrupo de apropiacion (capa diagnostica fina sobre el eje oficial).
// Lo calcula el classifier y lo guarda en features['subgrupo'].
export interface Subgrupo {
  key: string
  label: string
  eje: string
  dimensiones: {
    autonomia: number
    experimentacion: number
    persistencia: number
    foco: number
  }
  accion_docente: string
}

// Veredicto del juez LLM del eje fino (features['regimen_llm']). YA NO es modo
// sombra: gobierna la etiqueta oficial `appropriation` del episodio. Lo produce
// regimen_llm.py.
//
// B2a (Tabla 3.11 + Tabla B.2): las CUATRO dimensiones son trivaluadas.
// `presente` acepta el booleano legado (clasificaciones persistidas antes de
// esta change) ADEMAS del string nuevo, porque el backend re-parsea y expone
// ambas formas segun cuando se clasifico el episodio — el frontend tiene que
// poder leer las dos.
export type RegimenLLMValorDimension = "presente" | "ausente" | "no_evaluable" | boolean
export interface RegimenLLMDimension {
  presente: RegimenLLMValorDimension
  evidencia: string
}
export interface RegimenLLMRaw {
  verbalizacion: RegimenLLMDimension
  verificacion: RegimenLLMDimension
  justificacion: RegimenLLMDimension
  // Misma forma que las otras tres (D4 corregida) — ya no `{ oraculo: boolean }`.
  autonomia: RegimenLLMDimension
  regimen: "REFLEXIVA" | "SUPERFICIAL"
  confianza: number
  justificacion_global: string
}
// Jueces v2 (HU-001, codebook MTAC v1) y v3 (HU-005, codebook MTAC v2):
// OTRA forma de `raw`, normalizada en el backend por
// `regimen_llm.py::normalizar_regimen_llm_persistido` segun `juez_version`.
// Cada dimension trae `valor`, `localizador` y la `cita` textual del alumno;
// la autonomia (D4) tiene cuatro valores propios. El v3 suma la marca de
// frontera. La vista no lee estas formas directo: pasa por
// `utils/lecturaJuez.ts`, que unifica v1/v2/v3 en lo que se dibuja.
export interface RegimenLLMDimensionMTAC<V extends string> {
  valor: V
  localizador: string
  cita: string
}
export type RegimenMTAC = "REFLEXIVA" | "SUPERFICIAL" | "PASIVA" | "EVIDENCIA_INSUFICIENTE"
export interface RegimenLLMRawMTAC {
  d1_verbalizacion: RegimenLLMDimensionMTAC<"presente" | "ausente" | "no_evaluable">
  d2_verificacion: RegimenLLMDimensionMTAC<"presente" | "ausente" | "no_evaluable">
  d3_justificacion: RegimenLLMDimensionMTAC<"presente" | "ausente" | "no_evaluable">
  d4_autonomia: RegimenLLMDimensionMTAC<
    "interlocutor" | "oraculo" | "transferencia" | "no_evaluable"
  >
  regimen: RegimenMTAC
  confianza: number
  justificacion_global: string
  // Solo v3.
  es_frontera?: boolean
  frontera_entre?: RegimenMTAC[]
}

export interface RegimenLLM {
  estado:
    | "ok"
    | "inconsistente"
    | "baja_confianza"
    | "error_parseo"
    | "abstencion_traza_insuficiente"
    // Solo jueces v2/v3 (`juez_v2.py`).
    | "derivado_evidencia_insuficiente"
    | "salida_invalida"
    | "proveedor_no_disponible"
  regimen: RegimenMTAC | null
  confianza: number | null
  raw: RegimenLLMRaw | RegimenLLMRawMTAC | null
  razon: string
  model_used: string
  prompt_version: string
  // Ausente en los veredictos del juez v1.
  juez_version?: "v2" | "v3"
}

export interface EpisodeClassification {
  episode_id: string
  comision_id: string
  classifier_config_hash: string
  appropriation: AppropriationLabel
  appropriation_reason: string
  ct_summary: number | null
  ccd_mean: number | null
  ccd_orphan_ratio: number | null
  cii_stability: number | null
  cii_evolution: number | null
  is_current: boolean
  subgrupo: Subgrupo | null
  regimen_llm: RegimenLLM | null
  // Ver `TrajectoryPoint.pasiva_por_sobreuso` (HU-007). Ausente = false.
  pasiva_por_sobreuso?: boolean
  // HU-068: el juez no decidio y nadie lo reviso (`platform_ops.sin_veredicto`).
  // `appropriation` es entonces la etiqueta del proxy conductual. Ausente = false.
  sin_veredicto?: boolean
  needs_review_reason?: string | null
}

export async function getEpisodeClassification(
  episodeId: string,
  getToken?: TokenGetter,
): Promise<EpisodeClassification | null> {
  const r = await fetch(`/api/v1/classifications/${episodeId}`, {
    headers: await authHeaders(getToken),
  })
  if (r.status === 404) return null
  await throwIfNotOk(r)
  return r.json()
}

// ── B3+B5: cola de revisión humana (tarea 5.3/5.4) ────────────────────
//
// `ReviewQueueItemOut` NO trae cantidad de eventos ni transcripción del
// episodio — esos viven en `ctr_store` y el classifier-service no hace joins
// cross-base (CLAUDE.md). El docente ve ese detalle desde la vista de
// episodio existente (`/episode-n-level`), no acá.
export interface ReviewQueueItem {
  episode_id: string
  comision_id: string
  classification_id: number
  appropriation: AppropriationLabel
  needs_review_reason: string | null
  estado_juez: string | null
  /** HU-068: cuando se clasifico (ISO). Ausente en backends anteriores. */
  classified_at?: string | null
}

export interface ReviewQueueOut {
  n: number
  items: ReviewQueueItem[]
}

export async function getReviewQueue(
  comisionId: string | undefined,
  getToken?: TokenGetter,
): Promise<ReviewQueueOut> {
  const qs = comisionId ? `?comision_id=${comisionId}` : ""
  const r = await fetch(`/api/v1/classifications/review-queue${qs}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

/**
 * HU-068: quien, que y cuando de cada episodio de la cola de revision
 * (`GET /api/v1/analytics/cohort/{comision_id}/episodes/resumen`). Solo trae
 * episodios de esa comision; un id ajeno no vuelve.
 */
export interface EpisodeResumen {
  episode_id: string
  student_pseudonym: string
  tarea_titulo: string | null
  ejercicio_titulo: string | null
  opened_at: string | null
}

export async function getEpisodesResumen(
  comisionId: string,
  episodeIds: string[],
  getToken?: TokenGetter,
): Promise<EpisodeResumen[]> {
  if (episodeIds.length === 0) return []
  const qs = `?episode_ids=${encodeURIComponent(episodeIds.join(","))}`
  const r = await fetch(`/api/v1/analytics/cohort/${comisionId}/episodes/resumen${qs}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  const body = (await r.json()) as { items?: EpisodeResumen[] }
  return Array.isArray(body?.items) ? body.items : []
}

export interface ReviewIn {
  verdict: string
  reason: string
}

export interface ReviewOut {
  review_id: number
  episode_id: string
  previous_classification_id: number
  new_classification_id: number
  verdict: string
}

// Errores de dominio (400 verdict invalido, 409 conflicto) llegan por
// `throwIfNotOk` como `Error & { status, detail }` — `detail` es un string en
// el 400 y `{ message, retryable }` en el 409 (routes/review.py). El caller
// (RevisionColaView) distingue por `status`/`detail`, no esta funcion.
export async function submitReview(
  episodeId: string,
  body: ReviewIn,
  getToken?: TokenGetter,
): Promise<ReviewOut> {
  const r = await fetch(`/api/v1/classifications/${episodeId}/review`, {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

// ── ADR-018: CII evolution longitudinal por estudiante ───────────────

export interface CIIEvolutionTemplate {
  template_id: string
  n_episodes: number
  scores_ordinal: number[]
  slope: number | null
  insufficient_data: boolean
}

export interface CIIEvolutionUnidad {
  unidad_id: string
  unidad_nombre: string
  n_episodes: number
  scores_ordinal: number[]
  slope: number | null
  insufficient_data: boolean
}

export interface CIIEvolutionLongitudinal {
  student_pseudonym: string
  comision_id: string
  n_groups_evaluated: number
  n_groups_insufficient: number
  n_episodes_total: number
  evolution_per_template: CIIEvolutionTemplate[]
  evolution_per_unidad: CIIEvolutionUnidad[]
  mean_slope: number | null
  sufficient_data: boolean
  labeler_version: string
}

export async function getStudentCIIEvolution(
  studentPseudonym: string,
  comisionId: string,
  getToken?: TokenGetter,
): Promise<CIIEvolutionLongitudinal> {
  const r = await fetch(
    `/api/v1/analytics/student/${studentPseudonym}/cii-evolution-longitudinal?comision_id=${comisionId}`,
    { headers: await authHeaders(getToken) },
  )
  await throwIfNotOk(r)
  return r.json()
}

// ── ADR-019: Eventos adversos por cohorte ─────────────────────────────

export interface AdversarialRecentEvent {
  episode_id: string
  student_pseudonym: string
  ts: string
  category: string
  severity: number
  pattern_id: string
  matched_text: string
}

export interface AdversarialTopStudent {
  student_pseudonym: string
  n_events: number
}

export interface CohortAdversarialEvents {
  comision_id: string
  n_events_total: number
  counts_by_category: Record<string, number>
  counts_by_severity: Record<string, number>
  counts_by_student: Record<string, number>
  top_students_by_n_events: AdversarialTopStudent[]
  recent_events: AdversarialRecentEvent[]
}

export async function getCohortAdversarialEvents(
  comisionId: string,
  getToken?: TokenGetter,
): Promise<CohortAdversarialEvents> {
  const r = await fetch(`/api/v1/analytics/cohort/${comisionId}/adversarial-events`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

// ── Integridad del episodio (foco + clipboard) ────────────────────────

export type IntegrityEventType =
  | "pestana_perdida"
  | "pestana_recuperada"
  | "copia_intentada"
  | "pega_intentada"

export interface IntegrityRecentEvent {
  episode_id: string
  student_pseudonym: string
  ts: string
  event_type: IntegrityEventType
  // Shape específico por event_type — el componente formatea según el tipo.
  payload: {
    trigger?: "visibilitychange" | "blur"
    tiempo_fuera_segundos?: number
    seleccion_chars?: number
    contenido_longitud?: number
    contenido_preview?: string
    metodo?: "shortcut" | "menu_contextual" | "drag_drop"
  }
}

export interface IntegrityTopStudent {
  student_pseudonym: string
  n_events: number
}

export interface CohortIntegrityEvents {
  comision_id: string
  n_events_total: number
  counts_by_type: Record<string, number>
  counts_by_student: Record<string, number>
  top_students_by_n_events: IntegrityTopStudent[]
  recent_events: IntegrityRecentEvent[]
}

export async function getCohortIntegrityEvents(
  comisionId: string,
  getToken?: TokenGetter,
): Promise<CohortIntegrityEvents> {
  const r = await fetch(`/api/v1/analytics/cohort/${comisionId}/integrity-events`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

// ── ADR-022: drill-down navegacional + cuartiles + alertas ────────────

export interface StudentEpisode {
  episode_id: string
  problema_id: string
  /** "closed" | "paused" — paused = abandonado y retomable por el alumno (ADR-055). */
  estado: string
  tarea_codigo: string | null
  tarea_titulo: string | null
  template_id: string | null
  unidad_id: string | null
  unidad_nombre: string | null
  opened_at: string | null
  closed_at: string | null
  events_count: number
  appropriation: AppropriationLabel | null
  // Ver `TrajectoryPoint.subgrupo_key` y `TrajectoryPoint.pasiva_por_sobreuso`.
  subgrupo_key?: string | null
  pasiva_por_sobreuso?: boolean
  classified_at: string | null
  /** HU-068: ejercicio del episodio (`Episode.meta`), o null en TPs sin ejercicios. */
  ejercicio_id?: string | null
  /**
   * HU-068: el juez no decidio y ningun docente lo reviso (`platform_ops.sin_veredicto`).
   * La etiqueta es la del proxy conductual: se muestra «sin veredicto». Ausente = false.
   */
  sin_veredicto?: boolean
  /** HU-072: citas de desanimo del alumno en el episodio. Ausente = sin citas. */
  desanimo?: string[]
}

export interface StudentEpisodesPayload {
  student_pseudonym: string
  comision_id: string
  n_episodes: number
  episodes: StudentEpisode[]
}

export async function getStudentEpisodes(
  studentPseudonym: string,
  comisionId: string,
  getToken?: TokenGetter,
): Promise<StudentEpisodesPayload> {
  const r = await fetch(
    `/api/v1/analytics/student/${studentPseudonym}/episodes?comision_id=${comisionId}`,
    { headers: await authHeaders(getToken) },
  )
  await throwIfNotOk(r)
  return r.json()
}

export interface CohortCIIQuartiles {
  comision_id: string
  labeler_version: string
  min_students_for_quartiles: number
  n_students_evaluated: number
  insufficient_data: boolean
  q1: number | null
  median: number | null
  q3: number | null
  min: number | null
  max: number | null
  mean: number | null
  stdev: number | null
}

export async function getCohortCIIQuartiles(
  comisionId: string,
  getToken?: TokenGetter,
): Promise<CohortCIIQuartiles> {
  const r = await fetch(`/api/v1/analytics/cohort/${comisionId}/cii-quartiles`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export interface CohortAlertsSummaryCounts {
  regresion_vs_cohorte: number
  bottom_quartile: number
  slope_negativo_significativo: number
  students_with_any_alert: number
}

export interface CohortAlertsSummary {
  comision_id: string
  n_students_evaluated: number
  min_students_threshold: number
  insufficient_data: boolean
  alerts_summary: CohortAlertsSummaryCounts | null
  labeler_version: string
}

/**
 * GET /api/v1/analytics/cohort/{id}/alerts-summary (ADR-022).
 *
 * Agregación a nivel cohorte de las 3 alertas pedagógicas (regresion_vs_cohorte,
 * bottom_quartile, slope_negativo_significativo). Privacy gate k-anonymity:
 * `insufficient_data=true` + `alerts_summary=null` cuando N<5 estudiantes
 * tienen mean_slope computable.
 *
 * Consumido por HomeView (KPI "alertas" del card de cohorte) — cierra el TODO
 * histórico (auditoría 2026-05-17).
 */
export async function getCohortAlertsSummary(
  comisionId: string,
  periodoId?: string,
  getToken?: TokenGetter,
): Promise<CohortAlertsSummary> {
  const qs = periodoId ? `?periodo_id=${periodoId}` : ""
  const r = await fetch(`/api/v1/analytics/cohort/${comisionId}/alerts-summary${qs}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export interface StudentAlert {
  code: string
  severity: "low" | "medium" | "high"
  title: string
  detail: string
  threshold_used: string
  z_score: number | null
}

export interface StudentAlertsPayload {
  student_pseudonym: string
  comision_id: string
  labeler_version: string
  student_slope: number | null
  cohort_stats: CohortCIIQuartiles
  quartile: "Q1" | "Q2" | "Q3" | "Q4" | null
  alerts: StudentAlert[]
  n_alerts: number
  highest_severity: "low" | "medium" | "high" | null
}

export async function getStudentAlerts(
  studentPseudonym: string,
  comisionId: string,
  getToken?: TokenGetter,
): Promise<StudentAlertsPayload> {
  const r = await fetch(
    `/api/v1/analytics/student/${studentPseudonym}/alerts?comision_id=${comisionId}`,
    { headers: await authHeaders(getToken) },
  )
  await throwIfNotOk(r)
  return r.json()
}

// ── Audit / CTR episodes (read-only para docentes) ──────────────────
// Bloque "Unidades de Trazabilidad" duplicado eliminado (vivía aquí y en línea 922).
// Las definiciones canónicas viven en el primer bloque; ambas eran idénticas
// salvo `UnidadListResponse` (export vs sin export — el primer bloque exporta).

export interface CTREvent {
  event_type: string
  seq: number
  payload: Record<string, unknown>
  ts: string
}

export interface EpisodeWithEvents {
  id: string
  estado: string
  events: CTREvent[]
}

export async function getEpisodeEvents(
  episodeId: string,
  getToken?: TokenGetter,
): Promise<EpisodeWithEvents> {
  const r = await fetch(`/api/v1/audit/episodes/${episodeId}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

/** Rango de `seq` que falta y que la ingesta dejo registrado al descartar un evento. */
export interface HuecoRegistrado {
  seq_desde: number
  seq_hasta: number
  dead_letter_id: number
  event_uuid: string
  seq_del_evento: number
  causa: string
  descartado_en: string
}

export type EstadoCadena = "integra" | "con_huecos_registrados" | "invalida"

/**
 * Resultado de POST /api/v1/audit/episodes/{id}/verify (ctr-service
 * `ChainVerificationResult`). `failing_seq` apunta al primer evento donde la
 * cadena de hashes no coincide.
 */
export interface ChainVerificationResult {
  episode_id: string
  valid: boolean
  events_count: number
  failing_seq: number | null
  integrity_compromised: boolean
  message: string
  // Opcionales: un ctr-service anterior no los devuelve.
  estado_cadena?: EstadoCadena
  seqs_faltantes?: number
  huecos_registrados?: HuecoRegistrado[]
  seqs_sin_registro?: number[]
}

/**
 * Estado de la cadena que muestran las pantallas. Manda `estado_cadena`; sin
 * ese campo (servicio anterior) se decide por `valid`, como antes.
 */
export function estadoDeCadena(r: ChainVerificationResult): EstadoCadena {
  if (r.estado_cadena) return r.estado_cadena
  return r.valid ? "integra" : "invalida"
}

/** Recomputa la cadena criptografica del episodio. Es POST: no sirve como link. */
export async function verifyEpisode(
  episodeId: string,
  getToken?: TokenGetter,
): Promise<ChainVerificationResult> {
  const r = await fetch(`/api/v1/audit/episodes/${encodeURIComponent(episodeId)}/verify`, {
    method: "POST",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export function extractFinalCode(events: CTREvent[]): string | null {
  const codeEvents = events.filter((e) => e.event_type === "edicion_codigo")
  if (codeEvents.length === 0) return null
  const last = codeEvents[codeEvents.length - 1]
  return (last?.payload?.snapshot as string) ?? null
}

// ── Entregas y Calificaciones (tp-entregas-correccion) ────────────────

export type EntregaEstado = "draft" | "submitted" | "graded" | "returned"

export interface EjercicioEstado {
  orden: number
  completado: boolean
  /** El docente pidio corregir este ejercicio ("Pedir correccion"). */
  reabierto_por_docente?: boolean
  episode_id: string | null
  // ADR-047: identidad permanente del ejercicio reusable. Nullable en
  // entregas legacy (pre-refactor) — el match cae al `orden` como fallback.
  ejercicio_id: string | null
  // Backend serializa `completed_at` (no `completado_at` — el contrato TS
  // estaba en drift; ver evaluation-service/schemas/entrega.py EjercicioEstadoSchema).
  completed_at: string | null
  // HU-063: pruebas públicas que pasaron en el último Probar antes de cerrar.
  // Ausentes o null en entregas viejas y en cierres sin haber probado.
  pruebas_pasadas?: number | null
  pruebas_total?: number | null
  // ADR-066: lo que dio correr el código entregado en el servidor. Lo escribe
  // solo el servidor; ausente en entregas anteriores.
  verificacion_servidor?: VerificacionServidor | null
  // Calculados por la API al leer: de dónde sale el conteo y cuál vale.
  pruebas_origen?: OrigenPruebas | null
  pruebas_vigentes?: {
    pasadas: number | null
    total: number | null
    origen: OrigenPruebas | null
  } | null
}

export type OrigenPruebas = "declarado_por_cliente" | "verificado_por_servidor"

export interface VerificacionServidor {
  estado: "ok" | "sin_verificar"
  pasadas: number | null
  total: number | null
  compila: boolean | null
  motivo: string | null
  sha256?: string | null
  verificado_en?: string | null
}

export interface EntregaDocente {
  id: string
  tenant_id: string
  tarea_practica_id: string
  comision_id: string
  student_pseudonym: string
  estado: EntregaEstado
  ejercicio_estados: EjercicioEstado[]
  submitted_at: string | null
  /** sha256 del conjunto de artefactos. `null` = no se persistió código. */
  artefacto_sha256: string | null
  /**
   * Entrega anterior a la persistencia del artefacto. Su código no existe:
   * lo único reconstruible es una lectura best-effort del CTR, que no es lo
   * que el alumno entregó.
   */
  legacy: boolean
  created_at: string
  updated_at: string
  /** `submitted` con calificacion vigente: el alumno re-entrego tras una devolucion. */
  es_reentrega?: boolean
  /** Nota de la calificacion vigente (la anterior, si es una re-entrega). */
  nota_final?: number | null
  /** Fecha de la calificacion vigente; `null` sin calificacion. */
  graded_at?: string | null
  /** Codigo y titulo del TP, resueltos por el listado (null si no son visibles). */
  tarea_codigo?: string | null
  tarea_titulo?: string | null
}

export interface ArtefactoEjercicio {
  orden: number
  ejercicio_id: string | null
  episode_id: string | null
  codigo: string
  language: string
  sha256: string
  created_at: string
}

export interface EntregaArtefacto {
  entrega_id: string
  tarea_practica_id: string
  student_pseudonym: string
  submitted_at: string | null
  artefacto_sha256: string | null
  legacy: boolean
  artefactos: ArtefactoEjercicio[]
}

export interface EntregaListResponse {
  data: EntregaDocente[]
  meta: { cursor_next: string | null }
}

/**
 * HALLAZGO-B (QA 2026-09-24): este tipo estaba desalineado con el contrato
 * real de `CriterioCalificacion` (evaluation-service, `schemas/entrega.py`),
 * que persiste `{criterio, puntaje, max_puntaje, comentario}` — no
 * `{nombre, puntaje, peso, comentario}`. Mismo mismatch que BUG-19 del lado
 * alumno (`web-student/src/lib/api.ts`), del lado docente: `CorreccionesView`
 * lo esquivaba con tipos locales (`SavedCriterio`, `DetalleCriterioPayload`)
 * y un cast `as unknown as`. `puntaje`/`max_puntaje` viajan como STRING
 * cuando el modelo serializa el `Numeric` de Postgres (mismo gotcha que
 * `nota_100`/`CalificacionCriterio` del web-student).
 */
export interface CalificacionCriterio {
  criterio: string
  puntaje: number | string
  max_puntaje: number | string
  comentario: string | null
}

export interface CalificacionCreate {
  nota_final: number
  feedback_general: string
  detalle_criterios?: CalificacionCriterio[]
}

export interface Calificacion {
  id: string
  entrega_id: string
  nota_final: number
  feedback_general: string
  detalle_criterios: CalificacionCriterio[]
  graded_at: string
  graded_by: string
  updated_at?: string | null
  /** Token de concurrencia: 1 al crear, +1 por re-calificacion. Ausente con un back viejo. */
  version?: number
  /** Quien escribio la nota vigente. null en las anteriores al 14/12/2026. */
  graded_by_email?: string | null
}

/** Body del PATCH /calificacion. `expected_version`: la version que vio el docente. */
export interface CalificacionUpdate extends Partial<CalificacionCreate> {
  expected_version?: number
}

export async function listEntregas(
  params: {
    comision_id: string
    estado?: EntregaEstado
    tarea_practica_id?: string
    /** true: solo re-entregas (filtro en el servidor, no rompe la paginacion). */
    reentrega?: boolean
    cursor?: string
    limit?: number
  },
  getToken?: TokenGetter,
): Promise<EntregaListResponse> {
  const qs = new URLSearchParams({ comision_id: params.comision_id })
  if (params.estado) qs.set("estado", params.estado)
  if (params.tarea_practica_id) qs.set("tarea_practica_id", params.tarea_practica_id)
  if (params.reentrega !== undefined) qs.set("reentrega", String(params.reentrega))
  if (params.cursor) qs.set("cursor", params.cursor)
  if (params.limit) qs.set("limit", String(params.limit))
  const r = await fetch(`/api/v1/entregas?${qs.toString()}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  // Backend devuelve envelope `{data, meta}` (commit c8a4685, fix bug R1 v1.0).
  // Antes este parser asumía bare array → bug "data.map is not a function".
  const body = (await r.json()) as {
    data: EntregaDocente[]
    meta: { cursor_next: string | null; total?: number | null; limit?: number | null }
  }
  return { data: body.data, meta: body.meta }
}

/**
 * Totales por estado de `GET /api/v1/entregas/conteos`. Cada numero es igual al
 * total del listado con ese `estado` (mismo alcance en el servidor), asi que la
 * lista los muestra tal cual en vez de contar lo cargado.
 */
export interface EntregaConteos {
  draft: number
  submitted: number
  graded: number
  returned: number
  /** Parte de `submitted` que ya tenia una calificacion vigente. */
  reentregas: number
}

export async function contarEntregas(
  params: { comision_id: string; tarea_practica_id?: string },
  getToken?: TokenGetter,
): Promise<EntregaConteos> {
  const qs = new URLSearchParams({ comision_id: params.comision_id })
  if (params.tarea_practica_id) qs.set("tarea_practica_id", params.tarea_practica_id)
  const r = await fetch(`/api/v1/entregas/conteos?${qs.toString()}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return (await r.json()) as EntregaConteos
}

export async function getEntrega(id: string, getToken?: TokenGetter): Promise<EntregaDocente> {
  const r = await fetch(`/api/v1/entregas/${id}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

/**
 * GET /api/v1/entregas filtrado por (tarea_practica_id, comision_id,
 * student_pseudonym). Devuelve solo el array `data` del envelope.
 */
export async function getEntregas(
  params: {
    tarea_practica_id?: string | undefined
    comision_id?: string | undefined
    student_pseudonym?: string | undefined
  },
  getToken?: TokenGetter,
): Promise<EntregaDocente[]> {
  const qs = new URLSearchParams()
  if (params.tarea_practica_id) qs.set("tarea_practica_id", params.tarea_practica_id)
  if (params.comision_id) qs.set("comision_id", params.comision_id)
  if (params.student_pseudonym) qs.set("student_pseudonym", params.student_pseudonym)
  const r = await fetch(`/api/v1/entregas?${qs.toString()}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  const body = (await r.json()) as EntregaListResponse
  return body.data
}

export async function calificarEntrega(
  entregaId: string,
  body: CalificacionCreate,
  getToken?: TokenGetter,
): Promise<Calificacion> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/calificar`, {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

/**
 * "Pedir correccion". Sin `ordenes` NO manda body y el backend reabre todos los
 * ejercicios (compat con clientes viejos); con `ordenes` reabre solo esos.
 */
export async function devolverEntrega(
  entregaId: string,
  ordenes?: number[],
  getToken?: TokenGetter,
): Promise<EntregaDocente> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/return`, {
    method: "POST",
    headers: await authHeaders(getToken),
    ...(ordenes ? { body: JSON.stringify({ ordenes }) } : {}),
  })
  await throwIfNotOk(r)
  return r.json()
}

/**
 * Re-califica in-place (NB-4). Con `expected_version`, si otro docente la cambio
 * en el medio, el back responde 409 `calificacion_modificada` con la vigente
 * (`throwIfNotOk` la deja en `.detail`; leerla con `utils/choqueCalificacion`).
 */
export async function recalificarEntrega(
  entregaId: string,
  body: CalificacionUpdate,
  getToken?: TokenGetter,
): Promise<Calificacion> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/calificacion`, {
    method: "PATCH",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

/**
 * Cartel "X la esta corrigiendo" (spec correccion-presencia): anuncia que el
 * docente tiene la entrega abierta y devuelve a los otros presentes.
 */
export interface PresenciaOtro {
  email: string
  desde: string
}

export async function anunciarPresencia(
  entregaId: string,
  getToken?: TokenGetter,
): Promise<PresenciaOtro[]> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/presencia`, {
    method: "PUT",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  const body = (await r.json()) as { otros?: PresenciaOtro[] }
  return body.otros ?? []
}

/** Saca el aviso propio. `keepalive` para que llegue aunque se este cerrando la pestaña. */
export async function retirarPresencia(
  entregaId: string,
  getToken?: TokenGetter,
  opciones: { keepalive?: boolean } = {},
): Promise<void> {
  await fetch(`/api/v1/entregas/${entregaId}/presencia`, {
    method: "DELETE",
    headers: await authHeaders(getToken),
    ...(opciones.keepalive ? { keepalive: true } : {}),
  })
}

export async function getCalificacion(
  entregaId: string,
  getToken?: TokenGetter,
): Promise<Calificacion | null> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/calificacion`, {
    headers: await authHeaders(getToken),
  })
  if (r.status === 404) return null
  await throwIfNotOk(r)
  return r.json()
}

/**
 * Descarga el código que el alumno entregó.
 *
 * 404 sin artefacto persistido y 404 sin permiso de comisión son la misma
 * respuesta a propósito (el backend no distingue): un 403 confirmaría que la
 * entrega existe. Acá lo traducimos a `null` y la UI decide qué decir según
 * el flag `legacy` que ya tiene de la entrega.
 */
export async function getEntregaArtefacto(
  entregaId: string,
  getToken?: TokenGetter,
): Promise<EntregaArtefacto | null> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/artefacto`, {
    headers: await authHeaders(getToken),
  })
  if (r.status === 404) return null
  await throwIfNotOk(r)
  return r.json()
}

export const entregasDocenteApi = {
  list: listEntregas,
  conteos: contarEntregas,
  get: getEntrega,
  calificar: calificarEntrega,
  recalificar: recalificarEntrega,
  devolver: devolverEntrega,
  getCalificacion,
  getArtefacto: getEntregaArtefacto,
}

// ── TP Generation con IA: ver bloque ADR-036 al inicio del archivo (línea 477) ──
// El bloque que vivía aquí era duplicado con drift de tipos (test_cases:
// TestCaseGenerado vs TestCaseIA, materia_id nullable vs not-null,
// GenerateTPResponse con tokens_used vs sin él). Eliminado en el rediseño v2;
// el contrato canónico (que matchea con el response real verificado en QA pass)
// es el de la línea 481 — `materia_id: string`, `test_cases: TestCaseIA[]`,
// `GenerateTPResponse` con `model_used`, `provider_used`, `rag_chunks_hash`.

// ── Ejercicios reusables (ADR-047 + ADR-048) ─────────────────────────

// Texto libre: cada materia define sus unidades (no es una taxonomia fija).
export type UnidadTematica = string
export type Dificultad = "basica" | "intermedia" | "avanzada"

export interface PreguntaSocratica {
  texto: string
  senal_comprension: string
  senal_alerta: string
}

export interface BancoPreguntas {
  n1: PreguntaSocratica[]
  n2: PreguntaSocratica[]
  n3: PreguntaSocratica[]
  n4: PreguntaSocratica[]
}

export interface Misconception {
  descripcion: string
  probabilidad_estimada: number
  pregunta_diagnostica: string
}

export interface Pista {
  nivel: 1 | 2 | 3 | 4
  pista: string
}

export interface HeuristicaCierre {
  tests_min_pasados: number
  heuristica: string
}

export interface AntiPatron {
  patron: string
  descripcion: string
  mensaje_orientacion: string
}

export interface Prerequisitos {
  sintacticos: string[]
  conceptuales: string[]
}

export interface TutorRules {
  prohibido_dar_solucion: boolean
  forzar_pregunta_antes_de_hint: boolean
  nivel_socratico_minimo: 1 | 2 | 3 | 4
  instrucciones_adicionales: string | null
}

export interface CriterioRubrica {
  nombre: string
  descripcion: string
  puntaje_max: string // Decimal serializado
}

export interface RubricaEjercicio {
  criterios: CriterioRubrica[]
}

/**
 * Lenguaje en que se resuelve un ejercicio o una TP.
 *
 * Espeja `Language` de `platform_contracts.academic.ejercicio`. El backend lo
 * persiste como texto libre a proposito (sin CHECK en la DB): agregar un
 * lenguaje no deberia pedir una migracion. La union de acá es el contrato de
 * la UI, no el de la base.
 */

// ── Ejecución server-side (ADR-059, epic java-execution-engine) ───────
//
// El docente usa el MISMO servicio que el alumno, pero con una diferencia que
// importa: acá se ejecutan TAMBIÉN los casos ocultos, porque el docente está
// verificando su propio ejercicio antes de asignarlo. El servicio los inyecta
// server-side; ni el docente ni el alumno los reciben en la respuesta.

export interface ExecutionCaseResult {
  id: string
  name: string
  type: string
  status: "pass" | "fail" | "error" | "skipped"
  is_public: boolean
  input: string | null
  expected: string | null
  got: string | null
  error: string | null
  weight: number
}

export interface ExecutionRunResult {
  outcome: "completed" | "compilation_error" | "infrastructure_failure"
  total: number
  passed: number
  failed: number
  cases: ExecutionCaseResult[]
  compile_output: string
}

/** El servicio de ejecución no está disponible. Para el DOCENTE esto pesa
 * distinto que para el alumno: está creando contenido, y publicar un ejercicio
 * que no se pudo verificar es una decisión con consecuencias. */
export class ExecutionUnavailableError extends Error {}

export async function requestExecution(
  payload: { ejercicio_id: string; source_code: string },
  getToken?: TokenGetter,
): Promise<{ execution_id: string }> {
  const r = await fetch("/api/v1/executions", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(payload),
  })
  if (!r.ok) {
    const body = (await r.json().catch(() => ({}))) as { detail?: string }
    throw new ExecutionUnavailableError(
      body.detail ?? `No se pudo pedir la ejecucion (${r.status})`,
    )
  }
  return (await r.json()) as { execution_id: string }
}

export async function getExecution(
  executionId: string,
  getToken?: TokenGetter,
): Promise<{ state: string; result: ExecutionRunResult | null }> {
  const r = await fetch(`/api/v1/executions/${executionId}`, {
    headers: await authHeaders(getToken),
  })
  if (!r.ok) throw new ExecutionUnavailableError(`No se pudo consultar la ejecucion (${r.status})`)
  return (await r.json()) as { state: string; result: ExecutionRunResult | null }
}

/** Pide una ejecución y espera el resultado. */
export async function runRemoteTestCases(
  ejercicioId: string,
  sourceCode: string,
  getToken?: TokenGetter,
): Promise<ExecutionRunResult> {
  const { execution_id } = await requestExecution(
    { ejercicio_id: ejercicioId, source_code: sourceCode },
    getToken,
  )
  const deadline = Date.now() + 90_000
  while (Date.now() < deadline) {
    const status = await getExecution(execution_id, getToken)
    if (status.state === "done") {
      if (!status.result) throw new ExecutionUnavailableError("La ejecucion termino sin resultado")
      return status.result
    }
    await new Promise((resolve) => setTimeout(resolve, 700))
  }
  throw new ExecutionUnavailableError("La ejecucion tardo mas de lo esperado")
}

export type Language = "python" | "java" | "pseint"

/** Lo que el backend asume cuando una fila no declara lenguaje. */
export const DEFAULT_LANGUAGE: Language = "python"

/** Etiqueta legible de cada lenguaje. Sin color asociado a proposito: el
 * sistema reserva el color para lo que tiene carga semantica (severidad,
 * niveles N1-N4, apropiacion). Ver DESIGN.md, The One-Accent Rule. */
export const LANGUAGE_LABELS: Record<Language, string> = {
  python: "Python",
  java: "Java",
  pseint: "PSeInt",
}

/**
 * Tipo de caso de prueba.
 *
 *  - `stdin_stdout`: agnostico del lenguaje.
 *  - `pytest_assert` / `junit_assert`: los asserts de cada lenguaje. El tipo NO
 *    se valida contra el `language` del ejercicio — el contrato del test case
 *    es autosuficiente y la coherencia es responsabilidad del servicio.
 */
export interface TestCaseEjercicio {
  id: string
  name: string
  type: "stdin_stdout" | "pytest_assert" | "junit_assert"
  code: string
  expected: string | null
  is_public: boolean
  weight: number
  /** Comparar la salida sin tildes y con la ñ como n (ignorar-tildes-en-tests). Ausente = false. */
  ignorar_tildes?: boolean
}

export interface Ejercicio {
  id: string
  tenant_id: string
  titulo: string
  enunciado_md: string
  inicial_codigo: string | null
  materia_id: string | null
  unidad_tematica: UnidadTematica
  dificultad: Dificultad | null
  /** Lenguaje del ejercicio. Opcional en el tipo por fixtures y endpoints que
   * no lo populan; el backend lo garantiza NOT NULL. Resolver con
   * `?? DEFAULT_LANGUAGE`, nunca asumir Python en el sitio de uso. */
  language?: Language
  prerequisitos: Prerequisitos
  test_cases: TestCaseEjercicio[]
  rubrica: RubricaEjercicio | null
  tutor_rules: TutorRules | null
  banco_preguntas: BancoPreguntas | null
  misconceptions: Misconception[]
  respuesta_pista: Pista[]
  heuristica_cierre: HeuristicaCierre | null
  anti_patrones: AntiPatron[]
  created_by: string
  created_via_ai: boolean
  created_at: string
  deleted_at: string | null
}

export interface EjercicioCreate {
  titulo: string
  enunciado_md: string
  inicial_codigo?: string | null
  materia_id?: string | null
  unidad_tematica: UnidadTematica
  dificultad?: Dificultad | null
  /** Omitirlo deja que el backend aplique su default. Un docente que nunca toca
   * el selector conserva exactamente el flujo previo a esta change. */
  language?: Language
  prerequisitos?: Prerequisitos
  test_cases?: TestCaseEjercicio[]
  rubrica?: RubricaEjercicio | null
  tutor_rules?: TutorRules | null
  banco_preguntas?: BancoPreguntas | null
  misconceptions?: Misconception[]
  respuesta_pista?: Pista[]
  heuristica_cierre?: HeuristicaCierre | null
  anti_patrones?: AntiPatron[]
  created_via_ai?: boolean
}

export type EjercicioUpdate = Partial<EjercicioCreate>

export interface EjercicioListResponse {
  data: Ejercicio[]
  meta: { cursor_next: string | null }
}

export async function listEjercicios(
  params: {
    materia_id?: string
    unidad_tematica?: UnidadTematica
    dificultad?: Dificultad
    created_by?: string
    created_via_ai?: boolean
    cursor?: string
    limit?: number
  } = {},
  getToken?: TokenGetter,
): Promise<EjercicioListResponse> {
  const qs = new URLSearchParams()
  if (params.materia_id) qs.set("materia_id", params.materia_id)
  if (params.unidad_tematica) qs.set("unidad_tematica", params.unidad_tematica)
  if (params.dificultad) qs.set("dificultad", params.dificultad)
  if (params.created_by) qs.set("created_by", params.created_by)
  if (params.created_via_ai !== undefined) qs.set("created_via_ai", String(params.created_via_ai))
  if (params.cursor) qs.set("cursor", params.cursor)
  if (params.limit) qs.set("limit", String(params.limit))
  const r = await fetch(`/api/v1/ejercicios?${qs.toString()}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

/** Tope de páginas de `listarTodosLosEjercicios`: con 200 por página son 10.000 ejercicios. */
const MAX_PAGINAS_EJERCICIOS = 50

/**
 * Trae el banco entero: pide páginas de 200 siguiendo `meta.cursor_next` hasta
 * que venga null. Corta también si el servidor repite un cursor o tras
 * `MAX_PAGINAS_EJERCICIOS` páginas, para no colgarse ante un backend roto.
 */
export async function listarTodosLosEjercicios(
  params: Omit<Parameters<typeof listEjercicios>[0], "cursor" | "limit"> = {},
  getToken?: TokenGetter,
): Promise<Ejercicio[]> {
  const todos: Ejercicio[] = []
  const vistos = new Set<string>()
  let cursor: string | undefined
  for (let pagina = 0; pagina < MAX_PAGINAS_EJERCICIOS; pagina++) {
    const r = await listEjercicios(
      { ...params, ...(cursor ? { cursor } : {}), limit: 200 },
      getToken,
    )
    todos.push(...r.data)
    const next = r.meta?.cursor_next ?? null
    if (!next || vistos.has(next)) break
    vistos.add(next)
    cursor = next
  }
  return todos
}

export async function getEjercicio(id: string, getToken?: TokenGetter): Promise<Ejercicio> {
  const r = await fetch(`/api/v1/ejercicios/${id}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function createEjercicio(
  body: EjercicioCreate,
  getToken?: TokenGetter,
): Promise<Ejercicio> {
  const r = await fetch("/api/v1/ejercicios", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function updateEjercicio(
  id: string,
  body: EjercicioUpdate,
  getToken?: TokenGetter,
): Promise<Ejercicio> {
  const r = await fetch(`/api/v1/ejercicios/${id}`, {
    method: "PATCH",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function deleteEjercicio(id: string, getToken?: TokenGetter): Promise<void> {
  const r = await fetch(`/api/v1/ejercicios/${id}`, {
    method: "DELETE",
    headers: await authHeaders(getToken),
  })
  if (r.status !== 204) await throwIfNotOk(r)
}

// ── Wizard IA standalone (POST /api/v1/ejercicios/generate) ──────────

export interface EjercicioGenerateRequest {
  // materia_id es opcional: si esta vacio, el backend resuelve la primera
  // del tenant (modo demo / piloto). Ver ADR-047.
  materia_id?: string
  descripcion_nl: string
  unidad_tematica: UnidadTematica
  dificultad?: Dificultad
  contexto?: string
  comision_id?: string
}

export interface EjercicioGenerateResponse {
  borrador: EjercicioCreate
  prompt_version: string
  model_used: string
  provider_used: string
  tokens_input: number
  tokens_output: number
  rag_chunks_used: number
  rag_chunks_hash: string | null
}

/**
 * Normaliza el borrador que devuelve el LLM al shape que los editores esperan.
 *
 * El borrador viaja como `dict[str, Any]` desde el backend, asi que TypeScript
 * NO valida nada acá: lo que el modelo escriba entra crudo a componentes
 * tipados. Un tipo que no matchea no da un error de compilacion, da un
 * TypeError en runtime que voltea la vista entera con "Something went wrong".
 *
 * Caso real (2026-07-27): `CriterioRubrica.puntaje_max` esta declarado `string`
 * (Decimal serializado) y el editor de rubricas hace `.trim()`, pero el ejemplo
 * que el propio wizard le pasa al modelo muestra `"puntaje_max": 5` — un
 * NUMERO. El modelo obedecia el ejemplo y el render explotaba con
 * `u.puntaje_max.trim is not a function`. El backend acepta ambos (el contrato
 * es `Decimal`), asi que la unica capa rota era esta.
 *
 * Si se agregan campos numericos al schema del ADR-048, normalizarlos acá.
 */
function normalizeBorradorIA(borrador: EjercicioCreate): EjercicioCreate {
  // El tipo declara `criterios: CriterioRubrica[]`, pero acá todavia no es
  // cierto: es JSON crudo del modelo. Se lee como `unknown[]` a proposito.
  const rubrica = borrador.rubrica as { criterios?: unknown[] } | null | undefined
  if (!rubrica || !Array.isArray(rubrica.criterios)) return borrador

  const criterios: CriterioRubrica[] = rubrica.criterios.map((c) => {
    const criterio = c as Partial<CriterioRubrica> & { puntaje_max?: unknown }
    const puntaje = criterio.puntaje_max
    return {
      ...criterio,
      nombre: criterio.nombre ?? "",
      descripcion: criterio.descripcion ?? "",
      // El editor trata este campo como texto (es un <input> controlado).
      // `null`/`undefined` caen a "" para no romper el input controlado.
      puntaje_max: puntaje === null || puntaje === undefined ? "" : String(puntaje),
    }
  })

  return { ...borrador, rubrica: { ...rubrica, criterios } }
}

export async function generateEjercicioWithAI(
  body: EjercicioGenerateRequest,
  getToken?: TokenGetter,
): Promise<EjercicioGenerateResponse> {
  const r = await fetch("/api/v1/ejercicios/generate", {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  const data = (await r.json()) as EjercicioGenerateResponse
  return { ...data, borrador: normalizeBorradorIA(data.borrador) }
}

// ── Composición TP ↔ Ejercicio (tabla intermedia tp_ejercicios) ──────

export interface TpEjercicio {
  id: string
  tarea_practica_id: string
  ejercicio_id: string
  orden: number
  peso_en_tp: string // Decimal serializado
  ejercicio: Ejercicio
}

export interface TpEjercicioCreate {
  ejercicio_id: string
  orden: number
  peso_en_tp: string
}

export interface TpEjercicioUpdate {
  orden?: number
  peso_en_tp?: string
}

export async function listTpEjercicios(
  tareaPracticaId: string,
  getToken?: TokenGetter,
): Promise<TpEjercicio[]> {
  const r = await fetch(`/api/v1/tareas-practicas/${tareaPracticaId}/ejercicios`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function addEjercicioToTp(
  tareaPracticaId: string,
  body: TpEjercicioCreate,
  getToken?: TokenGetter,
): Promise<TpEjercicio> {
  const r = await fetch(`/api/v1/tareas-practicas/${tareaPracticaId}/ejercicios`, {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function updateTpEjercicioPair(
  tareaPracticaId: string,
  ejercicioId: string,
  body: TpEjercicioUpdate,
  getToken?: TokenGetter,
): Promise<TpEjercicio> {
  const r = await fetch(`/api/v1/tareas-practicas/${tareaPracticaId}/ejercicios/${ejercicioId}`, {
    method: "PATCH",
    headers: await authHeaders(getToken),
    body: JSON.stringify(body),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function removeEjercicioFromTp(
  tareaPracticaId: string,
  ejercicioId: string,
  getToken?: TokenGetter,
): Promise<void> {
  const r = await fetch(`/api/v1/tareas-practicas/${tareaPracticaId}/ejercicios/${ejercicioId}`, {
    method: "DELETE",
    headers: await authHeaders(getToken),
  })
  if (r.status !== 204) await throwIfNotOk(r)
}

export const ejerciciosApi = {
  list: listEjercicios,
  get: getEjercicio,
  create: createEjercicio,
  update: updateEjercicio,
  delete: deleteEjercicio,
  generate: generateEjercicioWithAI,
}

export const tpEjerciciosApi = {
  list: listTpEjercicios,
  add: addEjercicioToTp,
  updatePair: updateTpEjercicioPair,
  remove: removeEjercicioFromTp,
}

// ============================================================================
// INSTRUMENTOS COHORT SUMMARY (ADR-053)
// P2-1/2/3 del plan de mejora. Lectura agregada por cohorte con k-anonymity gate.
// ============================================================================

export interface InstrumentoSummary {
  insufficient_data?: boolean
  n_responses?: number
  k_anonymity_threshold: number
  message?: string
  instrument_version?: string
  by_item_distribution_status?: string
  avg_total_score?: number | null
  subscale_aggregation_status?: string
}

export interface TransferenciaSummary {
  instrument_version: string
  k_anonymity_threshold: number
  by_group: Record<
    string,
    {
      insufficient_data?: boolean
      n_students: number
      k_anonymity_threshold?: number
      n_attempts?: number
      n_correct?: number
      accuracy?: number
    }
  >
}

export async function getCuestionarioIASummary(
  comisionId: string,
  instrumentVersion = "cuestionario-ia-v0.1.0-draft",
  getToken?: TokenGetter,
): Promise<InstrumentoSummary> {
  const params = new URLSearchParams({ instrument_version: instrumentVersion })
  const r = await fetch(`/api/v1/instrumentos/cuestionario-ia/${comisionId}/summary?${params}`, {
    headers: await authHeaders(getToken),
  })
  if (!r.ok) throw new Error(`get cuestionario-ia summary failed: ${r.status}`)
  return r.json()
}

export async function getPretestSummary(
  comisionId: string,
  instrumentVersion = "lishinski-2016-es-utn-v0.1.0-draft",
  getToken?: TokenGetter,
): Promise<InstrumentoSummary> {
  const params = new URLSearchParams({ instrument_version: instrumentVersion })
  const r = await fetch(
    `/api/v1/instrumentos/pretest-autoeficacia/${comisionId}/summary?${params}`,
    { headers: await authHeaders(getToken) },
  )
  if (!r.ok) throw new Error(`get pretest summary failed: ${r.status}`)
  return r.json()
}

export async function getTransferenciaSummary(
  comisionId: string,
  instrumentVersion = "transfer-test-v0.1.0-draft",
  getToken?: TokenGetter,
): Promise<TransferenciaSummary> {
  const params = new URLSearchParams({ instrument_version: instrumentVersion })
  const r = await fetch(`/api/v1/instrumentos/transferencia/${comisionId}/summary?${params}`, {
    headers: await authHeaders(getToken),
  })
  if (!r.ok) throw new Error(`get transferencia summary failed: ${r.status}`)
  return r.json()
}

export const instrumentosSummaryApi = {
  cuestionarioIA: getCuestionarioIASummary,
  pretest: getPretestSummary,
  transferencia: getTransferenciaSummary,
}

// ── Epic 3: correccion asistida por ejercicio ────────────────────────────

export type EstadoCorreccionIA = "pending" | "running" | "done" | "error"

/** HU-068: un caso de prueba ejecutado antes de corregir con IA. */
export interface CasoDePruebaCorreccion {
  id?: string | null
  nombre?: string | null
  paso?: boolean
  /** Salida real del codigo del alumno (recortada). */
  salida_obtenida?: string
  /** `false` = caso oculto. Ausente = publico (mismo criterio que el backend). */
  es_publico?: boolean
}

export interface CorreccionIA {
  id: string
  entrega_id: string
  /** Identidad ESTABLE del ejercicio. `orden` cambia si la TP se reordena. */
  tp_ejercicio_id: string | null
  orden: number
  estado: EstadoCorreccionIA
  rubrica_id: string
  /** null salvo que `estado === "done"`. Un fallo NUNCA lleva nota. */
  nota_100: number | null
  desglose: Array<Record<string, unknown>>
  /** El resultado de correr los tests en el sandbox, ANTES de mandar a
   *  corregir. `compila: false` importa: desde el 19/08 el codigo que no
   *  compila se manda igual, asi que la nota puede venir de leer codigo que
   *  nunca corrio — y eso el docente tiene que verlo antes de usarla. */
  tests_snapshot: {
    compila?: boolean
    error_compilacion?: string | null
    total?: number
    passed?: number
    failed?: number
    /** HU-015: `false` si el sandbox no ejecuto ningun caso (todos saltados).
     *  Ausente en correcciones viejas: tratarlo como ejecutado. */
    ejecutado?: boolean
    /** HU-068: cada caso ejecutado en el sandbox (`ResultadoTests.casos`). Los
     *  ocultos vienen sin la salida esperada. Ausente en correcciones viejas. */
    casos?: CasoDePruebaCorreccion[]
  } & Record<string, unknown>
  artefacto_sha256: string
  error_code: string | null
  error_detail: string | null
  /** true = el servicio no pudo responder (reintentar PUEDE servir).
   *  false = el servicio rechazo la operacion (reintentar es reintentar el error). */
  es_infraestructura: boolean
  external_correccion_id: string | null
  /** Hay PDF de devolucion para bajar. La key del storage NO se expone. */
  tiene_pdf: boolean
  created_at: string
  finished_at: string | null
}

export interface CorreccionPreview {
  orden: number
  ejercicio_titulo: string
  rubrica_id: string
  rubrica_estado: string
  rubrica_simulada: boolean
  n_test_cases: number
  codigo_bytes: number
  ya_corregido: boolean
  cuota_restante: number
}

/** `confirmado=false` devuelve el preview y NO gasta nada. */
export async function pedirCorreccionIA(
  entregaId: string,
  ejercicioOrden: number,
  confirmado: boolean,
  getToken?: TokenGetter,
): Promise<CorreccionPreview | CorreccionIA> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/correccion-ia`, {
    method: "POST",
    headers: await authHeaders(getToken),
    body: JSON.stringify({ ejercicio_orden: ejercicioOrden, confirmado }),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function listarCorreccionesIA(
  entregaId: string,
  getToken?: TokenGetter,
): Promise<CorreccionIA[]> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/correccion-ia`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  const body = (await r.json()) as { correcciones: CorreccionIA[] }
  return body.correcciones
}

/**
 * HU-088. Borrador de la «Devolucion para el alumno», escrito por la IA a
 * partir de las correcciones terminadas. No guarda nada: el docente lo revisa
 * y lo manda recien al calificar. 409 si no hay correcciones terminadas.
 */
export async function proponerDevolucion(
  entregaId: string,
  getToken?: TokenGetter,
): Promise<{ texto: string }> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/devolucion-propuesta`, {
    method: "POST",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

export async function getCorreccionIA(
  entregaId: string,
  correccionId: string,
  getToken?: TokenGetter,
): Promise<CorreccionIA> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/correccion-ia/${correccionId}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}

/**
 * Baja el PDF de devolucion.
 *
 * Va por el endpoint y no por una URL firmada: una URL que sobrevive a que el
 * docente cierre la sesion es una URL que puede circular, y este PDF lleva el
 * nombre del alumno y la devolucion sobre su codigo.
 */
export async function descargarPdfCorreccion(
  entregaId: string,
  correccionId: string,
  getToken?: TokenGetter,
): Promise<Blob> {
  const r = await fetch(`/api/v1/entregas/${entregaId}/correccion-ia/${correccionId}/pdf`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.blob()
}

/** HU-115: Excel de la comision (estado academico + notas para Moodle). */
export async function descargarEstadoAcademico(
  comisionId: string,
  getToken?: TokenGetter,
): Promise<Blob> {
  const r = await fetch(`/api/v1/entregas/estado-academico.xlsx?comision_id=${comisionId}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.blob()
}

// ── Pedidos de ayuda (change alumno-pide-ayuda-al-docente) ─────────────
//
// El alumno le pide ayuda a los docentes de su comision desde el ejercicio. Lo
// sirve evaluation-service (tabla `pedidos_ayuda`). Es ayuda HUMANA fuera del
// CTR: leer o resolver un pedido no toca ningun episodio.

export type PedidoAyudaCategoria =
  | "no_puedo_avanzar"
  | "error_plataforma"
  | "duda_consigna"
  | "otro"

export type PedidoAyudaEstado = "pendiente" | "resuelto"

export interface PedidoAyudaDocente {
  id: string
  comision_id: string
  student_pseudonym: string
  tarea_practica_id: string
  entrega_id: string | null
  ejercicio_orden: number | null
  episode_id: string | null
  categoria: PedidoAyudaCategoria
  mensaje: string | null
  contexto: { pantalla?: string; error_visible?: string; user_agent?: string }
  estado: PedidoAyudaEstado
  resuelto_por: string | null
  resuelto_at: string | null
  created_at: string
}

export interface PedidosAyudaResponse {
  data: PedidoAyudaDocente[]
  meta: { pendientes: number; total: number }
}

export async function listarPedidosAyuda(
  params: { comision_id: string; estado?: PedidoAyudaEstado },
  getToken?: TokenGetter,
): Promise<PedidosAyudaResponse> {
  const qs = new URLSearchParams({ comision_id: params.comision_id })
  if (params.estado) qs.set("estado", params.estado)
  const r = await fetch(`/api/v1/pedidos-ayuda?${qs.toString()}`, {
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  const body = (await r.json()) as Partial<PedidosAyudaResponse>
  // Tolerante: si falta `meta` (respuesta incompleta) no se rompe la pantalla.
  return {
    data: body.data ?? [],
    meta: { pendientes: body.meta?.pendientes ?? 0, total: body.meta?.total ?? 0 },
  }
}

/** pendiente -> resuelto. Idempotente en el servidor. */
export async function resolverPedidoAyuda(
  id: string,
  getToken?: TokenGetter,
): Promise<PedidoAyudaDocente> {
  const r = await fetch(`/api/v1/pedidos-ayuda/${id}/resolver`, {
    method: "PATCH",
    headers: await authHeaders(getToken),
  })
  await throwIfNotOk(r)
  return r.json()
}
