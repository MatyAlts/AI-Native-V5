// La politica de contenido no permite eval: zod no tiene que intentar compilar
// validadores en tiempo de ejecucion (usa su camino sin generar codigo).
import { z } from "zod"

z.config({ jitless: true })
