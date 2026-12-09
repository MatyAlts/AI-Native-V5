# Design

## Context

La decisión de si un caso pasa la toman tres correctores, que tienen que estar en paridad:

| Corrector | Dónde | Lenguajes |
|---|---|---|
| Canónico TS | `packages/contracts/src/comparacionSalida.ts` (`salidaCoincide`, `normalizarSalida`) | Alumno: Python (Pyodide, vía `lib/veredictoTests.ts`) y PSeInt (`CodeEditor.tsx:2271`). Docente: `lib/pyodideRunner.ts` y `lib/pseintRunner.ts` |
| Gemelo Python | `apps/execution-service/src/execution_service/services/docker_runner.py` (`normalize_output`, `outputs_match`, `to_sandbox_result`) | Java siempre; Python y PSeInt sólo en la corrección con IA |
| Tabla de paridad | `tests/fixtures/paridad-salida.json` | La leen los tres lados |

Los casos de prueba viven como JSONB (`Ejercicio.test_cases`, `TareaPractica.test_cases`) con el shape de `TestCaseSchema` (`packages/contracts/src/platform_contracts/academic/ejercicio.py:141`): `id, name, type, code, expected, is_public, weight`. El execution-service los recibe del academic-service y los mapea a su dataclass `TestCase` en `services/academic_client.py:119`.

El docente edita los casos como JSON crudo (`EjerciciosView.tsx:978`, sección "Tests y prerequisitos").

## Goals / Non-Goals

**Goals:**
- Que el docente pueda prender, por ejercicio, la tolerancia a las tildes (y a la ñ como n).
- Que los tres correctores den exactamente el mismo veredicto, con la opción prendida y apagada.
- Cero cambio de veredicto con la opción apagada.
- Que el alumno entienda cuándo un fallo es sólo por tildes.

**Non-Goals:**
- Ignorar mayúsculas, espacios internos o puntuación.
- Listas de salidas alternativas por caso (la opción B, descartada).
- Re-corregir episodios ya registrados en el CTR.
- Cambiar el formato TXT de la skill `creador_ejercicios_N4` o el bulk import: el campo viaja en el JSON del caso, y si no está, vale `false`.

## Decisions

### D1 — El dato se guarda en cada caso; la UI lo muestra por ejercicio

El campo es `ignorar_tildes: bool = False` dentro de cada caso (`TestCaseSchema`). En la UI, el docente ve **una** casilla por ejercicio que lo escribe en todos sus casos `stdin_stdout`.

- **Por qué no una columna nueva en `ejercicios`**: los casos ya viajan solos a todos lados (copia a TP, plantillas de campus, endpoint de casos públicos del alumno, academic → execution-service). Con una columna habría que agregarla a cada uno de esos caminos, y cualquier camino olvidado corrige sin la opción, en silencio. Además, `TareaPractica.test_cases` no tiene ejercicio: con la columna, esos casos quedarían afuera.
- **Sin migración**: es JSONB, y los casos viejos leen `false`.
- **Si el JSON tiene una mezcla** (el docente lo editó a mano caso por caso): la casilla se muestra indeterminada, y cada corrector respeta el valor de cada caso. La spec habla "por ejercicio" porque así lo opera el docente. El modelo admite la granularidad fina sin costo extra.

### D2 — Cómo se quitan las tildes: NFD, borrar U+0300–U+036F, NFC

Se aplica **después** de la normalización de base, sobre las dos salidas:

```
sin_tildes(s) = NFC( quitar_rango(U+0300..U+036F, NFD(s)) )
```

- La `ñ` se descompone en `n` + U+0303, así que pasa a `n` sola, sin regla aparte. Es lo que decidió Neyén.
- Mayúsculas: `Á` → `A`. No se toca la caja.
- Se borra **sólo** ese rango (los "Combining Diacritical Marks") y no toda la categoría `Mn`. Así la regla es la misma en JS (`String.prototype.normalize`) y en Python (`unicodedata.normalize`), sin depender de que las dos tablas Unicode clasifiquen igual los caracteres raros.
- **Alternativa descartada**: una tabla a mano (`á→a`, …). Es más predecible, pero se olvida casos (`à`, `â`, la `Á` mayúscula, la diéresis, las secuencias ya descompuestas que entran pegadas desde Word). NFD los cubre todos.
- Paridad entre versiones de Unicode: la política de estabilidad de normalización garantiza que la descomposición de un carácter que ya existe no cambia. La tabla de paridad fija los casos que importan.

API, en los dos lados y con el mismo nombre conceptual:
- TS: `salidaCoincide(actual, esperado, { ignorarTildes = false } = {})` y `quitarTildes(texto)` exportada.
- Python: `outputs_match(actual, expected, *, ignorar_tildes=False)` y `quitar_tildes(text)`.
- El tercer parámetro es opcional y por defecto da `false`: ningún llamador existente cambia.

### D3 — Tabla de paridad extendida

Cada fila de `tests/fixtures/paridad-salida.json` gana un `ignorar_tildes` opcional (ausente = `false`), y se agregan filas para los escenarios de la spec: falta tilde, sobra tilde, ñ↔n, diéresis, mayúscula acentuada, secuencia ya descompuesta (`e` + U+0301), "otra diferencia además de la tilde", y la misma fila con la opción apagada. Las filas que ya existen no se tocan: son la prueba de "cero cambio con la opción apagada".

### D4 — El aviso de "sólo difiere en tildes"

Ya existe una parte: `explicarDiferencia` (`primeraDiferencia.ts:279`) dice "Te falta la tilde: va «ú» en «número»" sobre la **primera** diferencia. Lo nuevo es el recuadro que asegura que **toda** la diferencia son tildes.


- `primeraDiferencia.ts` gana `difiereSoloEnTildes(esperado, obtenido): boolean`: normaliza las dos salidas, devuelve `false` si son iguales, y si no, compara con `quitarTildes`.
- Cuando un caso falla y esa función da `true`, `explicarDiferencia` antepone: "Tu salida coincide con la esperada salvo por las tildes (á, é, í, ó, ú, ñ)". Y sigue mostrando el primer carácter distinto, como hoy.
- Con la opción **prendida**, un caso que falla nunca es "sólo tildes" (habría pasado). El primer carácter distinto se busca ignorando las diferencias de tildes, para no señalar una tilde que se perdona.
- Casos ocultos: hoy el alumno no ve su salida esperada y el aviso no se la muestra. Sólo agrega la frase si el detalle del caso ya se muestra.
- Es sólo UI: no toca el `passed`, los conteos ni el payload de `tests_ejecutados`.

### D5 — El execution-service lee el campo

`academic_client.TestCase` gana `ignorar_tildes: bool` (`bool(tc.get("ignorar_tildes", False))`), y `to_sandbox_result(run, expected_output, *, ignorar_tildes=False)` se lo pasa a `outputs_match`. Para la corrección con IA no hay que tocar nada más: usa este mismo camino.

### D6 — Nada cambia en el CTR

No se agrega el valor de la opción al payload de `tests_ejecutados`. El classifier sólo lee `test_count_failed`, y el valor de la opción es configuración del ejercicio, no conducta del alumno.

**Límite que ya existe y se hereda**: el ejercicio es editable. Si el docente prende la opción después de que hubo corridas, las viejas quedaron con el criterio anterior, igual que pasa hoy si edita un `expected`. Queda declarado, no se resuelve acá.

## Risks / Trade-offs

- **`año` == `ano`** → falso positivo aceptado a propósito (decisión de Neyén, 09/12/2026). Mitigación: la opción viene apagada y la casilla lo explica en una línea.
- **Divergencia JS ↔ Python** → mitigada por D2 (rango fijo) y D3 (tabla compartida con filas de la opción prendida).
- **El docente prende la opción y espera que perdone mayúsculas** → el texto de la casilla dice "sólo tildes y ñ; las mayúsculas siguen contando".
- **Ejercicio con casos mezclados** → se respeta caso por caso, y la casilla indeterminada lo hace visible.

## UI Mockups

- Design system revision: 1
- Decision: yes (2026-12-09)
- Mockups: `openspec/changes/ignorar-tildes-en-tests/mockups/`
  - casilla "Ignorar tildes en la salida" en el formulario del ejercicio (web-teacher), en sus 3 estados: apagada, prendida, indeterminada;
  - aviso "coincide salvo por las tildes" en el detalle de un caso fallado (web-student).
- Approval: approved (2026-12-09, by user)
- Preview: rendered (2026-12-09, mockups/previews/desktop-1440.png y movil-390.png)
- Visual verify: passed (2026-12-09) — en navegador real contra el stack local, sin diferencias con el mockup aprobado. Docente: casilla (deshabilitada → apagada → prendida, escribe la clave en el JSON) y «Probar» Python (apagada falla, prendida pasa). Alumno: Python y PSeInt, prendida 1/1 y apagada 0/1 con «Te falta la tilde…» y el aviso «Tu salida coincide salvo por las tildes». Guardado y execution-service verificados por API. Capturas en `mockups/verify/`. Sin verificar en navegador: «Probar» PSeInt del docente (cubierto por `ignorarTildesPseint.test.ts`).
