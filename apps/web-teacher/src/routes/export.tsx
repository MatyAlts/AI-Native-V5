import { createFileRoute } from "@tanstack/react-router"
import { z } from "zod"
import { ExportView } from "../views/ExportView"

const searchSchema = z.object({
  comisionId: z.guid().optional(),
})

export const Route = createFileRoute("/export")({
  validateSearch: searchSchema,
  component: function ExportRoute() {
    const { getToken } = Route.useRouteContext()
    const { comisionId } = Route.useSearch()
    // `key`: la vista lee la comisión sólo al montar. Sin esto, al cambiarla en
    // el encabezado se seguían bajando los datos de la anterior (HU-115).
    return (
      <ExportView
        key={comisionId ?? ""}
        getToken={getToken}
        {...(comisionId ? { comisionIdDefault: comisionId } : {})}
      />
    )
  },
})
