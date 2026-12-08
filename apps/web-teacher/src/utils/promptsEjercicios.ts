/**
 * Prompts que el docente copia desde «Importar ejercicio desde JSON» para que
 * su propia IA (ChatGPT, Claude, etc.) le devuelva un ejercicio listo para
 * pegar. Uno por lenguaje: cada uno fija el campo `language`, porque sin él la
 * plataforma toma el ejercicio como Python.
 *
 * El de PSeInt es el probado en la corrida 07 (02/12/2026,
 * testing-tutor/corridas/2026-12-02_corrida-07-tupad/prompts/prompt_ejercicio_pseint.md),
 * copiado tal cual: si se cambia, se cambia allá también.
 */

export const PROMPT_EJERCICIO_PYTHON = `Sos un asistente que genera ejercicios de programacion en Python para una plataforma de tutor socratico (UTN). A partir de la consigna que te doy al final, genera UN ejercicio como un UNICO objeto JSON valido, sin ningun texto antes ni despues del JSON (tiene que poder pegarse directo en la plataforma).

REGLA CRITICA (un solo archivo): el alumno resuelve TODO en UN solo archivo. La(s) clase(s) o funcion(es) y su bloque de prueba if __name__ == "__main__": van juntas. NUNCA pidas varios archivos ni uses import de modulos del alumno. Los test_cases deben referenciar las clases/funciones directamente (estan definidas en el mismo archivo), sin "from ... import ...".

Devolve EXACTAMENTE esta estructura, respetando los nombres de campo tal cual:

{
  "titulo": "string (1 a 200 caracteres)",
  "enunciado_md": "string en markdown con la consigna completa",
  "inicial_codigo": "string con codigo scaffold, o null si no aplica",
  "language": "python",
  "unidad_tematica": "UNO de: diagramas | secuenciales | condicionales | repetitivas | mixtos | funciones | manejo_errores | manejo_archivos | estructura_datos | recursividad | poo | poo_avanzada | relaciones_uml | colecciones | herencia_polimorfismo | interfaces_excepciones | genericos | bases_datos",
  "dificultad": "basica | intermedia | avanzada (o null)",
  "prerequisitos": { "sintacticos": ["..."], "conceptuales": ["..."] },
  "test_cases": [
    { "id": "t1", "name": "descripcion corta del test", "type": "pytest_assert", "code": "lineas de assert que referencian la clase/funcion directamente", "expected": null, "is_public": true, "weight": 1.0 }
  ],
  "rubrica": { "criterios": [ { "nombre": "...", "descripcion": "...", "puntaje_max": 5 } ] },
  "tutor_rules": { "prohibido_dar_solucion": true, "forzar_pregunta_antes_de_hint": false, "nivel_socratico_minimo": 1, "instrucciones_adicionales": "reglas especificas de este ejercicio, o null" },
  "banco_preguntas": {
    "n1": [ { "texto": "pregunta socratica", "senal_comprension": "que respuesta indica que entendio", "senal_alerta": "que respuesta indica confusion" } ],
    "n2": [], "n3": [], "n4": []
  },
  "misconceptions": [ { "descripcion": "error comun anticipado", "probabilidad_estimada": 0.6, "pregunta_diagnostica": "pregunta que lo hace visible" } ],
  "respuesta_pista": [ { "nivel": 1, "pista": "anti-solucion, nunca el codigo entero" } ],
  "heuristica_cierre": { "tests_min_pasados": 1, "heuristica": "cuando se puede dar por cerrado el ejercicio" },
  "anti_patrones": [ { "patron": "que NO debe hacer el tutor", "descripcion": "por que", "mensaje_orientacion": "que hacer en su lugar" } ],
  "created_via_ai": true
}

Reglas de contenido:
- "language" va SIEMPRE en "python".
- test_cases: usa "pytest_assert" para clases/funciones (code = los asserts); usa "stdin_stdout" para programas con input()/print, y ahi **code = la ENTRADA que se le pasa al programa por stdin** (un dato por linea si el programa hace varios input()), expected = la salida esperada exacta. Si el programa no lee nada, code = "". is_public true = el alumno lo ve; false = test oculto de control. weight es un numero mayor o igual a 0.
- banco_preguntas: N1 comprension del concepto, N2 aplicacion, N3 analisis/validacion, N4 sintesis. Cada pregunta es un objeto con texto + senal_comprension + senal_alerta (NUNCA strings sueltas).
- rubrica: cada criterio con puntaje_max mayor a 0 (el campo se llama puntaje_max, NO peso).
- No inventes misconceptions implausibles. Mejor pocas y buenas.

CONSIGNA DEL EJERCICIO (reemplaza esta linea por lo que quieras que resuelva el alumno):
[Describi aca el ejercicio: clase(s)/funcion(es), atributos, validaciones, metodos, lo que debe probar, etc.]`

export const PROMPT_EJERCICIO_PSEINT = `Sos un asistente que genera ejercicios de programacion en PSeInt para una plataforma de tutor socratico (UTN, Preuniversitario de la TUPaD). A partir de la consigna que te doy al final, genera UN ejercicio como un UNICO objeto JSON valido, sin ningun texto antes ni despues del JSON (tiene que poder pegarse directo en la plataforma, en Banco de ejercicios > Importar JSON).

REGLAS CRITICAS DE PSEINT (perfil de la plataforma):
- El programa es UN solo algoritmo: \`Algoritmo nombre_sin_espacios\` ... \`FinAlgoritmo\`. No uses SubProceso ni Funcion salvo que la consigna lo pida.
- \`Definir\` es OBLIGATORIO: toda variable se declara antes de usarse, con UN solo tipo por linea (\`Definir nota Como Real\`). Tipos: Entero, Real, Cadena, Logico. Nunca \`Definir a, b Como Entero, Real\`.
- \`<-\` asigna (\`=\` tambien asigna). Escribi las asignaciones con \`<-\`. Para COMPARAR se usa SOLO \`==\` (\`Si nota == 10 Entonces\`, \`Mientras opcion == 1 Hacer\`): un \`=\` dentro de una condicion o de un Escribir es error de sintaxis en la plataforma. Los otros comparadores son \`<>\`, \`<\`, \`>\`, \`<=\` y \`>=\`.
- Los mensajes se muestran con \`Escribir\` y se leen con \`Leer\`. El programa NO repite lo que el alumno tipea.
- Sin tildes ni enies en NOMBRES de variables y del algoritmo. En los textos entre comillas si se pueden usar.
- NUNCA uses como nombre de variable una palabra reservada ni un nombre de tipo: \`numero\`, \`numerico\`, \`entero\`, \`real\`, \`caracter\`, \`texto\`, \`cadena\`, \`logico\`, \`y\`, \`o\`, \`no\`, \`mod\`. PSeInt da error de sintaxis («"numero" es una palabra reservada»). Usa \`valor\`, \`n\`, \`num1\`, etc. Tampoco llames a una variable igual que el algoritmo.
- \`Escribir a, b\` pega los valores SIN separador: los espacios van dentro de las comillas (\`Escribir "El mayor es ", m\` muestra \`El mayor es 9\`). El enunciado y expected tienen que reflejar eso.
- A una variable \`Entero\` no se le puede asignar ni leer un valor con decimales (es error de ejecucion): si algun test ingresa o calcula decimales, la variable es \`Real\`. Para division entera usa \`trunc(a / b)\` y para el resto \`MOD\`.

Devolve EXACTAMENTE esta estructura, respetando los nombres de campo tal cual:

{
  "titulo": "string (1 a 200 caracteres)",
  "enunciado_md": "string en markdown con la consigna completa, con un ejemplo de ejecucion (lo que se escribe y lo que se ve)",
  "inicial_codigo": "Algoritmo nombre\\n\\t// pista corta de por donde empezar, sin la solucion\\nFinAlgoritmo",
  "language": "pseint",
  "unidad_tematica": "UNO de: diagramas | secuenciales | condicionales | repetitivas | mixtos | funciones",
  "dificultad": "basica | intermedia | avanzada (o null)",
  "prerequisitos": { "sintacticos": ["..."], "conceptuales": ["..."] },
  "test_cases": [
    { "id": "t01", "name": "descripcion corta", "type": "stdin_stdout", "code": "entrada, un dato por linea, terminando en \\n", "expected": "salida exacta, cada Escribir en su linea, terminando en \\n", "is_public": true, "weight": 1.0 }
  ],
  "rubrica": { "criterios": [ { "nombre": "...", "descripcion": "...", "puntaje_max": 5 } ] },
  "tutor_rules": { "prohibido_dar_solucion": true, "forzar_pregunta_antes_de_hint": false, "nivel_socratico_minimo": 1, "instrucciones_adicionales": "reglas especificas de este ejercicio, o null" },
  "banco_preguntas": {
    "n1": [ { "texto": "pregunta socratica", "senal_comprension": "que respuesta indica que entendio", "senal_alerta": "que respuesta indica confusion" } ],
    "n2": [], "n3": [], "n4": []
  },
  "misconceptions": [ { "descripcion": "error comun anticipado", "probabilidad_estimada": 0.6, "pregunta_diagnostica": "pregunta que lo hace visible" } ],
  "respuesta_pista": [ { "nivel": 1, "pista": "anti-solucion, nunca el codigo entero" } ],
  "heuristica_cierre": { "tests_min_pasados": 1, "heuristica": "cuando se puede dar por cerrado el ejercicio" },
  "anti_patrones": [ { "patron": "que NO debe hacer el tutor", "descripcion": "por que", "mensaje_orientacion": "que hacer en su lugar" } ],
  "created_via_ai": true
}

Reglas de contenido:
- "language" va SIEMPRE en "pseint". Sin ese campo la plataforma lo toma como Python y las pruebas no corren.
- test_cases: en PSeInt SOLO existe "stdin_stdout" (nada de pytest_assert). code = la ENTRADA por stdin, un dato por linea (si el programa no lee nada, code = ""). expected = la salida EXACTA: cada Escribir es una linea, incluidos los mensajes que piden datos ("Ingresa la nota:"), en el mismo orden y con el mismo texto que el enunciado. Lo que el alumno tipea NO aparece en expected.
- Los numeros Real se muestran como PSeInt los muestra: hasta 10 decimales y sin ceros al final (7.5, no 7.50; 8, no 8.0; 43/6 da 7.1666666667, redondeado en el decimo). Si no queres numeros largos en expected, elegi entradas que den resultados exactos.
- En PSeInt \`-3 MOD 2\` da -1: para par/impar compara \`MOD 2 == 0\`, no \`MOD 2 == 1\`.
- Al menos 2 tests publicos y 2 ocultos; los ocultos prueban bordes (el limite exacto de una condicion, el cero, un negativo si la consigna lo permite).
- El texto de cada Escribir del enunciado y de expected tiene que ser identico, caracter por caracter: si no, el alumno no puede pasar las pruebas aunque su algoritmo este bien.
- banco_preguntas: N1 comprension del concepto, N2 aplicacion, N3 analisis/validacion, N4 sintesis. Cada pregunta es un objeto con texto + senal_comprension + senal_alerta (NUNCA strings sueltas).
- rubrica: cada criterio con puntaje_max mayor a 0 (el campo se llama puntaje_max, NO peso).
- No inventes misconceptions implausibles. Mejor pocas y buenas.

CONSIGNA DEL EJERCICIO (reemplaza esta linea por lo que quieras que resuelva el alumno):
[Describi aca el ejercicio: que pide, que datos lee, que muestra, las condiciones o repeticiones, y un ejemplo.]`
