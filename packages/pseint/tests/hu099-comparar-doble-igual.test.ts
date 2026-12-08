/**
 * Aceptación HU-099 (orquestador, antes de construir; el constructor no la
 * modifica). Criterios aprobados por Juani el 08/12/2026.
 *
 * Decisión de Juani (08/12/2026), con el perfil de la plataforma:
 *   - se ASIGNA con `<-` o con `=`;
 *   - se COMPARA solo con `==`. Un `=` dentro de una expresión (`Si x = 5`)
 *     es error de sintaxis con un mensaje que dice que se compara con `==`.
 * Es la regla de Python, lo que el alumno ve después en Programación 1.
 *
 * Diseño acordado:
 *   - No hay opción nueva en el perfil: `igualAsigna` pasa a significar «`=`
 *     asigna y `==` compara». PERFIL_OFICIAL no cambia (ahí `=` sigue
 *     comparando, como PSeInt oficial).
 *   - El error lo da el parser, así que vale igual en Ejecutar, Probar, Paso a
 *     paso, Diagrama, verificar sintaxis y el punto de entrada del servidor
 *     (`correrCli`): los dos lados usan este mismo intérprete.
 *   - `VERSION` sube a 1.4.0: cambian qué programas son válidos y el runtime
 *     que queda en el CTR (`pseint-ts-${VERSION}`) tiene que distinguirlo.
 *   - Con la plataforma, el Diagrama dibuja la comparación con `==` (si no,
 *     el rombo `n = 5` y el proceso `n = 5` se ven iguales).
 *
 * Pruebas viejas que asumían `=` para comparar con la plataforma y se adaptan
 * en este mismo commit (las comparaciones pasan a `==`, los esperados no
 * cambian porque PSeInt oficial acepta `==`): ASIGNA_IGUAL de
 * perfil-plataforma.test.ts, los casos 02 y 07 de paridad-plataforma y «las
 * comparaciones» de diagrama-asigna-igual.test.ts.
 *
 * C01  `=` en una comparación es error de sintaxis en su línea, con el mensaje
 *      «Para comparar se usa ==, no =»: en Si, Mientras, Hasta Que, Escribir,
 *      a la derecha de una asignación y combinado con Y / O.
 * C02  `==`, `<>`, `<=`, `>=`, `<` y `>` comparan como antes.
 * C03  Asignar sigue andando con `<-` y con `=` (variable, arreglo, Para).
 * C04  El servidor (`correrCli`) da lo mismo que el navegador: código 101 con
 *      el mensaje para `Si x = 5`, y 0 con `Si x == 5`. VERSION = 1.4.0.
 * C07  El Diagrama de la plataforma dibuja la condición con `==` y la
 *      asignación con `=`.
 * N01  `<=`, `>=` y `<>` no disparan el error nuevo.
 * N02  El `=` de `x = 5` o de `Para i = 1` no se toma como comparación.
 * N03  Con PERFIL_OFICIAL `Si x = 5` sigue siendo válido y compara.
 * N04  `x == 5` como instrucción sigue siendo el error de antes.
 *
 * (C05 y C06, solucionarios y teoría del Pre, se prueban en el repo de
 * contenidos: ejercicios-2027/preu/hu099/aceptacion.)
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { correrCli } from "../src/cli"
import {
  PERFIL_OFICIAL,
  PERFIL_PLATAFORMA,
  VERSION,
  construirDiagramas,
  ejecutarConEntrada,
  verificarSintaxis,
} from "../src/index"

const P = PERFIL_PLATAFORMA
const MENSAJE = /Para comparar se usa ==, no =/

/** Arma un algoritmo con `x` y `b` definidos y el cuerpo dado. */
function prog(cuerpo: string): string {
  return `Algoritmo a
	Definir x, i Como Entero
	Definir b Como Logico
	x = 5
${cuerpo}
FinAlgoritmo
`
}

async function errorDeComparar(fuente: string, linea: number): Promise<void> {
  const r = await ejecutarConEntrada(fuente, "", { perfil: P })
  expect(r.estado, fuente).toBe("error_sintaxis")
  expect(r.error!.linea, fuente).toBe(linea)
  expect(r.error!.mensaje, fuente).toMatch(MENSAJE)
  const v = verificarSintaxis(fuente, P)
  expect(
    v.map((e) => e.linea),
    fuente,
  ).toEqual([linea])
  expect(v[0]!.mensaje).toMatch(MENSAJE)
}

describe("C01 `=` para comparar es error con la plataforma", () => {
  it("en Si", async () => {
    await errorDeComparar(prog('\tSi x = 5 Entonces\n\t\tEscribir "si"\n\tFinSi'), 5)
  })

  it("en SiNo Si anidado y con texto", async () => {
    const f = `Algoritmo a
	Definir nombre Como Cadena
	nombre = "Ana"
	Si nombre <> "" Entonces
		Si nombre = "Ana" Entonces
			Escribir "hola"
		FinSi
	FinSi
FinAlgoritmo
`
    await errorDeComparar(f, 5)
  })

  it("en Mientras", async () => {
    await errorDeComparar(prog("\tMientras x = 5 Hacer\n\t\tx = x + 1\n\tFinMientras"), 5)
  })

  it("en Hasta Que", async () => {
    await errorDeComparar(prog("\tRepetir\n\t\tx = x + 1\n\tHasta Que x = 9"), 7)
  })

  it("en Escribir", async () => {
    await errorDeComparar(prog("\tEscribir x = 5"), 5)
  })

  it("a la derecha de una asignación, con = y con <-", async () => {
    await errorDeComparar(prog("\tb = x = 5"), 5)
    await errorDeComparar(prog("\tb <- x = 5"), 5)
  })

  it("combinado con Y / O y entre paréntesis", async () => {
    await errorDeComparar(prog("\tSi (x > 1) Y (x = 5) Entonces\n\t\tEscribir 1\n\tFinSi"), 5)
    await errorDeComparar(prog("\tSi x == 1 O x = 5 Entonces\n\t\tEscribir 1\n\tFinSi"), 5)
  })

  it("el Diagrama no se dibuja y muestra el mismo error", () => {
    const d = construirDiagramas(prog("\tSi x = 5 Entonces\n\t\tEscribir 1\n\tFinSi"), P)
    expect(d.ok).toBe(false)
    if (d.ok) return
    expect(d.error.mensaje).toMatch(MENSAJE)
  })

  it("el mensaje da el ejemplo con ==", async () => {
    const r = await ejecutarConEntrada(prog("\tSi x = 5 Entonces\n\t\tEscribir 1\n\tFinSi"), "", {
      perfil: P,
    })
    expect(r.estado).toBe("error_sintaxis")
    expect(r.error?.mensaje).toMatch(/==/)
    expect(r.error!.mensaje).toMatch(/Si x == 5 Entonces/)
  })
})

describe("C02 los operadores de comparación andan", () => {
  const COMPARA = `Algoritmo c
	Definir x Como Entero
	Leer x
	Si x == 5 Entonces
		Escribir "igual"
	SiNo
		Escribir "distinto"
	FinSi
	Escribir x <> 5, " ", x <= 5, " ", x >= 5, " ", x < 5, " ", x > 5
	Mientras x == 5 Hacer
		x = x + 1
	FinMientras
	Escribir x
FinAlgoritmo
`
  it("con 5", async () => {
    const r = await ejecutarConEntrada(COMPARA, "5\n", { perfil: P })
    expect(r.estado, JSON.stringify(r.error)).toBe("ok")
    expect(r.salida).toBe("igual\nFALSO VERDADERO VERDADERO FALSO FALSO\n6\n")
  })

  it("con 7", async () => {
    const r = await ejecutarConEntrada(COMPARA, "7\n", { perfil: P })
    expect(r.salida).toBe("distinto\nVERDADERO FALSO VERDADERO FALSO VERDADERO\n7\n")
  })

  it("b = x == 5 guarda el resultado de la comparación", async () => {
    const r = await ejecutarConEntrada(
      prog("\tb = x == 5\n\tEscribir b\n\tb <- x == 4\n\tEscribir b"),
      "",
      {
        perfil: P,
      },
    )
    expect(r.estado, JSON.stringify(r.error)).toBe("ok")
    expect(r.salida).toBe("VERDADERO\nFALSO\n")
  })

  it("Hasta Que con ==", async () => {
    const r = await ejecutarConEntrada(
      prog("\tRepetir\n\t\tx = x + 1\n\tHasta Que x == 8\n\tEscribir x"),
      "",
      {
        perfil: P,
      },
    )
    expect(r.salida).toBe("8\n")
  })
})

describe("C03 asignar sigue andando con <- y con =", () => {
  it("variable, arreglo y Para, de las dos formas", async () => {
    const f = `Algoritmo asigna
	Definir x, z, i Como Entero
	Definir v Como Entero
	Dimension v[3]
	x = 2
	z <- 3
	v[1] = 10
	v[2] <- 20
	Para i = 1 Hasta 2 Hacer
		Escribir v[i]
	FinPara
	Para i <- 1 Hasta 2 Con Paso 1 Hacer
		x = x + i
	FinPara
	Escribir x, " ", z
FinAlgoritmo
`
    const r = await ejecutarConEntrada(f, "", { perfil: P })
    expect(r.estado, JSON.stringify(r.error)).toBe("ok")
    expect(r.salida).toBe("10\n20\n5 3\n")
  })
})

describe("C04 el servidor da lo mismo que el navegador", () => {
  it("Si x = 5: no compila (101) con el mensaje", async () => {
    const cli = await correrCli(prog("\tSi x = 5 Entonces\n\t\tEscribir 1\n\tFinSi"), "")
    expect(cli.codigo).toBe(101)
    expect(cli.stdout).toBe("")
    expect(cli.stderr).toContain("Línea 5")
    expect(cli.stderr).toMatch(MENSAJE)
  })

  it("Si x == 5: anda (0)", async () => {
    const cli = await correrCli(prog('\tSi x == 5 Entonces\n\t\tEscribir "igual"\n\tFinSi'), "")
    expect(cli.codigo).toBe(0)
    expect(cli.stdout).toBe("igual\n")
  })

  it("el runtime sube a pseint-ts-1.4.0", () => {
    expect(VERSION).toBe("1.4.0")
  })
})

describe("C07 el Diagrama de la plataforma distingue asignar de comparar", () => {
  it("la condición va con == y la asignación con =", () => {
    const d = construirDiagramas(prog('\tSi x == 5 Entonces\n\t\tEscribir "si"\n\tFinSi'), P)
    expect(d.ok, JSON.stringify(d)).toBe(true)
    if (!d.ok) return
    const e = d.diagramas[0]!.nodos.map((n) => n.etiqueta)
    expect(e).toContain("x = 5")
    expect(e).toContain("x == 5")
  })

  it("con el perfil oficial el Diagrama queda como estaba", () => {
    const f = `Algoritmo a
	Definir x Como Entero
	x <- 5
	Si x = 5 Entonces
		Escribir "si"
	FinSi
FinAlgoritmo
`
    const d = construirDiagramas(f, PERFIL_OFICIAL)
    expect(d.ok, JSON.stringify(d)).toBe(true)
    if (!d.ok) return
    const e = d.diagramas[0]!.nodos.map((n) => n.etiqueta)
    expect(e).toContain("x <- 5")
    expect(e).toContain("x = 5")
    expect(e).not.toContain("x == 5")
  })
})

describe("N01 <=, >= y <> no disparan el error", () => {
  it("ninguno es error de sintaxis", () => {
    for (const op of ["<=", ">=", "<>"]) {
      const f = prog(`\tSi x ${op} 5 Entonces\n\t\tEscribir 1\n\tFinSi`)
      expect(verificarSintaxis(f, P), op).toEqual([])
    }
  })
})

describe("N02 el = de una asignación no es una comparación", () => {
  it("x = 5 y Para i = 1 no dan el error nuevo", () => {
    expect(
      verificarSintaxis(prog("\tx = 7\n\tPara i = 1 Hasta 3 Hacer\n\t\tx = x + i\n\tFinPara"), P),
    ).toEqual([])
  })
})

describe("N03 el perfil oficial no cambia", () => {
  it("Si x = 5 sigue comparando", async () => {
    const f = `Algoritmo a
	Definir x Como Entero
	x <- 5
	Si x = 5 Entonces
		Escribir "igual"
	FinSi
	Mientras x = 5 Hacer
		x <- x + 1
	FinMientras
	Escribir x
FinAlgoritmo
`
    const r = await ejecutarConEntrada(f, "", { perfil: PERFIL_OFICIAL })
    expect(r.estado, JSON.stringify(r.error)).toBe("ok")
    expect(r.salida).toBe("igual\n6\n")
    const sinPerfil = await ejecutarConEntrada(f, "")
    expect(sinPerfil.salida).toBe("igual\n6\n")
  })

  it("los esperados del corpus por defecto no se tocaron", () => {
    const esperados = JSON.parse(
      readFileSync(join(__dirname, "paridad", "esperados.json"), "utf-8"),
    ) as Record<string, unknown>
    expect(Object.keys(esperados).length).toBe(36)
  })
})

describe("N04 x == 5 como instrucción sigue siendo el error de antes", () => {
  it("dice que == compara y no asigna", () => {
    const v = verificarSintaxis("Algoritmo a\n\tDefinir x Como Entero\n\tx == 5\nFinAlgoritmo\n", P)
    expect(v.map((e) => e.linea)).toEqual([3])
    expect(v[0]!.mensaje).toMatch(/== compara, no asigna/)
    expect(v[0]!.mensaje).not.toMatch(MENSAJE)
  })
})
