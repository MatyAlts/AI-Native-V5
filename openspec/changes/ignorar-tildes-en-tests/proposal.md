# Proposal

## Why

El corrector de los casos de prueba compara la salida carácter por carácter: si el alumno imprime `Ingrese el numero` y el banco espera `Ingrese el número`, el caso falla aunque la lógica esté bien. Lo plantearon Ariel Enferrel y un profe el 09/12/2026 mientras testeaban los ejercicios: para el alumno es chocante que se le marque mal la resolución por una tilde.

Hoy no hay forma de tolerarlo. `packages/contracts/src/comparacionSalida.ts` lo excluye a propósito, porque las tildes son contenido que el alumno decide imprimir. Esa decisión es correcta como **default**. Lo que falta es que el docente pueda relajarla en los ejercicios donde las tildes no son lo que se evalúa.

## What Changes

- Opción nueva **por ejercicio**, "Ignorar tildes en la salida". Viene **apagada por defecto**.
- Con la opción prendida, el corrector compara las dos salidas (obtenida y esperada) sin diacríticos: `á é í ó ú ü` valen igual que la vocal sin tilde, y la `ñ` vale igual que la `n`. Así lo decidió Neyén: acepta que `año` y `ano` pasen como la misma salida. Las mayúsculas, los espacios internos y las líneas en blanco intermedias **siguen contando**.
- La regla se aplica igual en los **tres correctores**, que tienen que dar el mismo veredicto:
  - el del navegador del alumno (Python con Pyodide y PSeInt);
  - "Probar ejercicio" del docente;
  - el `execution-service` (Java y la corrección con IA).
- Aviso al alumno: cuando un caso falla y la única diferencia son las tildes (con la opción apagada), el detalle del caso lo dice. Ejemplo: "Tu salida coincide salvo por las tildes". Así entiende que la lógica está bien y que le falta la tilde.
- En el formulario del ejercicio, el docente ve una casilla para prender y apagar la opción.
- **Sin cambio de veredicto con la opción apagada**: todo ejercicio existente se sigue corrigiendo exactamente igual. Los conteos `test_count_passed` / `test_count_failed` que ya se registraron en el CTR (y que alimentan la clasificación N1–N4) no se reinterpretan.

## Capabilities

### New Capabilities
- `comparacion-salida-tests`: cómo se decide si la salida de un caso de prueba coincide con la esperada. Cubre la normalización de base (fin de línea, blancos al final, extremos), la tolerancia opcional a las tildes por ejercicio, la paridad entre los tres correctores y el aviso de "sólo difiere en tildes".

### Modified Capabilities
<!-- Ninguna: hoy no hay spec de la comparación de salida; la regla vigente vive documentada en el código. -->

## Impact

- **Contrato de datos**: `TestCaseSchema` (`packages/contracts/src/platform_contracts/academic/ejercicio.py`) gana un campo opcional `ignorar_tildes: bool = False`. Es JSONB: **no hay migración**, y los casos viejos sin el campo leen `false`.
- **Corrector canónico TS**: `packages/contracts/src/comparacionSalida.ts` (lo consumen `apps/web-student` y `apps/web-teacher`).
- **Gemelo Python**: `apps/execution-service/src/execution_service/services/docker_runner.py` (`normalize_output` / `outputs_match`), y `academic_client.py`, que tiene que leer el campo nuevo.
- **Tabla de paridad**: `tests/fixtures/paridad-salida.json`, que leen los tres lados.
- **Frontend alumno**: `apps/web-student/src/lib/veredictoTests.ts`, `CodeEditor.tsx` (PSeInt) y `primeraDiferencia.ts` (el aviso).
- **Frontend docente**: `apps/web-teacher/src/views/EjerciciosView.tsx` (la casilla), `lib/pyodideRunner.ts` y `lib/pseintRunner.ts`.
- **Corrección con IA**: usa el `execution-service`, así que la opción también cambia la nota que calcula. Es lo esperado: es la misma regla.
- **Diseño**: hay cambio visual (la casilla y el aviso). La política del proyecto es `system-and-mockups`, así que hace falta un mockup aprobado antes del apply.
- **Deploy**: academic-service, execution-service, web-student y web-teacher.
