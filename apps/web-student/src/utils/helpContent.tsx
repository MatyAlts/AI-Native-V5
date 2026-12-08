// La regla de evitar Unicode (cp1252 en Windows) aplica a stdout de scripts Python, no a TSX servido al browser.
import type { ReactNode } from "react"

type HelpContentMap = Record<string, ReactNode>

export const helpContent: HelpContentMap = {
  episode: (
    <div className="space-y-4 text-muted-soft">
      <p className="text-lg font-medium text-[var(--text-inverse)]">
        Tutor socrático de programación
      </p>
      <p>
        Esta es tu estación de trabajo para resolver trabajos prácticos (TPs) con asistencia de un
        tutor socrático. El tutor no te da la respuesta directa — te guía con preguntas para que
        construyas tu solución.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Seleccionar comisión:</strong> Arriba a la derecha elegís la comisión en la que
          estás cursando.
        </li>
        <li>
          <strong>Elegir TP:</strong> Se listan las tareas disponibles de tu comisión. Hacé clic en
          una para abrir el episodio.
        </li>
        <li>
          <strong>Descargar:</strong> <em>Borrador</em> es lo que tenés ahora en el editor;{" "}
          <em>lo entregado</em> es lo que vio tu docente al corregir.
        </li>
        <li>
          <strong>Enunciado:</strong> Panel colapsable arriba del editor con la consigna de la TP.
        </li>
        <li>
          <strong>Editor de código:</strong> Escribís tu código en el lenguaje de la TP. Python y
          PSeInt se ejecutan en tu navegador; cada Leer de PSeInt y cada input() de Python te piden
          el dato en un campo debajo de la salida: lo escribís y apretás Enter. Java se compila y
          corre en el servidor.
        </li>
        <li>
          <strong>Diagrama (PSeInt):</strong> En el panel de salida, la pestaña Diagrama dibuja tu
          algoritmo como diagrama de flujo y se actualiza mientras escribís. Si hay un error de
          sintaxis, te muestra la línea y deja el último diagrama sin errores. Mirarlo no ejecuta tu
          código.
        </li>
        <li>
          <strong>Paso a paso y prueba de escritorio (PSeInt):</strong> El botón Paso a paso corre
          tu algoritmo de a una instrucción: el editor resalta la línea que sigue y arriba dice su
          número. Con Siguiente paso avanzás una instrucción; con Continuar llega hasta el final;
          con Detener volvés a editar. Cada condición de un Si, Mientras o Repetir es un paso, y la
          cabecera de un Para es un paso por vuelta. En la pestaña Salida aparece la prueba de
          escritorio: una fila por paso, con el valor de cada variable después de ese paso y lo que
          escribió. Una variable solo definida se ve vacía hasta que le asignás algo. Si cambiás el
          código, el paso a paso se detiene. No cuenta como una ejecución ni como una prueba.
        </li>
        <li>
          <strong>Chat con el tutor:</strong> A la derecha. Enter envía. Shift+Enter agrega una
          línea.
        </li>
        <li>
          <strong>Mis notas:</strong> Anotá tu razonamiento y tus dudas mientras resolvés. El tutor
          puede leer las notas de este episodio para ayudarte.
        </li>
        <li>
          <strong>Cerrar episodio:</strong> Cuando termines, cerrás el episodio y recibís una
          devolución sobre cómo trabajaste.
        </li>
        <li>
          <strong>Errores de la plataforma:</strong> Si la plataforma falla (no carga, Probar no
          responde, algo se rompe), usá el botón &quot;Errores de la plataforma&quot;: le llega a
          los desarrolladores con el ejercicio adjunto, para que la plataforma siga mejorando. Las
          dudas sobre el ejercicio preguntáselas al tutor.
        </li>
        <li>
          <strong>Cambiar TP:</strong> Cierra el episodio actual y volvés al selector. No perdés lo
          hecho: queda registrado en el CTR.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Consejo:</p>
        <p className="text-sm mt-1">
          Si recargás la pestaña (F5), tu episodio se recupera automáticamente. Si cerrás la
          pestaña, el episodio queda abierto pero volvés al selector la próxima vez.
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
          <strong>Tu avance:</strong> arriba a la derecha, cuántas unidades completaste (todos sus
          trabajos corregidos).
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
