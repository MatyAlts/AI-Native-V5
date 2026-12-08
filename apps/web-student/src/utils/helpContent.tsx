// La regla de evitar Unicode (cp1252 en Windows) aplica a stdout de scripts Python, no a TSX servido al browser.
import type { ReactNode } from "react"

type HelpContentMap = Record<string, ReactNode>

export const helpContent: HelpContentMap = {
  episode: (
    <div className="space-y-4 text-muted-soft">
      <p className="text-lg font-medium text-[var(--text-inverse)]">
        Tutor Socratico de Programacion
      </p>
      <p>
        Esta es tu estacion de trabajo para resolver trabajos prácticos (TPs) con asistencia de un
        tutor socratico. El tutor no te da la respuesta directa — te guia con preguntas para que
        construyas tu solucion.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Seleccionar comision:</strong> Arriba a la derecha elegis la comision en la que
          estas cursando.
        </li>
        <li>
          <strong>Elegir TP:</strong> Se listan las tareas disponibles de tu comision. Haz clic en
          una para abrir el episodio.
        </li>
        <li>
          <strong>Descargar:</strong> <em>Borrador</em> es lo que tenes ahora en el editor;{" "}
          <em>lo entregado</em> es lo que vio tu docente al corregir.
        </li>
        <li>
          <strong>Enunciado:</strong> Panel colapsable arriba del editor con la consigna de la TP.
        </li>
        <li>
          <strong>Editor de codigo:</strong> Escribis tu codigo en el lenguaje de la TP. Python y
          PSeInt se ejecutan en tu navegador; cada Leer de PSeInt y cada input() de Python te piden
          el dato en un campo debajo de la salida: lo escribis y apretas Enter. Java se compila y
          corre en el servidor.
        </li>
        <li>
          <strong>Diagrama (PSeInt):</strong> En el panel de salida, la pestana Diagrama dibuja tu
          algoritmo como diagrama de flujo y se actualiza mientras escribis. Si hay un error de
          sintaxis, te muestra la linea y deja el ultimo diagrama sin errores. Mirarlo no ejecuta tu
          codigo.
        </li>
        <li>
          <strong>Paso a paso y prueba de escritorio (PSeInt):</strong> El boton Paso a paso corre
          tu algoritmo de a una instruccion: el editor resalta la linea que sigue y arriba dice su
          numero. Con Siguiente paso avanzas una instruccion; con Continuar llega hasta el final;
          con Detener volves a editar. Cada condicion de un Si, Mientras o Repetir es un paso, y la
          cabecera de un Para es un paso por vuelta. En la pestana Salida aparece la prueba de
          escritorio: una fila por paso, con el valor de cada variable despues de ese paso y lo que
          escribio. Una variable solo definida se ve vacia hasta que le asignas algo. Si cambias el
          codigo, el paso a paso se detiene. No cuenta como una ejecucion ni como una prueba.
        </li>
        <li>
          <strong>Chat con el tutor:</strong> A la derecha. Enter envia. Shift+Enter agrega una
          linea.
        </li>
        <li>
          <strong>Mis notas:</strong> Anota tu razonamiento y tus dudas mientras resolves. El tutor
          puede leer las notas de este episodio para ayudarte.
        </li>
        <li>
          <strong>Cerrar episodio:</strong> Cuando termines, cerras el episodio y recibis una
          devolucion sobre como trabajaste.
        </li>
        <li>
          <strong>Errores de la plataforma:</strong> Si la plataforma falla (no carga, Probar no
          responde, algo se rompe), usa el boton &quot;Errores de la plataforma&quot;: le llega a
          los desarrolladores con el ejercicio adjunto, para que la plataforma siga mejorando. Las
          dudas sobre el ejercicio preguntaselas al tutor.
        </li>
        <li>
          <strong>Cambiar TP:</strong> Cierra el episodio actual y volves al selector. No perdes lo
          hecho: queda registrado en el CTR.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Consejo:</p>
        <p className="text-sm mt-1">
          Si recargas la pestana (F5), tu episodio se recupera automáticamente. Si cerras la
          pestana, el episodio queda abierto pero volves al selector la proxima vez.
        </p>
      </div>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-warning font-medium">Que mira la devolucion:</p>
        <ul className="text-sm mt-2 space-y-1">
          <li>
            <strong>Constancia:</strong> si trabajaste de forma sostenida, sin tantas pausas.
          </li>
          <li>
            <strong>Codigo y charla:</strong> si lo que escribis en el codigo va de la mano con lo
            que le contas al tutor.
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
        Despues de cerrar un episodio, podes dejar una reflexion metacognitiva de un minuto: lo que
        penso, lo que te trabo, lo que aprendiste. Aca podes releerlas cuando quieras.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Solo tuyas:</strong> el listado filtra por tu identidad — nadie mas ve tus
          reflexiones, ni el docente ni otros alumnos.
        </li>
        <li>
          <strong>No se califican:</strong> no hay nota ni feedback. Son para vos.
        </li>
        <li>
          <strong>Append-only:</strong> una vez enviada queda registrada en la cadena criptografica
          del episodio (ADR-035). No se editan ni se borran.
        </li>
        <li>
          <strong>No cambian tu devolucion:</strong> el sistema no las usa para mirar como
          trabajaste (ADR-027). Las podes dejar en blanco sin penalizacion.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-warning font-medium">Como volves a ver una?</p>
        <p className="text-sm mt-1">
          Aparecen ordenadas de mas reciente a mas antigua. Cada card muestra la TP, la fecha de
          cierre del episodio y las tres respuestas tal como las escribiste.
        </p>
      </div>
    </div>
  ),
  misNotas: (
    <div className="space-y-4 text-muted-soft">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Mis notas</p>
      <p>
        Todas tus entregas calificadas de esta comision, en un solo lugar — aunque el docente haya
        archivado el trabajo practico despues de corregirlo.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Con nota:</strong> entregas ya calificadas. Hace click para ver la correccion
          completa del docente y el codigo que entregaste en cada ejercicio, que podes descargar.
        </li>
        <li>
          <strong>Sin corregir todavia:</strong> ya entregaste, el docente todavia no la reviso.
        </li>
        <li>
          <strong>Por comision:</strong> si cursas mas de una materia, elegis cual ver arriba.
        </li>
      </ul>
    </div>
  ),
  campusCurso: (
    <div className="space-y-4 text-muted-soft">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Tu curso</p>
      <p>
        La pagina de tu curso: arriba, la bienvenida que preparo tu docente; abajo, las unidades en
        el orden en que se cursan.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Unidades:</strong> cada tarjeta es una unidad. Hace click para ver su introduccion
          y sus trabajos practicos. La tarjeta te dice en que estado esta (En curso, Entregada ·
          falta correccion, Completa o cuando abre), cuantos trabajos tiene y cuantos ya entregaste.
          Una unidad queda Completa cuando tu docente corrigio todos sus trabajos.
        </li>
        <li>
          <strong>Tu avance:</strong> arriba a la derecha, cuantas unidades completaste (todos sus
          trabajos corregidos).
        </li>
        <li>
          <strong>Unidades que todavia no abrieron:</strong> muestran la fecha en que abren. Hasta
          ese dia no se pueden abrir.
        </li>
        <li>
          <strong>Mis notas y Mi progreso:</strong> se abren ya filtrados por este curso.
        </li>
        <li>
          <strong>Barra de la izquierda:</strong> &quot;Mis cursos&quot; te lleva al inicio y cada
          curso te trae a su pagina.
        </li>
        <li>
          <strong>Salir de la comision:</strong> arriba a la derecha. Tu trabajo (entregas, notas y
          episodios) queda guardado; para volver, entra de nuevo con el codigo de la comision.
        </li>
      </ul>
    </div>
  ),
  campusUnidad: (
    <div className="space-y-4 text-muted-soft">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Unidad</p>
      <p>Cada unidad tiene dos pestanas.</p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Introduccion:</strong> el material que preparo tu docente para arrancar la unidad.
        </li>
        <li>
          <strong>Trabajos practicos:</strong> los TPs publicados de la unidad, cada uno con su
          estado, cuando vence y cuantos ejercicios llevas hechos. Hace click en uno para trabajarlo
          con el tutor, como siempre.
        </li>
        <li>
          <strong>Estas listo para el TP?:</strong> si tu docente lo armo, al final de la
          introduccion hay una lista de cosas que tenes que saber hacer. Marcalas todas y confirma
          para habilitar los TPs de la unidad. Si ya habias empezado un TP, lo seguis igual.
        </li>
        <li>
          <strong>Ver lo que hiciste:</strong> en cada ejercicio terminado, y en el resultado de tu
          entrega, podes volver a ver la consigna, tu codigo y tu conversacion con el tutor. Es solo
          lectura: no cambia nada ni cuenta como trabajar de nuevo. Si reabriste el ejercicio,
          arriba aparece cada intento.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-warning font-medium">Que significa cada estado?</p>
        <ul className="text-sm mt-1 space-y-1">
          <li>
            <strong>Pendiente:</strong> todavia no completaste ningun ejercicio.
          </li>
          <li>
            <strong>En curso:</strong> completaste al menos un ejercicio, o el docente te lo
            devolvio para corregir.
          </li>
          <li>
            <strong>Esperando correccion:</strong> ya lo entregaste; falta que el docente lo
            corrija.
          </li>
          <li>
            <strong>Calificado:</strong> el docente ya lo corrigio; al lado ves la nota.
          </li>
        </ul>
      </div>
    </div>
  ),
}
