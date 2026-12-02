/**
 * Menú lateral del panel docente (HU-075, C01).
 *
 * Es el `Sidebar` de `@platform/ui` con una cosa más: un grupo puede ser
 * `plegable`. «Investigación» arranca plegada (botón con `aria-expanded`) y
 * se despliega sola cuando la ruta actual es una de las suyas, para que el
 * docente vea dónde está parado. Vive acá y no en `@platform/ui` porque la
 * historia es solo del web-teacher.
 *
 * Mismo ancla del tour que el `Sidebar` compartido (`data-tour="nav:<id>"`).
 */
import { ChevronDown, ChevronLeft, ChevronRight, type LucideIcon } from "lucide-react"
import { type ReactNode, useEffect, useState } from "react"

export interface ItemMenu {
  id: string
  label: string
  icon: LucideIcon
}

export interface GrupoMenu {
  label?: string
  items: ItemMenu[]
  /** Arranca plegado; se abre con su botón o al entrar a una de sus rutas. */
  plegable?: boolean
  icon?: LucideIcon
}

interface Props {
  grupos: GrupoMenu[]
  headerLabel: string
  collapsedHeaderLabel: string
  storageKey: string
  activeItemId: string
  onNavigate: (id: string) => void
}

function leerColapsado(storageKey: string): boolean {
  try {
    return window.localStorage.getItem(storageKey) === "1"
  } catch {
    return false
  }
}

export function MenuDocente({
  grupos,
  headerLabel,
  collapsedHeaderLabel,
  storageKey,
  activeItemId,
  onNavigate,
}: Props): ReactNode {
  const [collapsed, setCollapsed] = useState<boolean>(() => leerColapsado(storageKey))

  useEffect(() => {
    try {
      window.localStorage.setItem(storageKey, collapsed ? "1" : "0")
    } catch {
      /* sin localStorage no se recuerda */
    }
  }, [collapsed, storageKey])

  return (
    <aside
      className={`${collapsed ? "w-16" : "w-64"} shrink-0 bg-sidebar-bg text-sidebar-text flex flex-col border-r border-border transition-[width] duration-200`}
      aria-label="Navegación principal"
    >
      <div
        className={`flex items-center ${collapsed ? "justify-center" : "justify-between"} px-4 h-14 border-b border-border-soft`}
      >
        <span className="text-sm font-semibold tracking-tight text-ink">
          {collapsed ? collapsedHeaderLabel : headerLabel}
        </span>
      </div>

      <nav className="flex-1 overflow-y-auto py-4">
        {grupos.map((grupo, idx) => (
          <Grupo
            key={grupo.label ?? `grupo-${idx}`}
            grupo={grupo}
            activeItemId={activeItemId}
            onNavigate={onNavigate}
            collapsed={collapsed}
          />
        ))}
      </nav>

      <div className="border-t border-border-soft p-2">
        <button
          type="button"
          onClick={() => setCollapsed((prev) => !prev)}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg text-muted hover:bg-surface-alt hover:text-ink transition-colors"
          aria-label={collapsed ? "Expandir menú" : "Achicar menú"}
          title={collapsed ? "Expandir menú" : "Achicar menú"}
        >
          {collapsed ? (
            <ChevronRight className="w-4 h-4" aria-hidden="true" />
          ) : (
            <>
              <ChevronLeft className="w-4 h-4" aria-hidden="true" />
              <span className="text-xs">Achicar</span>
            </>
          )}
        </button>
      </div>
    </aside>
  )
}

function Grupo({
  grupo,
  activeItemId,
  onNavigate,
  collapsed,
}: {
  grupo: GrupoMenu
  activeItemId: string
  onNavigate: (id: string) => void
  collapsed: boolean
}) {
  const contieneActiva = grupo.items.some((i) => i.id === activeItemId)
  const [abierto, setAbierto] = useState(contieneActiva)
  useEffect(() => {
    if (contieneActiva) setAbierto(true)
  }, [contieneActiva])

  const listaId = `menu-grupo-${(grupo.label ?? "").replace(/\W+/g, "-").toLowerCase()}`
  const mostrarItems = !grupo.plegable || abierto
  const Icono = grupo.icon

  return (
    <div className="mb-5 last:mb-0">
      {grupo.plegable && grupo.label ? (
        collapsed ? (
          <div className="mx-3 mb-1 border-t border-border-soft" />
        ) : (
          <button
            type="button"
            onClick={() => setAbierto((v) => !v)}
            aria-expanded={abierto}
            aria-controls={listaId}
            className="mx-2 mb-1 flex w-[calc(100%-1rem)] items-center gap-2 rounded-lg px-2 py-1.5 text-[10px] uppercase tracking-[0.1em] font-semibold text-muted hover:bg-surface-alt hover:text-ink transition-colors"
          >
            {Icono && <Icono className="h-3.5 w-3.5" aria-hidden="true" />}
            <span className="flex-1 text-left">{grupo.label}</span>
            <ChevronDown
              aria-hidden="true"
              className={`h-3.5 w-3.5 transition-transform duration-200 ${abierto ? "rotate-180" : ""}`}
            />
          </button>
        )
      ) : (
        grupo.label &&
        (collapsed ? (
          <div className="mx-3 mb-1 border-t border-border-soft" />
        ) : (
          <div className="px-4 mb-1.5 text-[10px] uppercase tracking-[0.1em] font-semibold text-muted">
            {grupo.label}
          </div>
        ))
      )}
      {(mostrarItems || collapsed) && (
        <ul id={listaId} className="space-y-0.5 px-2">
          {grupo.items.map((item) => (
            <li key={item.id}>
              <ItemLink
                item={item}
                active={item.id === activeItemId}
                onNavigate={onNavigate}
                collapsed={collapsed}
              />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function ItemLink({
  item,
  active,
  onNavigate,
  collapsed,
}: {
  item: ItemMenu
  active: boolean
  onNavigate: (id: string) => void
  collapsed: boolean
}) {
  const Icon = item.icon
  return (
    <button
      type="button"
      onClick={() => onNavigate(item.id)}
      data-tour={`nav:${item.id}`}
      className={`group relative flex w-full items-center gap-3 rounded-lg py-2 pr-3 pl-[10px] text-left text-sm transition-colors border-l-2 ${
        active
          ? "bg-accent-brand-soft text-accent-brand-deep font-medium border-accent-brand"
          : "text-body hover:bg-surface-alt hover:text-ink border-transparent"
      } ${collapsed ? "justify-center" : ""}`}
      aria-current={active ? "page" : undefined}
      title={collapsed ? item.label : undefined}
    >
      <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
      {collapsed ? (
        <span className="sr-only">{item.label}</span>
      ) : (
        <span className="truncate">{item.label}</span>
      )}
    </button>
  )
}
