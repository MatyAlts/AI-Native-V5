# ADR-065 — Perfil de PSeInt de la plataforma: `Definir` obligatorio y `=` también asigna

- **Estado**: Propuesto (HU-059 + HU-061; se acepta con la demo de las historias)
- **Fecha**: 2026-11-30 (decisión de Juani del 29/11/2026)
- **Deciders**: Juani Sarmiento
- **Tags**: lenguajes, pseint, web-student, web-teacher, execution-service, tutor
- **Relacionado**: [ADR-064](064-pseint-interprete-propio.md) (intérprete propio de PSeInt, cuyo punto 4 este ADR modifica para la plataforma)

## Contexto

El ADR-064 fijó el perfil **por defecto** de PSeInt oficial 20250314: `Definir` opcional y `=` solo compara. Las cátedras enseñan otra cosa: que toda variable se declara y que `x = 5` también asigna, como hace PSeInt oficial con el perfil UTN-FRM. Con el perfil por defecto, el alumno que escribía `x = 5` veía un error de sintaxis que su apunte no explica, y una variable sin declarar andaba sin avisar.

## Decisión

1. **La plataforma corre PSeInt con un perfil propio, `PERFIL_PLATAFORMA`**: el oficial con `--force_define_vars=1 --overload_equal=1`, y nada más cambiado. En todas las materias.
   - **`forzarDefinir`**: usar una variable sin `Definir` es un **error de ejecución** en la línea donde se usa (ERROR 208 en `Leer`, 210 al leerla, 211 al asignarle), no de sintaxis, igual que el oficial. Los parámetros no se definen; la variable de retorno y las locales, sí. `Dimension` no define.
   - **`igualAsigna`**: `=` asigna como instrucción (`x = 5`, `v[i] = 3`, `Para i = 1 Hasta n`); dentro de una expresión sigue comparando.
2. **El perfil es una opción del intérprete, no un fork**: `parsear`, `ejecutar`, `ejecutarConEntrada`, `crearDepurador`, `construirDiagramas` y `verificarSintaxis` reciben `perfil`. Sin `perfil` se usa `PERFIL_OFICIAL`, así el corpus de paridad de HU-030 sigue igual, sin tocar sus esperados.
3. **Todos los puntos de la plataforma pasan `PERFIL_PLATAFORMA`**: el editor del alumno (Ejecutar, Probar, Paso a paso, Diagrama y sus marcadores de error), `DiagramaFlujo` de `@platform/ui` (consignas y panel docente), el Probar del docente y `cli.ts`, el punto de entrada de la imagen del sandbox (corrección con IA). El runner sigue corriendo `node /opt/pseint/run.js` sin opciones: el perfil no se puede cambiar desde afuera. La prueba de humo del workflow que publica la imagen exige el perfil nuevo.
4. **El árbitro sigue siendo PSeInt oficial**, ahora con esas dos opciones: el corpus `packages/pseint/tests/paridad-plataforma/` (15 casos) se generó con `generar_esperados.py BINARIO --perfil plataforma`.
5. **El runtime del CTR sube a `pseint-ts-1.3.0`** y la guía del tutor a 1.3.0: enseña lo mismo que corre la plataforma. El prompt del tutor no se toca.

## Consecuencias

- Un programa que antes andaba sin `Definir` ahora da error. Los ejercicios y consignas PSeInt cargados que no declaran sus variables tienen que corregirse (parte de contenido de HU-059, aparte de este código).
- Hay que publicar la imagen nueva del sandbox y apuntar `PSEINT_IMAGE` a su digest; con la imagen vieja, la corrección con IA juzgaría con el perfil anterior.
- `PERFIL.md` describe los dos perfiles; las divergencias deliberadas del ADR-064 valen para los dos.
