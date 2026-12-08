/**
 * Aceptación HU-059 + HU-061 (orquestador, antes de construir; el constructor
 * no la modifica). Criterios acordados con Juani el 29/11/2026.
 *
 * Decisión de Juani (29/11/2026): en PSeInt, en todas las materias,
 *   - HU-059: las variables SIEMPRE se declaran. Usar una variable sin
 *     `Definir x Como Entero|Real|Caracter|Logico` antes es un error.
 *   - HU-061: `=` también asigna (`x = 5` igual que `x <- 5`), como permite
 *     PSeInt oficial. En una expresión (`Si x = 5`) sigue comparando.
 *
 * Diseño:
 *   - El intérprete suma un perfil con dos opciones:
 *       interface PerfilPseint { forzarDefinir: boolean; igualAsigna: boolean }
 *     y exporta PERFIL_OFICIAL (las dos apagadas: el perfil por defecto de
 *     PSeInt 20250314) y PERFIL_PLATAFORMA (las dos prendidas).
 *   - Todas las entradas lo aceptan: `ejecutar(f, { leer, perfil })`,
 *     `ejecutarConEntrada(f, e, { perfil })`, `crearDepurador(f, { leer, perfil })`,
 *     `construirDiagramas(f, perfil)` y `verificarSintaxis(f, perfil)`. Sin
 *     `perfil` se usa PERFIL_OFICIAL, así la paridad existente (HU-030) sigue
 *     intacta sin tocar sus pruebas ni sus esperados.
 *   - La PLATAFORMA pasa PERFIL_PLATAFORMA en todos lados: Ejecutar, Probar,
 *     Paso a paso, Diagrama (alumno y docente) y el punto de entrada del
 *     servidor (`cli.ts`, que corre dentro de la imagen del sandbox para la
 *     corrección con IA).
 *   - Árbitro: PSeInt oficial 20250314 con `--force_define_vars=1
 *     --overload_equal=1` (opciones de perfil por línea de comandos,
 *     `pseint --help`: «--<opt>=? cambia la opcion <opt> del perfil»). El
 *     corpus `paridad-plataforma/` se generó con
 *     `paridad/generar_esperados.py BINARIO --perfil plataforma`.
 *   - Lo que hace el oficial con `force_define_vars`: es un error de
 *     EJECUCIÓN (ERROR 208 en Leer, 210 al leer el valor, 211 al asignar), en
 *     la línea donde se usa la variable, con lo escrito antes en la salida.
 *     Los parámetros de una función no se definen (definirlos es error 222);
 *     la variable de retorno y las locales sí.
 *
 * C01  `x = 5` asigna con el perfil de la plataforma, en Ejecutar y en Paso a
 *      paso; `Si x = 5 Entonces` sigue comparando.
 * C02  Usar una variable sin Definir es error de ejecución (como el oficial)
 *      con un mensaje claro que nombra la variable y cómo declararla, en la
 *      línea donde se usa; con Definir, anda.
 * C03  Corpus de paridad del perfil de la plataforma (15 casos), generado con
 *      el binario oficial: misma salida byte a byte, mismo tipo y misma línea.
 * C04  Con PERFIL_OFICIAL (o sin perfil) nada cambia: `x = 3` sigue siendo
 *      error de sintaxis y una variable sin Definir sigue andando.
 * C05  El punto de entrada del servidor (`correrCli`, lo que corre el
 *      execution-runner en `node /opt/pseint/run.js`) usa el perfil de la
 *      plataforma, y el runtime sube a `pseint-ts-1.3.0`.
 * C06  PERFIL.md describe el perfil de la plataforma y no dice que `=` no
 *      asigna.
 */
import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { correrCli } from "../src/cli"
import {
  PERFIL_OFICIAL,
  PERFIL_PLATAFORMA,
  type PerfilPseint,
  VERSION,
  construirDiagramas,
  crearDepurador,
  ejecutar,
  ejecutarConEntrada,
  verificarSintaxis,
} from "../src/index"

const P = PERFIL_PLATAFORMA

const ASIGNA_IGUAL = `Algoritmo asigna
	Definir x Como Entero
	x = 5
	Si x == 5 Entonces
		Escribir "igual"
	SiNo
		Escribir "distinto"
	FinSi
	Escribir x
FinAlgoritmo
`

const SIN_DEFINIR = `Algoritmo notas
	Definir suma Como Entero
	Escribir "Cuantas notas?"
	Leer cantidad
	suma <- cantidad * 2
	Escribir suma
FinAlgoritmo
`

const CON_DEFINIR = SIN_DEFINIR.replace(
  "Definir suma Como Entero",
  "Definir suma, cantidad Como Entero",
)

/** Corre el Paso a paso hasta el final, contestando los Leer con `datos`. */
async function pasoAPaso(fuente: string, datos: string[] = [], perfil?: PerfilPseint) {
  let i = 0
  const r = crearDepurador(fuente, { leer: () => datos[i++] ?? "", ...(perfil ? { perfil } : {}) })
  expect(r.ok, JSON.stringify(r)).toBe(true)
  if (!r.ok) throw new Error("no se creó el depurador")
  let e = r.depurador.estado()
  let vueltas = 0
  while (!e.terminado && vueltas++ < 10_000) e = await r.depurador.paso()
  expect(e.terminado).toBe(true)
  return e.resultado!
}

function mensajeSinDefinir(nombre: string, mensaje: string) {
  expect(mensaje).toContain(`La variable ${nombre} se usa sin definir`)
  expect(mensaje).toContain(`Definir ${nombre} Como Entero`)
  // HU-086 (03/12/2026): el aviso sugiere Cadena para texto (Caracter sigue andando).
  for (const tipo of ["Real", "Cadena", "Logico"]) expect(mensaje).toContain(tipo)
}

describe("perfiles exportados", () => {
  it("PERFIL_PLATAFORMA prende las dos opciones y PERFIL_OFICIAL las apaga", () => {
    expect(PERFIL_PLATAFORMA).toEqual({ forzarDefinir: true, igualAsigna: true })
    expect(PERFIL_OFICIAL).toEqual({ forzarDefinir: false, igualAsigna: false })
  })
})

describe("C01 `=` asigna con el perfil de la plataforma", () => {
  it("en Ejecutar (entrada por adelantado)", async () => {
    const r = await ejecutarConEntrada(ASIGNA_IGUAL, "", { perfil: P })
    expect(r.estado).toBe("ok")
    expect(r.salida).toBe("igual\n5\n")
  })

  it("en Ejecutar con Leer interactivo", async () => {
    const fuente = `Algoritmo eco
	Definir n, m Como Entero
	Leer n
	m = n + 1
	Escribir m
FinAlgoritmo
`
    const r = await ejecutar(fuente, { leer: () => "41", perfil: P })
    expect(r.estado).toBe("ok")
    expect(r.salida).toBe("42\n")
  })

  it("en Paso a paso, con el mismo resultado que Ejecutar", async () => {
    const r = await pasoAPaso(ASIGNA_IGUAL, [], P)
    expect(r.estado).toBe("ok")
    expect(r.salida).toBe("igual\n5\n")
  })

  it("`Si x == 5` compara: con otro valor toma el SiNo (HU-099: con la plataforma se compara con ==)", async () => {
    const r = await ejecutarConEntrada(ASIGNA_IGUAL.replace("x = 5\n\tSi", "x = 4\n\tSi"), "", {
      perfil: P,
    })
    expect(r.salida).toBe("distinto\n4\n")
  })

  it("verificar sintaxis y Diagrama aceptan `x = 5` y lo dibujan como proceso", () => {
    expect(verificarSintaxis(ASIGNA_IGUAL, P)).toEqual([])
    const d = construirDiagramas(ASIGNA_IGUAL, P)
    expect(d.ok, JSON.stringify(d)).toBe(true)
    if (!d.ok) return
    const linea3 = d.diagramas[0]!.nodos.filter((n) => n.linea === 3)
    expect(linea3.map((n) => n.tipo)).toEqual(["proceso"])
  })

  it("una instrucción que es sólo una comparación sigue siendo error de sintaxis", () => {
    const errores = verificarSintaxis(
      "Algoritmo a\n\tDefinir x Como Entero\n\tx == 5\nFinAlgoritmo\n",
      P,
    )
    expect(errores.map((e) => e.linea)).toEqual([3])
  })
})

describe("C02 usar una variable sin Definir es un error claro", () => {
  it("Ejecutar: error de ejecución en la línea del Leer, con lo escrito antes", async () => {
    const r = await ejecutarConEntrada(SIN_DEFINIR, "4\n", { perfil: P })
    expect(r.estado).toBe("error_ejecucion")
    expect(r.salida).toBe("Cuantas notas?\n")
    expect(r.error!.linea).toBe(4)
    mensajeSinDefinir("cantidad", r.error!.mensaje)
  })

  it("el mensaje nombra la variable como la escribió el alumno", async () => {
    const r = await ejecutarConEntrada("Algoritmo a\n\tTotalVentas <- 3\nFinAlgoritmo\n", "", {
      perfil: P,
    })
    expect(r.estado).toBe("error_ejecucion")
    expect(r.error!.linea).toBe(2)
    mensajeSinDefinir("TotalVentas", r.error!.mensaje)
  })

  it("Paso a paso: el mismo error en la misma línea", async () => {
    const r = await pasoAPaso(SIN_DEFINIR, ["4"], P)
    expect(r.estado).toBe("error_ejecucion")
    expect(r.error!.linea).toBe(4)
    mensajeSinDefinir("cantidad", r.error!.mensaje)
  })

  it("no es error de sintaxis: verificar sintaxis no lo marca y el Diagrama se dibuja", () => {
    expect(verificarSintaxis(SIN_DEFINIR, P)).toEqual([])
    expect(construirDiagramas(SIN_DEFINIR, P).ok).toBe(true)
  })

  it("con Definir, anda", async () => {
    const r = await ejecutarConEntrada(CON_DEFINIR, "4\n", { perfil: P })
    expect(r.estado).toBe("ok")
    expect(r.salida).toBe("Cuantas notas?\n8\n")
  })

  it("una rama que no se ejecuta no da error (es de ejecución, como el oficial)", async () => {
    const fuente =
      "Algoritmo a\n\tDefinir n Como Entero\n\tn = 1\n\tSi n > 5 Entonces\n\t\tfantasma <- 1\n\tFinSi\n\tEscribir n\nFinAlgoritmo\n"
    const r = await ejecutarConEntrada(fuente, "", { perfil: P })
    expect(r.estado).toBe("ok")
    expect(r.salida).toBe("1\n")
  })
})

// ── C03 / C04: paridad con PSeInt oficial ────────────────────────────────────

interface Esperado {
  tipo: "ok" | "error_sintaxis" | "error_ejecucion"
  linea: number | null
  codigo_pseint: number | null
  salida: string
}

function corpus(carpeta: string) {
  const dir = join(__dirname, carpeta)
  const casos = join(dir, "casos")
  const esperados = JSON.parse(readFileSync(join(dir, "esperados.json"), "utf-8")) as Record<
    string,
    Esperado
  >
  const nombres = readdirSync(casos)
    .filter((f) => f.endsWith(".psc"))
    .map((f) => f.replace(/\.psc$/, ""))
    .sort()
  const fuente = (n: string) => readFileSync(join(casos, `${n}.psc`), "utf-8")
  const entrada = (n: string) => {
    try {
      return readFileSync(join(casos, `${n}.entrada`), "utf-8")
    } catch {
      return ""
    }
  }
  return { esperados, nombres, fuente, entrada }
}

describe("C03 paridad con PSeInt oficial, perfil de la plataforma", () => {
  const { esperados, nombres, fuente, entrada } = corpus("paridad-plataforma")

  it("el corpus tiene entre 8 y 15 casos, cada uno con su esperado", () => {
    expect(nombres.length).toBeGreaterThanOrEqual(8)
    expect(nombres.length).toBeLessThanOrEqual(15)
    for (const n of nombres) expect(esperados[n], n).toBeDefined()
  })

  it("cubre lo acordado: asignar y comparar con =, sin Definir leída, asignada, en Leer, en Para, arreglos y funciones", () => {
    const tipos = Object.fromEntries(nombres.map((n) => [n, esperados[n]!.tipo]))
    expect(tipos["01-asigna-con-igual"]).toBe("ok")
    expect(tipos["02-igual-compara"]).toBe("ok")
    expect(tipos["06-sin-definir-leida"]).toBe("error_ejecucion")
    expect(tipos["07-sin-definir-asignada"]).toBe("error_ejecucion")
    expect(tipos["08-leer-sin-definir"]).toBe("error_ejecucion")
    expect(tipos["09-para-sin-definir"]).toBe("error_ejecucion")
    expect(tipos["11-arreglo-definido"]).toBe("ok")
    expect(tipos["13-funcion-con-parametros"]).toBe("ok")
  })

  for (const nombre of nombres) {
    it(nombre, async () => {
      const esperado = esperados[nombre]!
      const r = await ejecutarConEntrada(fuente(nombre), entrada(nombre), { perfil: P })
      expect(r.estado, `estado de ${nombre}`).toBe(esperado.tipo)
      expect(r.salida, `salida de ${nombre}`).toBe(esperado.salida)
      if (esperado.tipo === "ok") {
        expect(r.error).toBeNull()
      } else {
        expect(r.error!.linea, `línea del error de ${nombre}`).toBe(esperado.linea)
        if ([208, 210, 211].includes(esperado.codigo_pseint!)) {
          expect(r.error!.mensaje, `mensaje de ${nombre}`).toMatch(/se usa sin definir/)
        }
      }
    })

    it(`${nombre}: el Paso a paso llega al mismo resultado`, async () => {
      const esperado = esperados[nombre]!
      const datos = entrada(nombre)
        .split("\n")
        .filter((l) => l !== "")
      const r = await pasoAPaso(fuente(nombre), datos, P)
      expect(r.estado).toBe(esperado.tipo)
      expect(r.salida).toBe(esperado.salida)
      expect(r.error?.linea ?? null).toBe(esperado.linea)
    })
  }
})

describe("C04 el perfil oficial no cambia", () => {
  it("sin perfil y con PERFIL_OFICIAL, `x = 3` sigue siendo error de sintaxis", async () => {
    const fuente = "Algoritmo a\n\tx = 3\nFinAlgoritmo\n"
    expect(verificarSintaxis(fuente).map((e) => e.linea)).toEqual([2])
    expect(verificarSintaxis(fuente, PERFIL_OFICIAL).map((e) => e.linea)).toEqual([2])
    expect((await ejecutarConEntrada(fuente, "")).estado).toBe("error_sintaxis")
    expect((await ejecutarConEntrada(fuente, "", { perfil: PERFIL_OFICIAL })).estado).toBe(
      "error_sintaxis",
    )
  })

  it("sin perfil, una variable sin Definir sigue andando", async () => {
    const r = await ejecutarConEntrada(SIN_DEFINIR, "4\n")
    expect(r.estado).toBe("ok")
    expect(r.salida).toBe("Cuantas notas?\n8\n")
  })

  it("el corpus de la plataforma corrido con el perfil oficial da otra cosa (el perfil importa)", async () => {
    const { fuente } = corpus("paridad-plataforma")
    expect(
      (await ejecutarConEntrada(fuente("01-asigna-con-igual"), "", { perfil: PERFIL_OFICIAL }))
        .estado,
    ).toBe("error_sintaxis")
    expect((await ejecutarConEntrada(fuente("15-subproceso-local-sin-definir"), "")).estado).toBe(
      "ok",
    )
  })

  it("los esperados del corpus por defecto no se tocaron (siguen pidiendo `=` como error)", () => {
    const { esperados } = corpus("paridad")
    expect(Object.keys(esperados).length).toBe(36)
    expect(esperados["34-sintaxis-asignar-igual"]!.tipo).toBe("error_sintaxis")
  })
})

describe("C05 el servidor corre con el perfil de la plataforma", () => {
  it("`x = 5` asigna en el punto de entrada del sandbox", async () => {
    const cli = await correrCli(ASIGNA_IGUAL, "")
    expect(cli.codigo).toBe(0)
    expect(cli.stdout).toBe("igual\n5\n")
  })

  it("una variable sin Definir es error de ejecución (código 1) con el mensaje claro", async () => {
    const cli = await correrCli(SIN_DEFINIR, "4\n")
    expect(cli.codigo).toBe(1)
    expect(cli.stdout).toBe("Cuantas notas?\n")
    expect(cli.stderr).toContain("Línea 4")
    mensajeSinDefinir("cantidad", cli.stderr)
  })

  it("lo mismo que el navegador con PERFIL_PLATAFORMA", async () => {
    const cli = await correrCli(CON_DEFINIR, "4\n")
    const nav = await ejecutarConEntrada(CON_DEFINIR, "4\n", { perfil: P })
    expect(cli.codigo).toBe(0)
    expect(cli.stdout).toBe(nav.salida)
  })

  it("el runtime del CTR distingue el intérprete nuevo: pseint-ts-1.4.0 (HU-099 subió desde 1.3.0)", () => {
    expect(VERSION).toBe("1.4.0")
  })
})

describe("C06 PERFIL.md describe el perfil de la plataforma", () => {
  const perfil = readFileSync(join(__dirname, "..", "PERFIL.md"), "utf-8")
  const plano = perfil.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "")

  it("nombra el perfil de la plataforma y sus dos opciones del oficial", () => {
    expect(plano).toContain("perfil de la plataforma")
    expect(perfil).toContain("force_define_vars")
    expect(perfil).toContain("overload_equal")
    expect(perfil).toContain("PERFIL_PLATAFORMA")
  })

  it("dice que hay que declarar con Definir y que `=` también asigna", () => {
    expect(plano).toMatch(/definir[^\n]{0,40}obligatori/)
    expect(plano).toContain("tambien asigna")
  })

  it("no queda ninguna frase que diga que `=` no asigna", () => {
    expect(plano).not.toMatch(/`?=`?\*{0,2} no asigna/)
    expect(plano).not.toContain("se usa <-, no =")
  })
})
