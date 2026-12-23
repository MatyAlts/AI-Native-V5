/**
 * Tests para ExerciseListView (tp-entregas-correccion).
 *
 * Cubre:
 *   - Render de la lista de ejercicios con estados lock/unlock/complete
 *   - Barra de progreso con X/N ejercicios completados
 *   - Boton "Entregar TP" visible solo cuando todos completos
 *   - Badge de estado de entrega (draft/submitted/graded/returned)
 *   - Boton "Ver calificacion" visible cuando graded/returned
 *   - Click en ejercicio disponible llama onSelectEjercicio
 */
import { ConfirmProvider } from "@platform/ui"
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ExerciseListView } from "../src/components/ExerciseListView"
import type { AvailableTarea, Entrega, TpEjercicio } from "../src/lib/api"
import { setupFetchMock } from "./_mocks"

const COMISION_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const TAREA_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const ENTREGA_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"

function makeEntrega(overrides: Partial<Entrega> = {}): Entrega {
  return {
    id: ENTREGA_ID,
    tenant_id: "t1",
    tarea_practica_id: TAREA_ID,
    comision_id: COMISION_ID,
    student_pseudonym: "b1b1b1b1-0001-0001-0001-000000000001",
    estado: "draft",
    ejercicio_estados: [
      { ejercicio_id: null, orden: 1, completado: false, episode_id: null, completado_at: null },
      { ejercicio_id: null, orden: 2, completado: false, episode_id: null, completado_at: null },
    ],
    submitted_at: null,
    created_at: "2026-05-06T10:00:00Z",
    updated_at: "2026-05-06T10:00:00Z",
    ...overrides,
  }
}

// ADR-047: los ejercicios ya no vienen embebidos en AvailableTarea — la UI
// los resuelve via GET /tareas-practicas/{id}/ejercicios (TpEjercicio[]).
function makePairs(): TpEjercicio[] {
  const base = {
    tarea_practica_id: TAREA_ID,
    peso_en_tp: "0.50",
  }
  return [
    {
      ...base,
      id: "pair-1",
      ejercicio_id: "ejejejej-0001-0001-0001-000000000001",
      orden: 1,
      ejercicio: {
        id: "ejejejej-0001-0001-0001-000000000001",
        titulo: "Suma",
        enunciado_md: "Implementar suma",
        inicial_codigo: null,
        unidad_tematica: "funciones",
        dificultad: "basica",
        test_cases: [],
      },
    },
    {
      ...base,
      id: "pair-2",
      ejercicio_id: "ejejejej-0002-0002-0002-000000000002",
      orden: 2,
      ejercicio: {
        id: "ejejejej-0002-0002-0002-000000000002",
        titulo: "Resta",
        enunciado_md: "Implementar resta",
        inicial_codigo: null,
        unidad_tematica: "funciones",
        dificultad: "basica",
        test_cases: [],
      },
    },
  ]
}

function makeTarea(overrides: Partial<AvailableTarea> = {}): AvailableTarea {
  return {
    id: TAREA_ID,
    codigo: "TP01",
    titulo: "Funciones basicas",
    enunciado: "Implementar funciones basicas en Python.",
    fecha_inicio: null,
    fecha_fin: null,
    peso: "1.0",
    estado: "published",
    version: 1,
    inicial_codigo: null,
    ...overrides,
  }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe("ExerciseListView", () => {
  describe("render inicial", () => {
    beforeEach(() => {
      const entrega = makeEntrega()
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
    })

    it("muestra el titulo de la TP", async () => {
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("exercise-list-view")).toBeDefined()
      })
      expect(screen.getByText("Funciones basicas")).toBeDefined()
    })

    it("muestra la lista de ejercicios ordenada", async () => {
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ejercicios-list")).toBeDefined()
      })
      expect(screen.getByTestId("ejercicio-item-1")).toBeDefined()
      expect(screen.getByTestId("ejercicio-item-2")).toBeDefined()
    })
  })

  describe("progreso de ejercicios", () => {
    it("muestra barra de progreso con 0/2 completados", async () => {
      const entrega = makeEntrega()
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("entrega-progress")).toBeDefined()
      })
      expect(screen.getByText("0/2")).toBeDefined()
    })

    it("muestra barra de progreso con 1/2 completados", async () => {
      const entrega = makeEntrega({
        ejercicio_estados: [
          {
            ejercicio_id: null,
            orden: 1,
            completado: true,
            episode_id: "ep-1",
            completado_at: "2026-05-06T11:00:00Z",
          },
          {
            ejercicio_id: null,
            orden: 2,
            completado: false,
            episode_id: null,
            completado_at: null,
          },
        ],
      })
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByText("1/2")).toBeDefined()
      })
    })
  })

  describe("secuencialidad de ejercicios", () => {
    it("el ejercicio 2 esta bloqueado cuando el 1 no esta completado", async () => {
      const entrega = makeEntrega()
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ejercicios-list")).toBeDefined()
      })
      // Ejercicio 2 bloqueado — no debe tener boton de start
      expect(screen.queryByTestId("ejercicio-start-2")).toBeNull()
    })

    // Pedido 22/12: el docente asignado (o un admin) que prueba el TP con
    // "Ver como alumno" abre los ejercicios en cualquier orden. Lo decide el
    // servidor (GET /episodes/orden-libre); la lista solo no dibuja el candado.
    it("con orden libre el ejercicio 2 se puede empezar sin completar el 1", async () => {
      const entrega = makeEntrega()
      setupFetchMock({
        "/orden-libre": () => ({ orden_libre: true }),
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      render(
        <ExerciseListView
          tarea={makeTarea()}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ejercicio-start-2")).toBeDefined()
      })
      expect(screen.getByTestId("ejercicio-start-1")).toBeDefined()
    })

    it("si el servidor dice que no, o falla, el candado queda", async () => {
      const entrega = makeEntrega()
      setupFetchMock({
        "/orden-libre": { ok: false, status: 500, body: () => ({}) },
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      render(
        <ExerciseListView
          tarea={makeTarea()}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ejercicio-start-1")).toBeDefined()
      })
      expect(screen.queryByTestId("ejercicio-start-2")).toBeNull()
    })

    it("muestra boton de empezar en ejercicio 1", async () => {
      const entrega = makeEntrega()
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ejercicio-start-1")).toBeDefined()
      })
    })

    it("click en ejercicio disponible llama onSelectEjercicio con el orden correcto", async () => {
      const entrega = makeEntrega()
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      const tarea = makeTarea()
      const onSelectEjercicio = vi.fn()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={onSelectEjercicio}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ejercicio-start-1")).toBeDefined()
      })
      fireEvent.click(screen.getByTestId("ejercicio-start-1"))
      expect(onSelectEjercicio).toHaveBeenCalledWith(
        tarea,
        { id: "ejejejej-0001-0001-0001-000000000001", orden: 1 },
        ENTREGA_ID,
      )
    })
  })

  describe("boton Entregar TP", () => {
    it("NO muestra el boton cuando hay ejercicios incompletos", async () => {
      const entrega = makeEntrega()
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ejercicios-list")).toBeDefined()
      })
      expect(screen.queryByTestId("submit-entrega-btn")).toBeNull()
    })

    it("muestra el boton cuando todos los ejercicios estan completados y estado=draft", async () => {
      const entrega = makeEntrega({
        ejercicio_estados: [
          {
            ejercicio_id: null,
            orden: 1,
            completado: true,
            episode_id: "ep-1",
            completado_at: "2026-05-06T11:00:00Z",
          },
          {
            ejercicio_id: null,
            orden: 2,
            completado: true,
            episode_id: "ep-2",
            completado_at: "2026-05-06T11:30:00Z",
          },
        ],
      })
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("submit-entrega-btn")).toBeDefined()
      })
    })
  })

  describe("descarga de episodio cerrado (ADE-02)", () => {
    function entregaConEjercicio1Completado(): Entrega {
      return makeEntrega({
        ejercicio_estados: [
          {
            ejercicio_id: "ejejejej-0001-0001-0001-000000000001",
            orden: 1,
            completado: true,
            episode_id: "episode-1",
            completado_at: "2026-05-06T11:00:00Z",
          },
          {
            ejercicio_id: null,
            orden: 2,
            completado: false,
            episode_id: null,
            completado_at: null,
          },
        ],
      })
    }

    function stubDescargaBrowser() {
      const createObjectURL = vi.fn(() => "blob:fake-url")
      const revokeObjectURL = vi.fn()
      vi.stubGlobal("URL", { ...URL, createObjectURL, revokeObjectURL })
      let descargado: { filename: string } | null = null
      const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
        this: HTMLAnchorElement,
      ) {
        descargado = { filename: this.download }
      })
      return {
        createObjectURL,
        revokeObjectURL,
        click,
        getDescargado: () => descargado,
      }
    }

    it("descarga el .py del ejercicio 1 con episodio cerrado", async () => {
      const entrega = entregaConEjercicio1Completado()
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
        "/api/v1/episodes/episode-1": () => ({
          episode_id: "episode-1",
          tarea_practica_id: TAREA_ID,
          comision_id: COMISION_ID,
          estado: "closed",
          opened_at: "2026-05-06T10:00:00Z",
          closed_at: "2026-05-06T11:00:00Z",
          last_code_snapshot: "print('hola')",
          messages: [{ role: "user", content: "ayuda", ts: "2026-05-06T10:30:00Z" }],
          notes: [],
          ejercicio_id: "ejejejej-0001-0001-0001-000000000001",
          ejercicio_orden: 1,
        }),
      })
      const browser = stubDescargaBrowser()
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ejercicio-descargar-1")).toBeDefined()
      })
      fireEvent.click(screen.getByTestId("ejercicio-descargar-1"))
      await waitFor(() => {
        expect(browser.click).toHaveBeenCalled()
      })
      expect(browser.createObjectURL).toHaveBeenCalledTimes(1)
      expect(browser.revokeObjectURL).toHaveBeenCalledWith("blob:fake-url")
      expect(browser.getDescargado()?.filename).toBe("suma.py")
    })

    it("descarga el .java cuando el ejercicio tiene language=java (precede a la TP)", async () => {
      const pairsJava = makePairs()
      const primero = pairsJava[0]
      if (!primero) throw new Error("fixture invalida")
      primero.ejercicio.language = "java"
      const entrega = entregaConEjercicio1Completado()
      setupFetchMock({
        "/ejercicios": () => pairsJava,
        "/api/v1/entregas": () => entrega,
        "/api/v1/episodes/episode-1": () => ({
          episode_id: "episode-1",
          tarea_practica_id: TAREA_ID,
          comision_id: COMISION_ID,
          estado: "closed",
          opened_at: "2026-05-06T10:00:00Z",
          closed_at: "2026-05-06T11:00:00Z",
          last_code_snapshot: "System.out.println(1);",
          messages: [],
          notes: [],
          ejercicio_id: "ejejejej-0001-0001-0001-000000000001",
          ejercicio_orden: 1,
        }),
      })
      const browser = stubDescargaBrowser()
      // La TP no declara language — la precedencia tiene que resolver por el
      // ejercicio (java), no caer al default (python).
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ejercicio-descargar-1")).toBeDefined()
      })
      fireEvent.click(screen.getByTestId("ejercicio-descargar-1"))
      await waitFor(() => {
        expect(browser.click).toHaveBeenCalled()
      })
      expect(browser.getDescargado()?.filename).toBe("suma.java")
    })

    it("muestra error sin romper la lista cuando falla la carga del episodio", async () => {
      const entrega = entregaConEjercicio1Completado()
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
        "/api/v1/episodes/episode-1": { ok: false, status: 500, body: () => ({}) },
      })
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ejercicio-descargar-1")).toBeDefined()
      })
      fireEvent.click(screen.getByTestId("ejercicio-descargar-1"))
      await waitFor(() => {
        expect(screen.getByTestId("descarga-error")).toBeDefined()
      })
      // La lista sigue viva: el ejercicio 2 no desaparecio por el error del 1.
      expect(screen.getByTestId("ejercicio-item-2")).toBeDefined()
    })
  })

  describe("badges de estado de entrega", () => {
    it("muestra badge 'Entregada' cuando estado=submitted", async () => {
      const entrega = makeEntrega({ estado: "submitted" })
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      const tarea = makeTarea()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={vi.fn()}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("entrega-estado-badge")).toBeDefined()
      })
      expect(screen.getByText("Entregada")).toBeDefined()
    })

    it("muestra boton Ver calificacion cuando estado=graded", async () => {
      const entrega = makeEntrega({
        estado: "graded",
        ejercicio_estados: [
          {
            ejercicio_id: null,
            orden: 1,
            completado: true,
            episode_id: "ep-1",
            completado_at: "2026-05-06T11:00:00Z",
          },
          {
            ejercicio_id: null,
            orden: 2,
            completado: true,
            episode_id: "ep-2",
            completado_at: "2026-05-06T11:30:00Z",
          },
        ],
      })
      setupFetchMock({
        "/ejercicios": () => makePairs(),
        "/api/v1/entregas": () => entrega,
      })
      const tarea = makeTarea()
      const onViewGrade = vi.fn()
      render(
        <ExerciseListView
          tarea={tarea}
          comisionId={COMISION_ID}
          onSelectEjercicio={vi.fn()}
          onViewGrade={onViewGrade}
          onBack={vi.fn()}
        />,
        { wrapper: ConfirmProvider },
      )
      await waitFor(() => {
        expect(screen.getByTestId("ver-calificacion-btn")).toBeDefined()
      })
      fireEvent.click(screen.getByTestId("ver-calificacion-btn"))
      expect(onViewGrade).toHaveBeenCalledWith(entrega)
    })
  })
})
