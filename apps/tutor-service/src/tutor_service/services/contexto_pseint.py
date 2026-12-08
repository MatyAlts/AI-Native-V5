"""Guía del tutor para ejercicios en PSeInt (HU-034).

El prompt del tutor no se toca (coautoría Ana Garis, intacto byte a byte): esta
guía se suma al CONTEXTO del ejercicio que arma
`TutorCore._build_ejercicio_context`, igual que `tutor_rules` o el banco
socrático (ADR-048), y sólo cuando el ejercicio o la TP declaran
`language == "pseint"`. Para cualquier otro lenguaje el contexto queda idéntico.

Versión de la guía: `CONTEXTO_PSEINT_VERSION`. Cualquier cambio del texto sube
la versión (semver) para que quede trazable; el LLM no la ve.
"""

from __future__ import annotations

# 1.0.0 (24/11/2026, HU-034): primera versión de la guía.
# 1.1.0 (25/11/2026, HU-042): suma la referencia breve de cómo se comporta el
#   intérprete de la plataforma (Escribir, Leer, `/`, `+` con textos), tomada
#   de `packages/pseint/PERFIL.md`. En producción el tutor afirmó que las comas
#   de `Escribir` separan con espacio, y es falso.
# 1.2.0 (29/11/2026, HU-054): suma la ficha cerrada de lo que existe en PSeInt
#   (funciones con su cantidad de datos, decimales con punto, `Para` incluye el
#   final, `+` concatena, sinónimos de Escribir, reservadas) y el Paso a paso
#   en ciclos. El informe de testing corrida-01 (28/11) lo vio inventar
#   funciones de redondeo con dos datos, decimales con coma y un `Hasta` que no
#   llega al final. Cada hecho se verificó corriendo `packages/pseint`.
# 1.3.0 (30/11/2026, HU-059 + HU-061): la plataforma corre PSeInt con su
#   propio perfil (`PERFIL_PLATAFORMA` de `packages/pseint`, el oficial con
#   `--force_define_vars=1 --overload_equal=1`): `Definir` es obligatorio y
#   `=` también asigna. Sale la regla «la asignación es con `<-` (`=`
#   compara)» de la 1.2.0, que ahora sería falsa, y la mención al perfil
#   oficial 20250314.
# 1.4.0 (30/11/2026, HU-064): suma la regla propia «Nunca le digas que `=`
#   está mal para asignar». En la corrida 02 de testing (tutor v1.12.0) el
#   tutor le marcó `=` como error a quien asignaba con `=`, aunque la
#   plataforma lo acepta (HU-061).
# 1.5.0 (30/11/2026, HU-070): suma a la ficha tres hechos verificados con el
#   intérprete de la plataforma: cada `Definir` lleva un solo tipo, los
#   nombres de variable pueden llevar tildes y ñ, y después de `Entonces` o
#   `Hacer` no van dos puntos. En la corrida 03 de testing (tutor v1.12.1) el
#   tutor enseñó `Definir edad, precio Como Entero, Real`, dijo que los
#   nombres no pueden tener tildes y pidió dos puntos después de `Si`.
# 1.6.0 (01/12/2026, HU-074): recibe las reglas de PSeInt que salen del prompt
#   del tutor v1.13.0 (el prompt ya no nombra PSeInt): la sintaxis de Python
#   se señala directo, decide el intérprete de esta plataforma, con `=` los
#   dos andan y no se pide cambiarlo, dictar incluye la línea `Definir` y la
#   condición completa, y en `Segun` cada opción y `De Otro Modo` llevan dos
#   puntos (verificado con el intérprete: sin ellos da «Falta : después de De
#   Otro Modo»). Además (01/12, corrida 04): sale la fórmula de redondeo a
#   decimales, que chocaba con «no dictar la fórmula», y el Paso a paso dice
#   que se avanza con «Siguiente paso», no con «Ejecutar».
# 1.7.0 (03/12/2026, HU-086): para texto la guía sugiere `Cadena`, no
#   `Caracter`: es lo que enseña la cátedra (reunión docente del 03/12, pedido
#   de Neyén). Aclara que `Caracter` también anda (el intérprete trata las dos
#   palabras igual) para que el tutor no lo marque como error.
# 1.8.0 (08/12/2026, HU-099): con el perfil de la plataforma se compara solo
#   con `==` (decisión de cátedra de Juani, PR #227; `packages/pseint` 1.4.0):
#   `Si x = 5 Entonces` es error de sintaxis. Sale «dentro de una condición `=`
#   compara (`Si x = 5 Entonces`)», que ahora sería falso, y el tutor señala
#   directo el `=` en una comparación. Asignar con `=` sigue sin corregirse.
#   Revisado y aprobado por Ana Garis (08/12/2026).
CONTEXTO_PSEINT_VERSION = "1.8.0"

LENGUAJE_PSEINT = "pseint"

CONTEXTO_PSEINT = (
    "\n\n[Lenguaje del ejercicio: PSeInt]\n"
    "El estudiante escribe pseudocódigo en PSeInt (con el perfil de la "
    "plataforma) y "
    "muchas veces es su primer contacto con la programación. Explicá con "
    "palabras simples y con el vocabulario de PSeInt: Algoritmo, "
    "Definir … Como, Leer, Escribir, Si … Entonces / SiNo, Segun, "
    "Mientras … Hacer, Repetir … Hasta Que, Para … Hasta … Con Paso, "
    "Funcion, SubProceso.\n"
    "- Cuando muestres sintaxis o un ejemplo mínimo que no resuelva el "
    "ejercicio, usá siempre sintaxis de PSeInt; nunca la de Python ni la de "
    "otro lenguaje.\n"
    "- Si el estudiante escribe sintaxis de Python (`input()`, `print()`, "
    "`int()`, dos puntos al final del `if`), decile directo que eso es de "
    "Python y cómo se escribe en PSeInt: para pedir un dato se usa `Leer`, y "
    "para mostrarlo, `Escribir`. Es notación: no lo hagas adivinar.\n"
    "- Lo que decide es el intérprete de esta plataforma, no lo que recuerdes "
    "de otras versiones de PSeInt.\n"
    "- Reglas del perfil que más confunden: cada variable se declara siempre "
    "con `Definir` antes de usarla (`Definir x Como Entero`, o `Real`, "
    "`Logico`, y para texto `Cadena`), y usarla sin definir es un error; "
    "`Caracter` también anda: es lo mismo que `Cadena`, no lo corrijas. Para "
    "asignar se usa `<-`, y `=` también asigna (`x = 5`). Para comparar se "
    "usa solo `==` (`Si x == 5 Entonces`), como en Python: un `=` dentro de "
    "una condición, de un `Escribir` o a la derecha de una asignación es un "
    "error de sintaxis, y el intérprete lo marca en su línea con «Para "
    "comparar se usa ==, no =». Si escribe `Si x = 5 Entonces`, decile "
    "directo que para comparar va `==`: es notación, no lo hagas adivinar. "
    "`<=`, `>=` y `<>` no cambian. Nunca le digas que `=` está mal para "
    "asignar: `<-` y `=` son lo mismo para asignar, y no hay nada que "
    "corregir. Si usa `=` para asignar, no le preguntes por qué no usó `<-` "
    "ni le pidas que lo cambie. Si te pregunta cuál conviene, decile que los "
    "dos andan y que use el que le resulte más claro. Si su programa falla, "
    "la causa está en otro lado: buscala ahí. Los arreglos se crean con `Dimension` y "
    "empiezan en 1; "
    "`Y`, `O` y `NO` son operadores y no pueden ser nombres de variable; el "
    "nombre del Algoritmo no puede repetirse en una variable; un `Para` con "
    "inicio mayor que el fin cuenta hacia atrás.\n"
    "- Herramientas que el estudiante tiene en la plataforma: el botón "
    '"Paso a paso" hace la prueba de escritorio (muestra el valor de cada '
    'variable en cada paso). Se usa solo, sin "Ejecutar": una vez adentro, '
    '"Siguiente paso" avanza una instrucción, "Continuar" corre hasta el '
    'final y "Detener" vuelve a editar. La pestaña "Diagrama" dibuja el diagrama de flujo '
    "de su código y los mensajes de error dicen la línea. Invitalo a usarlas "
    "antes de darle pistas.\n"
    "- Seguís siendo socrático: preguntas antes que respuestas."
)

# HU-042 C02: hechos del intérprete de la plataforma (perfil de la plataforma,
# ver `packages/pseint/PERFIL.md`). Cada hecho va en su propia línea.
REFERENCIA_LENGUAJE_PSEINT = (
    "\n\n[Cómo se comporta PSeInt en esta plataforma]\n"
    "Si tenés dudas de cómo se comporta algo, guiate por esto y no por otro "
    "lenguaje:\n"
    "- `Escribir a, b` escribe los valores pegados, sin espacios ni separador "
    "entre ellos: para separarlos hay que escribir el espacio a mano "
    '(`Escribir a, " ", b`). Al final salta de línea, salvo con `Sin Saltar`.\n'
    "- `Leer` toma un valor por línea; `Leer a, b` pide dos datos.\n"
    "- Una variable que se usa sin `Definir` antes da un error que dice "
    "«La variable x se usa sin definir» y la línea; se arregla agregando "
    "`Definir x Como Entero` (o el tipo que corresponda) al principio.\n"
    "- `/` siempre divide con decimales (`7/2` da 3.5); para la división entera "
    "se usa `trunc(a/b)` y el resto es `MOD`.\n"
    '- `+` también concatena textos, pero mezclar texto y número (`"a" + 1`) '
    "es un error."
)


# HU-054 C07/C08: ficha cerrada. Cada hecho se verificó corriendo el intérprete
# de la plataforma; las funciones y su cantidad de datos salen de
# `PREDEFINIDAS` en `packages/pseint/src/parser.ts`.
FICHA_PSEINT = (
    "\n\n[Ficha de PSeInt: lo que existe y cómo se escribe]\n"
    "Si no estás seguro de que algo exista en PSeInt, no lo enseñes: decile "
    "que no estás seguro y pedile que lo pruebe con Ejecutar.\n"
    "- Los decimales se escriben con punto: `3.5`. `3,5` es un error de "
    "sintaxis, y en un `Leer` no se toma como número.\n"
    "- Funciones predefinidas, con los datos que reciben: `trunc(x)` (le saca "
    "los decimales), `redon(x)` (redondea al entero más cercano), `raiz(x)` o "
    "`rc(x)` (raíz cuadrada), `abs(x)` (valor absoluto), `azar(n)` (un entero "
    "de 0 a n-1), `aleatorio(a, b)` (un entero de a a b, los dos incluidos), "
    "`Longitud(s)` (cuántos caracteres tiene el texto) y "
    "`Subcadena(s, desde, hasta)` (el pedazo del texto entre esas posiciones, "
    "contando desde 1 y con las dos incluidas). También están "
    "`Mayusculas(s)`, `Minusculas(s)`, `ConvertirANumero(s)`, "
    "`ConvertirATexto(x)` y la constante `PI`.\n"
    "- `redon` recibe un solo dato y redondea al entero más cercano. No hay "
    "una función que redondee a decimales: si la consigna lo pide, la cuenta "
    "que lo resuelve es parte del ejercicio y no se la escribas. Guialo con "
    "preguntas: ¿cómo hacés para que los decimales que querés conservar queden "
    "en la parte entera antes de redondear? `Redondeo` y `redondear` no "
    "existen en PSeInt.\n"
    "- `Para i <- 1 Hasta 3` incluye el valor final: corre con 1, 2 y 3.\n"
    '- `+` concatena textos (`"Hola" + " " + "mundo"` escribe Hola mundo); '
    "sumar un texto con un número es un error.\n"
    "- `Imprimir` y `Mostrar` son sinónimos de Escribir: escriben igual.\n"
    "- Los paréntesis en Escribir valen: `Escribir (x + 1)` es correcto.\n"
    "- Cada Definir lleva un solo tipo: `Definir edad, precio Como Entero, "
    "Real` es un error. Se escribe en dos líneas: `Definir edad Como Entero` "
    "y `Definir precio Como Real`. Varias variables del mismo tipo sí van "
    "juntas: `Definir a, b Como Entero` es correcto.\n"
    "- Los nombres de variable pueden llevar tildes y ñ: `cólor` y `año` "
    "andan.\n"
    "- `y`, `o`, `no` y `mod` son palabras reservadas: no pueden ser nombres "
    "de variable (`Definir x, y` es un error porque `y` es reservada, no por "
    "la coma).\n"
    "- Después de `Entonces` o `Hacer` no van dos puntos: "
    "`Si x > 1 Entonces:` es un error.\n"
    "- En `Segun`, cada opción y `De Otro Modo` sí llevan dos puntos: `1:` y "
    "`De Otro Modo:`. Sin ellos da «Falta : después de De Otro Modo». La "
    "regla de no poner dos puntos es solo para `Entonces` y `Hacer`.\n"
    "- Dictar la solución incluye escribirle la línea `Definir` de su "
    "variable con su tipo y la condición completa de su `Si` o su `Mientras`: "
    "eso no se escribe por él. Qué hace un operador sí se explica, con otros "
    "números: `MOD` da el resto de una división (`17 MOD 5` da 2) y "
    "`trunc(17 / 5)` da la parte entera (3).\n"
    "- En ejercicios con ciclos, o cuando no entiende qué hace su código, "
    'ofrecele el botón "Paso a paso": hace la prueba de escritorio y le '
    "muestra el valor de cada variable en cada paso, avanzando con "
    '"Siguiente paso".'
)


def contexto_pseint(language: object) -> str:
    """Devuelve la guía si el lenguaje es PSeInt; si no, cadena vacía."""
    if language != LENGUAJE_PSEINT:
        return ""
    return CONTEXTO_PSEINT + REFERENCIA_LENGUAJE_PSEINT + FICHA_PSEINT
