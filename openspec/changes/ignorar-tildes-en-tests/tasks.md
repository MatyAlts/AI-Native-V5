# Tasks

> Gate: el grupo 0 (mockup aprobado) bloquea los grupos 5 y 6, que son visuales. Los grupos 1 a 4 no tienen UI y pueden avanzar antes.

## 0. Mockups (política `system-and-mockups`)

- [x] 0.1 Armar `mockups/` con la casilla del docente (apagada, prendida, indeterminada) y el aviso del alumno, importando `design-system/tokens.css` y `brand.js`. Verificación: los HTML abren en local y el README de `mockups/` lista las pantallas.
- [x] 0.2 Renderizar a 390x844 y 1440x900 en `mockups/previews/` y mostrárselo a Neyén. Verificación: capturas presentes y `Preview: rendered` en `design.md`.
- [x] 0.3 Registrar `Approval: approved (<fecha>, by user)` en `design.md` recién con el OK explícito de Neyén.

## 1. Tabla de paridad (primero: es la especificación ejecutable)

- [x] 1.1 Agregar a `tests/fixtures/paridad-salida.json` el campo opcional `ignorar_tildes` y las filas de D3 (falta tilde, sobra tilde, ñ↔n, diéresis, mayúscula acentuada, `e`+U+0301, otra diferencia además de la tilde, y las mismas filas con la opción apagada). Las filas existentes no se tocan. Verificación: `git diff` de la tabla sólo agrega filas.
- [x] 1.2 Hacer que los lectores de la tabla pasen `ignorar_tildes` al corrector (`apps/web-student/tests/comparacionSalida.test.ts`, `comparacionSalidaAtaque.test.ts`, el test del web-teacher y `apps/execution-service/tests/unit/test_comparacion_salida.py`). Verificación: corren en ROJO con las filas nuevas antes de los grupos 2 y 3.

## 2. Corrector canónico TS

- [x] 2.1 En `packages/contracts/src/comparacionSalida.ts`, exportar `quitarTildes` (NFD → borrar U+0300–U+036F → NFC) y agregar a `salidaCoincide` el parámetro opcional `{ ignorarTildes }`. Actualizar el comentario de "qué NO se normaliza". Verificación: las filas de la tabla pasan en web-student y web-teacher (`pnpm test`), y las viejas siguen verdes.
- [x] 2.2 Agregar `ignorar_tildes?: boolean` a los tipos de caso de `apps/web-student/src/lib/api.ts` y `apps/web-teacher/src/lib/api.ts`. Verificación: `pnpm typecheck` en los dos.

## 3. Gemelo Python y execution-service

- [x] 3.1 En `docker_runner.py`, agregar `quitar_tildes` con la misma regla, y el kwarg `ignorar_tildes=False` a `outputs_match` y `to_sandbox_result`. Verificación: `uv run pytest apps/execution-service/tests/unit/test_comparacion_salida.py` verde con las filas nuevas.
- [x] 3.2 Agregar `ignorar_tildes` al dataclass `TestCase` y a su mapeo en `academic_client.py`. Pasarlo desde `executor.run_cases` (`to_sandbox_result(crudo, tc.expected, ignorar_tildes=tc.ignorar_tildes)`). Verificación: test unit de `run_cases` con un caso Java que pasa sólo con la opción prendida.

## 4. Contrato del ejercicio (academic)

- [x] 4.1 Agregar `ignorar_tildes: bool = False` a `TestCaseSchema`. Verificación: un test unit que muestre que un caso sin el campo lee `False` y que uno con `true` sobrevive al round-trip create → get y a `content_visibility` (lo que ve el alumno).
- [x] 4.2 Verificar que el campo viaja en la copia ejercicio → TP y en la plantilla de campus (`plantilla_campus_service.py` copia `test_cases` tal cual). Verificación: test unit o lectura documentada en el PR.

## 5. Corrección en los navegadores (requiere el grupo 0)

- [x] 5.1 Alumno: pasar `ignorarTildes: tc.ignorar_tildes === true` en `lib/veredictoTests.ts` (Python) y `CodeEditor.tsx:2271` (PSeInt). Verificación: test vitest con un caso que pasa sólo con la opción prendida, en cada lenguaje.
- [x] 5.2 Docente: lo mismo en `lib/pyodideRunner.ts` y `lib/pseintRunner.ts`. Verificación: test vitest del `evaluateCase` y del runner de PSeInt.
- [x] 5.3 Aviso: agregar `difiereSoloEnTildes` en `primeraDiferencia.ts`, la frase en `explicarDiferencia`, y con la opción prendida buscar el primer carácter distinto ignorando las tildes. No mostrar la salida esperada de un caso oculto. Verificación: tests vitest de los 3 escenarios de la spec y de que `passed`/conteos no cambian.

## 6. UI del docente (requiere el grupo 0)

- [x] 6.1 En `EjerciciosView.tsx`, sección "Tests y prerequisitos", agregar la casilla "Ignorar tildes en la salida", que escribe `ignorar_tildes` en todos los casos `stdin_stdout` del JSON. Estado indeterminado si hay mezcla, y texto de ayuda: "Sólo tildes y ñ; las mayúsculas siguen contando". Respetar el patrón HelpButton y `helpContent`. Verificación: test vitest de los 3 estados y del JSON resultante.

## 7. Verificación integral

- [x] 7.1 Correr las suites tocadas: `uv run pytest apps/execution-service apps/academic-service/tests/unit` y `pnpm test` / `pnpm typecheck` en web-student, web-teacher y contracts. Separar los rojos ambientales conocidos de las regresiones. Verificación: reporte con números.
- [x] 7.2 Prueba local de punta a punta: un ejercicio Python y uno PSeInt con la opción prendida y `expected` con tildes, más un alumno que imprime sin tildes. Los dos dan verde en "Probar" del docente y del alumno. Con la opción apagada, rojo con el aviso. Verificación: capturas en `mockups/verify/` comparadas contra el mockup aprobado (`Visual verify` en `design.md`).
- [x] 7.3 Agregar la verdad nueva a `CLAUDE.md` del repo (no existe `docs/servicios/execution-service.md`; ningún doc de `docs/` describía el corrector): el corrector admite `ignorar_tildes` por caso y la regla está en paridad. Verificación: diff de la doc.

## Workflow follow-up

- PR `feat/ignorar-tildes-en-tests` → `main`. El merge lo hace Neyén.
- Deploy manual por EasyPanel: academic-service, execution-service, web-student y web-teacher.
- Avisarle a Ariel Enferrel que la opción existe y cómo prenderla.
- `/opsx:archive` cuando esté deployado y verificado.
