export { cn } from "./utils/cn"
export { Button } from "./components/Button"
export {
  Card,
  CardHeader,
  CardContent,
  CardTitle,
  CardDescription,
  CardFooter,
} from "./components/Card"
export { Badge } from "./components/Badge"
export { ErrorBoundary } from "./components/ErrorBoundary"
export { initSentry, type SentryApp, type SentryEnv } from "./sentry"
export { Input } from "./components/Input"
export { Label } from "./components/Label"
export { Sidebar } from "./components/Sidebar"
export type { NavItem, NavGroup, SidebarProps } from "./components/Sidebar"
export { MarkdownRenderer } from "./components/MarkdownRenderer"
export { HtmlAislado, documentoAislado } from "./components/HtmlAislado"
export {
  crearInterpreteAislado,
  documentoInterprete,
  ErrorInterpreteAislado,
  PYODIDE_VERSION,
  urlPyodide,
  type InterpreteAislado,
  type InterpreteAisladoOpciones,
} from "./utils/interpreteAislado"
export { DiagramaFlujo, type DiagramaFlujoProps } from "./components/DiagramaFlujo"
export { ReadonlyField } from "./components/ReadonlyField"
export { Modal } from "./components/Modal"
export { ConfirmProvider, useConfirm } from "./components/ConfirmDialog"
export type { ConfirmOptions } from "./components/ConfirmDialog"
export { HelpButton } from "./components/HelpButton"
export { PageContainer } from "./components/PageContainer"
export { StateMessage } from "./components/StateMessage"
export { EmptyHero } from "./components/EmptyHero"
export { AuditFooter } from "./components/AuditFooter"

export { TourProvider, useTour, useTourOpcional } from "./components/Tour/TourProvider"
export {
  OnboardingProvider,
  useOnboarding,
  useOnboardingProgress,
} from "./components/Tour/OnboardingProvider"
export type {
  TourFlow,
  TourStep,
  TourStatus,
  TourPlacement,
  OnboardingFlow,
  OnboardingHint,
  OnboardingProgress,
} from "./components/Tour/types"

/* === v2 — componentes nuevos para el rediseño "Stack Blue institucional" === */
export { Section } from "./components/Section"
export { KpiCard } from "./components/KpiCard"
export { TrendBadge } from "./components/TrendBadge"
export { HeroStatsPanel } from "./components/HeroStatsPanel"
export type { HeroStat, StatTone, HeroStatsPanelProps } from "./components/HeroStatsPanel"
