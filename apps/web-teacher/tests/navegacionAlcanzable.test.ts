/**
 * Toda ruta del panel tiene que ser ALCANZABLE desde el menu.
 *
 * El 2026-08-28 se descubrio que `/activeia` —la pantalla donde el docente
 * conecta su cuenta de Active-IA y sincroniza rubricas, o sea la que habilita
 * el boton "Corregir con IA"— existia completa, ruteada y con su formulario,
 * pero **no figuraba en ninguno de los 16 items del sidebar**. Solo se llegaba
 * escribiendo la URL a mano.
 *
 * Nadie la habia usado nunca. No porque estuviera rota: porque no tenia
 * puerta. Eso explica que la doc dijera que jamas se sincronizo una rubrica
 * con Active-IA — se leia como "falta la cuenta" y era ademas "no se podia
 * entrar".
 *
 * Lo que hace a este bug interesante es que la suite tenia ~300 tests del
 * panel y ninguno lo veia. Todos prueban que una vista FUNCIONA; ninguno
 * preguntaba si se puede LLEGAR. Un menu es de las pocas cosas que se
 * verifican mirando, y por eso lo encontro un humano usando la app.
 *
 * HU-075 (ajustes de la demo del 01/12): `/activeia` ya no existe. El motor
 * de correccion es el propio (`CORRECCION_MOTOR=nativa`) y la pantalla se
 * borro junto con su item, asi que el caso puntual que pedia verla en el menu
 * se fue con ella. La clase de bug la sigue cubriendo el primer test.
 *
 * Este test cierra esa clase entera: si mañana alguien agrega una ruta y se
 * olvida del item, se entera acá y no tres meses despues.
 */
import { readFileSync, readdirSync, statSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { describe, expect, it } from "vitest"
import { NAV_GROUPS } from "../src/routes/__root"

const RUTAS_DIR = join(dirname(fileURLToPath(import.meta.url)), "../src/routes")

/**
 * Rutas que NO van al menu, cada una con su motivo.
 *
 * La lista es explicita a proposito: agregar algo acá obliga a escribir por
 * que, y eso es justo lo que no paso con `/activeia`. Un `.filter()` generico
 * la habria tragado en silencio.
 */
const FUERA_DEL_MENU: Record<string, string> = {
  __root: "es el layout, no una pantalla",
  index: "es la home; entra por 'Mis comisiones'",
  "episode-timeline": "detalle de UN episodio: se llega desde Progresion, no del menu",
  // Corregido por cibse-codificacion-ciega (11.9): decia "se llega desde Codificacion",
  // pero ninguna pantalla enlaza a /kappa (verificado con rg sobre src/ el 04/11/2026).
  kappa:
    "calibracion kappa del piloto (lote sintetico, o ?comisionId= para episodios reales): ninguna pantalla la enlaza, se abre por URL",
  "interrater-admin":
    "agregado del piloto: se llega desde el aviso de Codificacion y Entrenamiento a docentes sin membresia del estudio",
  templates: "detalle de plantillas: se llega desde Trabajos Practicos",
}

function rutasEnDisco(): string[] {
  return readdirSync(RUTAS_DIR)
    .filter((f) => f.endsWith(".tsx"))
    .map((f) => f.replace(/\.tsx$/, ""))
}

function archivosDe(dir: string): string[] {
  return readdirSync(dir).flatMap((nombre) => {
    const ruta = join(dir, nombre)
    return statSync(ruta).isDirectory() ? archivosDe(ruta) : [ruta]
  })
}

function idsDelMenu(): string[] {
  return NAV_GROUPS.flatMap((g) => g.items.map((i) => i.id))
}

describe("toda ruta del panel es alcanzable desde el menu", () => {
  it("no hay ninguna pantalla sin puerta", () => {
    const enMenu = new Set(idsDelMenu().map((id) => id.replace(/^\//, "")))
    const huerfanas = rutasEnDisco().filter(
      (r) => !enMenu.has(r) && !(r in FUERA_DEL_MENU),
    )
    expect(huerfanas, `rutas sin item en el sidebar (agregalas al menu, o a FUERA_DEL_MENU con el motivo): ${huerfanas.join(", ")}`).toEqual([])
  })

  it("no hay items del menu apuntando a rutas que no existen", () => {
    // La otra mitad: un item cuyo destino se borro es un link roto, y el
    // sintoma (pantalla en blanco) es mas confuso que no tener el item.
    const enDisco = new Set(rutasEnDisco())
    const rotos = idsDelMenu()
      .map((id) => id.replace(/^\//, ""))
      .filter((r) => r !== "" && !enDisco.has(r))
    expect(rotos, `items del menu sin ruta: ${rotos.join(", ")}`).toEqual([])
  })

  it("/interrater-admin tiene la puerta que declara su motivo", () => {
    // Desde cibse-codificacion-ciega la unica entrada al agregado del piloto es el
    // aviso de las secciones del estudio. Si ese enlace se borra, la vista queda sin
    // puerta y el motivo de FUERA_DEL_MENU pasa a mentir.
    const conEnlace = archivosDe(join(RUTAS_DIR, "..")).filter((ruta) =>
      readFileSync(ruta, "utf-8").includes('to="/interrater-admin"'),
    )
    expect(conEnlace.length).toBeGreaterThan(0)
  })

  it("la lista de excepciones no tiene entradas muertas", () => {
    // Una excepcion que ya no corresponde a ninguna ruta es documentacion
    // vencida: dice que algo esta fuera del menu a proposito cuando ese algo
    // ya no existe.
    const enDisco = new Set(rutasEnDisco())
    const muertas = Object.keys(FUERA_DEL_MENU).filter((r) => !enDisco.has(r))
    expect(muertas, `excepciones que ya no existen: ${muertas.join(", ")}`).toEqual([])
  })
})
