# Perfil de PSeInt del intérprete (HU-030, HU-059, HU-061)

El intérprete de `@platform/pseint` tiene dos perfiles:

- **`PERFIL_OFICIAL`**: el perfil **por defecto de PSeInt oficial 20250314**
  (el que usa `pseint` sin `--profile`). Es el que se usa cuando no se pasa
  `perfil`, y el que fija el corpus de paridad de HU-030.
- **`PERFIL_PLATAFORMA`**: el **perfil de la plataforma**. Es el oficial con
  dos opciones prendidas, `--force_define_vars=1 --overload_equal=1` (las trae
  el perfil UTN-FRM del oficial). Lo usan el alumno (Ejecutar, Probar, Paso a
  paso, Diagrama), el docente (Probar y diagramas de las consignas) y el
  servidor (`cli.ts`, corrección con IA). Decisión de Juani del 29/11/2026,
  desde la versión 1.3.0 del intérprete (runtime `pseint-ts-1.3.0`). Desde la
  1.4.0 (runtime `pseint-ts-1.4.0`, HU-099, decisión de Juani del 08/12/2026)
  con este perfil se compara solo con `==`: ver abajo.

Todas las entradas aceptan el perfil: `ejecutar(f, { leer, perfil })`,
`ejecutarConEntrada(f, e, { perfil })`, `crearDepurador(f, { leer, perfil })`,
`construirDiagramas(f, perfil)` y `verificarSintaxis(f, perfil)`. La decisión
del intérprete propio y su porqué están en
`docs/adr/064-pseint-interprete-propio.md`; la del perfil de la plataforma, en
`docs/adr/065-perfil-pseint-plataforma.md`.

## Perfil de la plataforma

Lo que cambia respecto del perfil oficial (el resto de las reglas de abajo
vale igual para los dos):

- **`Definir` es obligatorio** (`forzarDefinir`, `force_define_vars` del
  oficial). Cada variable se declara con `Definir x Como Entero` (o `Real`,
  `Cadena`, `Logico`) antes de usarla. Usar una variable sin definir es un
  **error de ejecución** en la línea donde se usa, como el oficial: al
  leerla (ERROR 210), al asignarle (211), en un `Leer` (208, antes de pedir el
  dato) o como contador de un `Para`. Lo que se escribió antes queda en la
  salida, y una rama que no se ejecuta no da error. El mensaje nombra la
  variable y cómo declararla: «La variable cantidad se usa sin definir. Antes
  declarala con Definir cantidad Como Entero (o Real, Cadena, Logico).».
  `Dimension` no define: un arreglo también lleva su `Definir v Como Entero`.
  Los **parámetros** de una función no se definen (el oficial da error si se
  los define); la variable de retorno y las locales, sí.
- **`=` también asigna, y se compara solo con `==`** (`igualAsigna`): como
  instrucción, `x = 5` es lo mismo que `x <- 5`, también en `v[i] = 3` y en `Para i = 1 Hasta 3`
  (`overload_equal` del oficial). **Para comparar se usa solo `==`** (HU-099,
  decisión de Juani del 08/12/2026, la regla de Python que el alumno ve
  después en Programación 1): `Si x == 5 Entonces`, `Mientras x == 5`,
  `Hasta Que x == 5`, `b = x == 5`. Un `=` dentro de una expresión
  (`Si x = 5`, `Escribir x = 5`, `b = x = 5`, `b <- x = 5`, también combinado
  con `Y`/`O`) es **error de sintaxis** en su línea: «Para comparar se usa ==,
  no =. El = guarda un valor en una variable. Por ejemplo: Si x == 5
  Entonces». Lo da el parser, así que vale igual en Ejecutar, Probar, Paso a
  paso, Diagrama, `verificarSintaxis` y el servidor (`cli.ts`). `<>`, `<=`,
  `>=`, `<` y `>` no cambian. `x == 5` como instrucción también es error de
  sintaxis («== compara, no asigna»). **En esto la plataforma es más estricta
  que el oficial**: PSeInt con `--overload_equal=1` acepta `Si x = 5` y
  compara. El Diagrama de la plataforma dibuja la asignación con `=` y la
  comparación con `==`; el AST guarda la igualdad como `=` con los dos
  perfiles.

El corpus `tests/paridad-plataforma/` se generó con el binario oficial y esas
dos opciones (`generar_esperados.py BINARIO --perfil plataforma`), y
`tests/perfil-plataforma.test.ts` exige la misma salida, el mismo tipo de
resultado y la misma línea, también en el Paso a paso.

## Árbitro

Ante una duda, manda PSeInt oficial 20250314 (Linux 64 bits,
`pseint-l64-20250314.tgz` de SourceForge). El corpus de paridad
(`tests/paridad/casos/`) se corre contra el binario oficial con
`tests/paridad/generar_esperados.py`, y `tests/paridad.test.ts` exige que
nuestra salida sea idéntica byte a byte. Para averiguar un comportamiento:

```bash
pseint archivo.psc --nouser --fortest --rawerrors < entrada.txt
```

Los `.psc` se le pasan en latin-1. Cada `Leer` escribe el indicador `> `, que
no es salida del algoritmo y no se compara.

## Reglas del perfil

- **Estructura**: `Algoritmo nombre … FinAlgoritmo` (o `Proceso … FinProceso`).
  Las funciones (`Funcion r <- nombre(params) … FinFuncion`, `SubProceso`,
  `SubAlgoritmo`) van fuera del algoritmo, antes o después. Solo un algoritmo.
- **Mayúsculas y tildes**: las palabras clave y los nombres no distinguen
  mayúsculas ni tildes (`Según` = `SEGUN`, `total` = `TOTAL`). La `ñ` cuenta.
- **Variables**: con el perfil oficial `Definir` es opcional (en el de la
  plataforma es obligatorio, ver arriba). Una variable definida empieza en
  `0`, `""` o `Falso` según su tipo. Con el perfil oficial, una sin definir
  toma el tipo del primer valor que recibe, y después no puede cambiarlo. Tipos: `Entero` (32 bits),
  `Real` (`Numero`, `Numerico`), `Cadena` (`Caracter`, `Texto`), `Logico`.
  Para texto la cátedra enseña `Cadena`: los mensajes de la plataforma
  sugieren `Cadena`, aunque `Caracter` es lo mismo. El diagrama de flujo, en
  cambio, dibuja la palabra de tipo que escribió el alumno, con la primera
  letra en mayúscula (`Como caracter` → «Como Caracter», HU-093).
  A un `Entero` no se le puede asignar un valor con decimales.
- **Nombres**: una variable no puede llamarse como el algoritmo ni como una
  función, ni como una palabra reservada. `y`, `o`, `no` y `mod` son
  reservadas: `Definir x, y` es error de sintaxis.
- **Asignación**: `<-` (o `:=`); con el perfil de la plataforma, `=` también
  asigna y la igualdad se escribe `==` (ver arriba). Con el perfil oficial,
  `x = 3` como instrucción es error de sintaxis y `=` es el operador de
  comparación (`==` también compara).
- **Arreglos**: `Dimension v[n]` o `Dimension m[f, c]`. **Los arreglos empiezan
  en 1**: `v[0]` y `v[n+1]` son errores de ejecución. Se pasan a las funciones
  por referencia salvo que el parámetro diga `Por Valor`.
- **Parámetros**: por valor salvo `Por Referencia`. Las funciones no ven las
  variables del algoritmo.
- **Operadores**: `+ - * / ^ MOD` (`%`), `= <> < > <= >=` (con la
  plataforma la igualdad es `==`), `Y O NO`
  (`& | ~`). `/` siempre divide con decimales. `^` asocia a izquierda
  (`2^3^2` = 64) y liga más que el menos unario (`-2^2` = -4). `NO` liga menos
  que las comparaciones (`NO n = 5` es `NO (n = 5)`). `Y` liga más que `O`.
  `Y` y `O` cortan apenas saben el resultado. `+` también concatena textos.
- **Comparaciones**: dos números son iguales si difieren en menos de 1e-11
  (`0.1 + 0.2 = 0.3` es Verdadero). Los textos se comparan distinguiendo
  mayúsculas. Comparar valores de distinto tipo es error.
- **Tipos en expresiones de literales**: si el choque de tipos se ve sin
  ejecutar (`"a" + 1`, `3 Y Verdadero`, `7.5 MOD 2`), es error de sintaxis.
- **Escribir**: `Escribir a, b` escribe los valores **pegados, sin
  separador**, y salta de línea al final salvo `Sin Saltar` (o `Sin Bajar`).
  Los lógicos salen `VERDADERO`/`FALSO`.
- **Números**: se escriben como `printf("%.10f")` sin los ceros del final:
  `7/2` → `3.5`, `1/3` → `0.3333333333`, `10/5` → `2`, `2^60` sale entero.
- **Para**: sin `Con Paso`, si el inicio es mayor que el final **cuenta hacia
  atrás** (`Para i <- 1 Hasta 0` corre con 1 y con 0). Con paso explícito
  positivo y el inicio mayor, no corre. La variable de control no se puede
  modificar dentro del ciclo, y al terminar queda en 0.
- **Leer**: un valor por línea; `Leer a, b` pide dos. A un `Entero` hay que
  darle un entero (`2.5` o `abc` son error de ejecución en la línea del
  `Leer`); a un `Real`, un número sin espacios; a un `Logico`, `Verdadero`,
  `Falso`, `V`, `F`, `1` o `0`. Un dato vacío es 0 para los números. Con el
  perfil oficial, a una variable sin definir le queda número si lo que se
  ingresó es un número, y texto si no.
- **Segun**: `Segun x Hacer`, opciones `valor[, valor]:` y
  `De Otro Modo:`, `FinSegun`.
- **Repetir**: termina con `Hasta Que cond` o `Mientras Que cond`.
- `Hacer` (en `Para`, `Mientras`, `Segun`) y `Entonces` se pueden omitir.
- **Errores de sintaxis**: se detectan antes de ejecutar y no se ejecuta nada.
  Si falta cerrar una estructura (`Si` sin `FinSi`), la línea del error es la
  de la estructura abierta; un cierre que sobra se informa en su línea.
- **Funciones predefinidas**: `trunc`, `redon` (redondea .5 alejándose del
  cero), `raiz`/`rc`, `abs`, `ln`, `exp`, `sen`, `cos`, `tan`, `asen`,
  `acos`, `atan`, `azar(n)` (entero de 0 a n-1), `aleatorio(a, b)`,
  `Longitud`, `Subcadena(s, desde, hasta)` (desde 1, ambos inclusive),
  `Mayusculas`, `Minusculas`, `Concatenar`, `ConvertirANumero`,
  `ConvertirATexto`, y la constante `PI`.
- `Limpiar Pantalla`, `Esperar Tecla` y `Esperar n Segundos` no hacen nada (como
  `--fortest`).

## Divergencias deliberadas con PSeInt oficial

1. **`Leer` sin datos de entrada.** Con la entrada por adelantado
   (`ejecutarConEntrada`: casos de prueba, Probar y servidor), si `Leer` pide un
   valor y la entrada se terminó, es un **error de ejecución** en la línea del
   `Leer`. PSeInt oficial lee vacío y sigue. Un caso de prueba con menos datos
   de los que pide el algoritmo es un error del algoritmo o del caso, y no se
   deja pasar en silencio.
2. **Variables sin valor.** Usar una variable que nunca recibió valor (ni
   `Definir`, ni `<-`, ni `Leer`), o un elemento de un arreglo sin tipo que
   nunca se asignó, es un error de ejecución con un mensaje claro. PSeInt
   oficial lo trata como vacío o 0 sin avisar.
3. **Tipos de variables en la sintaxis.** PSeInt oficial infiere el tipo de
   las variables antes de ejecutar y marca algunos choques como error de
   sintaxis (`Definir s Como Caracter` y después `s <- 3`). Acá esos choques
   son errores de ejecución en la misma línea; solo las expresiones hechas de
   literales se revisan antes de ejecutar.
4. **Mensajes de error.** Los textos son propios, en castellano y pensados para
   el alumno; la paridad exige la misma **línea**, no el mismo texto ni el
   número de error de PSeInt.
5. **Límite de pasos.** Una ejecución corta a los `MAX_PASOS_POR_DEFECTO`
   (2.000.000) pasos con estado `limite_excedido`, para que un ciclo infinito
   no congele el navegador ni ocupe el sandbox.
6. **Recursión.** Más de 1.000 llamadas anidadas es error de ejecución.
7. **Límite de salida.** Una ejecución que escribe más de
   `MAX_SALIDA_POR_DEFECTO` (100.000) caracteres corta con estado
   `limite_excedido` en la línea del `Escribir` que lo superó, después de
   escribir lo que entraba. Sin este tope, un ciclo infinito con `Escribir`
   llegaba al límite de pasos con ~11 MB escritos: 78 s con la pestaña
   congelada y los 11 MB enteros en el `codigo_ejecutado` del CTR (medido el
   24/11/2026). Desde la versión 1.2.0 del intérprete.

## Diagramas de flujo (HU-031)

`construirDiagramas(fuente)` (`src/diagrama.ts`) dibuja un diagrama por
algoritmo: primero el principal y después cada `Funcion`/`SubProceso` en el
orden del fuente. Usa el mismo parser que el intérprete, así que un fuente con
error de sintaxis no se dibuja y da la misma línea y mensaje. Formas, con la
convención de PSeInt:

| Instrucción | Forma (`tipo`) |
|---|---|
| `Algoritmo`/`Funcion`/`SubProceso` y su fin | óvalo (`inicio`, `fin`) |
| `Leer` | paralelogramo (`entrada`) |
| `Escribir` | paralelogramo (`salida`) |
| asignación, `Definir`, `Dimension` | rectángulo (`proceso`) |
| `Si`, `Mientras`, `Repetir…Hasta Que`, `Segun` | rombo (`decision`) |
| cabecera del `Para` | hexágono (`para`) |
| `SubProceso` llamado como instrucción | rectángulo con doble borde (`llamada`) |

La asignación se dibuja con el símbolo del perfil: `=` con el de la plataforma
(la cátedra asigna con `=`) y `<-` con el oficial, escriba el alumno `=` o `<-`.
Vale para la instrucción, la cabecera del `Para` y la variable de retorno de una
`Funcion`. Los mensajes de error que nombran la asignación usan el mismo símbolo.

Las salidas del `Si` son F a la izquierda y V a la derecha. En `Repetir…Hasta
Que` se vuelve al cuerpo por F (con `Mientras Que`, por V). El `Segun` tiene
una salida por caso más "De Otro Modo", aunque el fuente no lo escriba (si
ningún caso coincide, sigue de largo). Una función usada dentro de una
expresión no es una forma aparte. El layout (coordenadas) lo calcula el
paquete y es determinista; `DiagramaFlujo` de `@platform/ui` solo lo pinta.

## Paso a paso y prueba de escritorio (HU-032)

`crearDepurador` (en `src/depurador.ts`) corre el **mismo intérprete** que
`ejecutar`: con `depurando` encendido, el intérprete cede `PASO` antes de cada
instrucción y el depurador decide cuándo seguir. La semántica, la cuenta de
pasos para `maxPasos` y los errores son los mismos; al terminar, el
`resultado` es idéntico al de `ejecutar` con los mismos datos (verificado
sobre todo el corpus de paridad). El Paso a paso existe desde la versión 1.1.0
del intérprete; el runtime del CTR es `pseint-ts-${VERSION}` (`src/index.ts`,
hoy `pseint-ts-1.4.0`).

**Un paso es una instrucción**: una asignación, un `Definir`, un `Dimension`,
un `Leer`, un `Escribir`, una llamada a subproceso, `Limpiar Pantalla`,
`Esperar`, o la evaluación de una condición:

- `Si` y `Segun`: un paso en su línea (evalúa y elige la rama; la que no corre
  no se pisa).
- `Mientras`: un paso por cada evaluación de la condición, también la última
  (la que da falso).
- `Repetir…Hasta Que`: no hay paso al entrar; la condición es un paso por
  vuelta, en la línea del `Hasta Que` (o `Mientras Que`).
- `Para`: la cabecera es un paso por vuelta (la primera asigna el valor
  inicial; las siguientes avanzan y comparan) más uno final que da falso.
- Llamar a una función o subproceso lleva a su primera instrucción y cambia el
  ámbito; al volver, termina la instrucción que la llamó.

Las variables se muestran como las escribe `Escribir`. Una variable solo
definida (con `Definir`, que le da el valor por defecto) se ve vacía hasta que
el algoritmo le asigna algo, y lo mismo cada elemento de un arreglo: `[4, , 7]`;
las matrices, por filas: `[[1, 2], [3, 4]]`. Los parámetros se ven con su
nombre dentro de la función, aunque sean Por Referencia.
