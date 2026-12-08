// La regla de evitar Unicode (cp1252 en Windows) aplica a stdout de scripts Python, no a TSX servido al browser.
import type { ReactNode } from "react"

type HelpContentMap = Record<string, ReactNode>

export const helpContent: HelpContentMap = {
  // HU-101: describe el flujo de hoy (se entra al ejercicio desde el campus).
  episode: (
    <div className="space-y-4 text-muted-soft">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Tu ejercicio</p>
      <p>
        Acá resolvés un ejercicio de tu trabajo práctico. Llegaste desde el campus: Mis materias, tu
        curso, la unidad, el trabajo práctico y el ejercicio. El tutor socrático te acompaña con
        preguntas para que llegues vos a la solución: no te la da hecha.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Consigna:</strong> a la izquierda, lo que te pide el ejercicio. Leela con calma
          antes de escribir código.
        </li>
        <li>
          <strong>Editor:</strong> escribís tu código en el lenguaje del ejercicio. Python y PSeInt
          corren en tu navegador; cada Leer de PSeInt y cada input() de Python te piden el dato en
          un campo debajo de la salida: lo escribís y apretás Enter. Java se compila y corre en el
          servidor.
        </li>
        <li>
          <strong>Ejecutar:</strong> corre tu programa y te muestra lo que escribe, para que veas
          cómo se comporta.
        </li>
        <li>
          <strong>Probar:</strong> corre tu código contra los casos de prueba del ejercicio y te
          dice cuáles pasan y cuáles no.
        </li>
        <li>
          <strong>Paso a paso (PSeInt):</strong> corre tu algoritmo de a una instrucción: el editor
          resalta la línea que sigue. Con Siguiente paso avanzás una instrucción; con Continuar
          llega hasta el final; con Detener volvés a editar. En la pestaña Salida aparece la prueba
          de escritorio: una fila por paso, con el valor de cada variable y lo que escribió. Si
          cambiás el código, el paso a paso se detiene. No cuenta como una ejecución ni como una
          prueba.
        </li>
        <li>
          <strong>Diagrama (PSeInt):</strong> en el panel de salida, la pestaña Diagrama dibuja tu
          algoritmo como diagrama de flujo y se actualiza mientras escribís. Si hay un error de
          sintaxis, te muestra la línea y deja el último diagrama sin errores. Con Ver en grande lo
          abrís en una ventana más amplia (se cierra con Escape). Mirarlo no ejecuta tu código.
        </li>
        <li>
          <strong>Mis notas:</strong> anotá tu razonamiento y tus dudas mientras resolvés. El tutor
          puede leer las notas de este ejercicio para ayudarte.
        </li>
        <li>
          <strong>Tutor:</strong> a la derecha. Contale qué estás pensando o dónde te trabaste: te
          responde con preguntas y pistas, nunca con la solución. Enter envía; Shift+Enter agrega
          una línea.
        </li>
        <li>
          <strong>Seguir después:</strong> salís ahora y retomás el ejercicio más tarde, justo donde
          lo dejaste.
        </li>
        <li>
          <strong>Cerrar episodio:</strong> cuando terminás, cerrás el ejercicio. Queda marcado como
          hecho, volvés a tu trabajo práctico y recibís una devolución sobre cómo trabajaste.
        </li>
        <li>
          <strong>Errores de la plataforma:</strong> si la plataforma falla (no carga, Probar no
          responde, algo se rompe), avisá con ese botón: le llega a los desarrolladores con el
          ejercicio adjunto. Las dudas sobre el ejercicio preguntáselas al tutor.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Consejo:</p>
        <p className="text-sm mt-1">
          Antes de cerrar, apretá Probar. En Python y PSeInt, si cerrás sin probar o con alguna
          prueba que no pasa, te preguntamos antes para que puedas volver al ejercicio. Si recargás
          la pestaña (F5), tu trabajo se recupera solo.
        </p>
      </div>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-warning font-medium">Qué mira la devolución:</p>
        <ul className="text-sm mt-2 space-y-1">
          <li>
            <strong>Constancia:</strong> si trabajaste de forma sostenida, sin tantas pausas.
          </li>
          <li>
            <strong>Código y charla:</strong> si lo que escribís en el código va de la mano con lo
            que le contás al tutor.
          </li>
          <li>
            <strong>Tus consultas:</strong> si tus preguntas al tutor siguen un hilo, en vez de
            saltar de un tema a otro.
          </li>
        </ul>
      </div>
    </div>
  ),
  reflexiones: (
    <div className="space-y-4 text-muted-soft">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Mis reflexiones</p>
      <p>
        Después de cerrar un episodio, podés dejar una reflexión metacognitiva de un minuto: lo que
        pensaste, lo que te trabó, lo que aprendiste. Acá podés releerlas cuando quieras.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Solo tuyas:</strong> el listado filtra por tu identidad — nadie más ve tus
          reflexiones, ni el docente ni otros alumnos.
        </li>
        <li>
          <strong>No se califican:</strong> no hay nota ni feedback. Son para vos.
        </li>
        <li>
          <strong>Append-only:</strong> una vez enviada queda registrada en la cadena criptográfica
          del episodio (ADR-035). No se editan ni se borran.
        </li>
        <li>
          <strong>No cambian tu devolución:</strong> el sistema no las usa para mirar cómo
          trabajaste (ADR-027). Las podés dejar en blanco sin penalización.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-warning font-medium">¿Cómo volvés a ver una?</p>
        <p className="text-sm mt-1">
          Aparecen ordenadas de más reciente a más antigua. Cada card muestra la TP, la fecha de
          cierre del episodio y las tres respuestas tal como las escribiste.
        </p>
      </div>
    </div>
  ),
  misNotas: (
    <div className="space-y-4 text-muted-soft">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Mis notas</p>
      <p>
        Todas tus entregas calificadas de esta comisión, en un solo lugar — aunque el docente haya
        archivado el trabajo práctico después de corregirlo.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Con nota:</strong> entregas ya calificadas. Hacé clic para ver la corrección
          completa del docente y el código que entregaste en cada ejercicio, que podés descargar.
        </li>
        <li>
          <strong>Sin corregir todavía:</strong> ya entregaste, el docente todavía no la revisó.
        </li>
        <li>
          <strong>Por comisión:</strong> si cursás más de una materia, elegís cuál ver arriba.
        </li>
      </ul>
    </div>
  ),
  campusCurso: (
    <div className="space-y-4 text-muted-soft">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Tu curso</p>
      <p>
        La página de tu curso: arriba, la bienvenida que preparó tu docente; abajo, las unidades en
        el orden en que se cursan.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Unidades:</strong> cada tarjeta es una unidad. Hacé clic para ver su introducción
          y sus trabajos prácticos. La tarjeta te dice en qué estado está (En curso, Entregada ·
          falta corrección, Completa o cuándo abre), cuántos trabajos tiene y cuántos ya entregaste.
          Una unidad queda Completa cuando tu docente corrigió todos sus trabajos.
        </li>
        <li>
          <strong>Tu avance:</strong> arriba a la derecha, cuántas unidades tenés corregidas (todos
          sus trabajos con nota). Si entregaste una unidad y tu docente todavía no la corrigió,
          abajo dice cuántas están entregadas esperando corrección.
        </li>
        <li>
          <strong>Unidades que todavía no abrieron:</strong> muestran la fecha en que abren. Hasta
          ese día no se pueden abrir.
        </li>
        <li>
          <strong>Mis notas y Mi progreso:</strong> se abren ya filtrados por este curso.
        </li>
        <li>
          <strong>Barra de la izquierda:</strong> &quot;Mis cursos&quot; te lleva al inicio y cada
          curso te trae a su página.
        </li>
        <li>
          <strong>Salir de la comisión:</strong> arriba a la derecha. Tu trabajo (entregas, notas y
          episodios) queda guardado; para volver, entrá de nuevo con el código de la comisión.
        </li>
      </ul>
    </div>
  ),
  campusUnidad: (
    <div className="space-y-4 text-muted-soft">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Unidad</p>
      <p>Cada unidad tiene dos pestañas.</p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Introducción:</strong> el material que preparó tu docente para arrancar la unidad.
        </li>
        <li>
          <strong>Trabajos prácticos:</strong> los TPs publicados de la unidad, cada uno con su
          estado, cuándo vence y cuántos ejercicios llevás hechos. Hacé clic en uno para trabajarlo
          con el tutor, como siempre.
        </li>
        <li>
          <strong>¿Estás listo para el TP?:</strong> si tu docente lo armó, al final de la
          introducción hay una lista de cosas que tenés que saber hacer. Marcalas todas y confirmá
          para habilitar los TPs de la unidad. Si ya habías empezado un TP, lo seguís igual.
        </li>
        <li>
          <strong>Ver lo que hiciste:</strong> en cada ejercicio terminado, y en el resultado de tu
          entrega, podés volver a ver la consigna, tu código y tu conversación con el tutor. Es solo
          lectura: no cambia nada ni cuenta como trabajar de nuevo. Si reabriste el ejercicio,
          arriba aparece cada intento.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-warning font-medium">¿Qué significa cada estado?</p>
        <ul className="text-sm mt-1 space-y-1">
          <li>
            <strong>Pendiente:</strong> todavía no completaste ningún ejercicio.
          </li>
          <li>
            <strong>En curso:</strong> completaste al menos un ejercicio, o el docente te lo
            devolvió para corregir.
          </li>
          <li>
            <strong>Esperando corrección:</strong> ya lo entregaste; falta que el docente lo
            corrija.
          </li>
          <li>
            <strong>Calificado:</strong> el docente ya lo corrigió; al lado ves la nota.
          </li>
        </ul>
      </div>
    </div>
  ),
}
