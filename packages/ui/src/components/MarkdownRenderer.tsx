/**
 * Renderer simple de markdown para enunciados de TPs y otros textos largos.
 *
 * Usa `react-markdown` + `remark-gfm` (tablas, strikethrough, task lists, etc.).
 * No depende de `@tailwindcss/typography`: aplicamos estilos manuales con
 * selectores de Tailwind sobre el wrapper, así no introducimos plugins nuevos.
 *
 * Seguridad: react-markdown NO renderiza HTML embebido por default — escapea
 * cualquier `<script>` o atributo peligroso. Si en el futuro alguien habilita
 * `rehype-raw`, revisar XSS.
 *
 * Un bloque ```diagrama (HU-031) se dibuja como diagrama de flujo de PSeInt
 * en vez de mostrarse como código: el pseudocódigo del bloque no se ve.
 */
import ReactMarkdown, { type Components, type ExtraProps } from "react-markdown"
import remarkGfm from "remark-gfm"
import { DiagramaFlujo } from "./DiagramaFlujo"

interface Props {
  content: string
  className?: string
}

const proseClasses = [
  "text-sm",
  "leading-relaxed",
  "[&>*+*]:mt-2",
  "[&_h1]:text-lg",
  "[&_h1]:font-semibold",
  "[&_h1]:mt-4",
  "[&_h2]:text-base",
  "[&_h2]:font-semibold",
  "[&_h2]:mt-3",
  "[&_h3]:text-sm",
  "[&_h3]:font-semibold",
  "[&_h3]:mt-3",
  "[&_p]:my-2",
  "[&_ul]:list-disc",
  "[&_ul]:pl-5",
  "[&_ol]:list-decimal",
  "[&_ol]:pl-5",
  "[&_li]:my-1",
  "[&_a]:text-accent-brand",
  "[&_a]:underline",
  "[&_a:hover]:text-accent-brand-deep",
  "[&_strong]:font-semibold",
  "[&_em]:italic",
  "[&_blockquote]:border-l-4",
  "[&_blockquote]:border-border-strong",
  "[&_blockquote]:pl-3",
  "[&_blockquote]:italic",
  "[&_blockquote]:text-muted",
  "[&_table]:w-full",
  "[&_table]:border-collapse",
  "[&_th]:border",
  "[&_th]:border-border",
  "[&_th]:px-2",
  "[&_th]:py-1",
  "[&_th]:bg-surface-alt",
  "[&_th]:text-ink",
  "[&_td]:border",
  "[&_td]:border-border",
  "[&_td]:px-2",
  "[&_td]:py-1",
  "[&_hr]:my-3",
  "[&_hr]:border-border-soft",
].join(" ")

/**
 * Fuera del componente, a propósito: si el mapa se arma en cada render,
 * `pre` es una función nueva cada vez y React la toma como otro componente:
 * desmonta y vuelve a montar el diagrama, y el scroll horizontal que el
 * usuario movió vuelve a la izquierda con cualquier re-render del padre.
 */
const COMPONENTES: Components = {
  // HU-031: react-markdown pasa un bloque por `code` DENTRO de `pre`.
  // Se intercepta en `pre` para no dejar un `<pre>` vacío alrededor
  // del diagrama.
  pre: ({ node, children, ...props }) => {
    const fuente = fuenteDeDiagrama(node)
    if (fuente !== null) return <DiagramaFlujo fuente={fuente} className="my-3" />
    return <pre {...props}>{children}</pre>
  },
  // Las imagenes remotas no se cargan: se muestran como enlace.
  img: ({ src, alt }) =>
    typeof src === "string" && src ? (
      <a href={src} target="_blank" rel="noopener noreferrer" className="underline">
        {alt || src}
      </a>
    ) : null,
  // Override code para distinguir bloque vs inline.
  code: ({ className, children, ...props }) => {
    const match = /language-(\w+)/.exec(className ?? "")
    return match ? (
      <pre className="bg-sidebar-bg text-sidebar-text p-3 rounded-md text-xs overflow-x-auto font-mono">
        <code {...props}>{children}</code>
      </pre>
    ) : (
      <code
        className="bg-surface-alt text-ink px-1.5 py-0.5 rounded text-[0.8em] font-mono border border-border-soft"
        {...props}
      >
        {children}
      </code>
    )
  },
}

export function MarkdownRenderer({ content, className }: Props) {
  return (
    <div className={`${proseClasses} ${className ?? ""}`}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={COMPONENTES}>
        {content}
      </ReactMarkdown>
    </div>
  )
}

/** El texto de un bloque ```diagrama, o `null` si el `pre` es otra cosa. */
function fuenteDeDiagrama(node: ExtraProps["node"]): string | null {
  const code = node?.children[0]
  if (!code || code.type !== "element" || code.tagName !== "code") return null
  const clases = code.properties?.className
  if (!Array.isArray(clases) || !clases.includes("language-diagrama")) return null
  return code.children.map((c) => (c.type === "text" ? c.value : "")).join("")
}
