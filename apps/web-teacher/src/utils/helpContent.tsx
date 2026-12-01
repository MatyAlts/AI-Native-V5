// Contenido en espanol SIN tildes para evitar problemas de encoding en Windows/cp1252.
import type { ReactNode } from "react"

type HelpContentMap = Record<string, ReactNode>

export const helpContent: HelpContentMap = {
  home: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Tus comisiones</p>
      <p>
        Arriba, "Para atender hoy": los pedidos de ayuda sin responder y las entregas sin corregir
        de todas tus comisiones, cada uno con su link. Abajo, una card por comision con 4 KPIs
        (alumnos, entregas sin corregir, episodios cerrados esta semana, alertas). "Ver cohorte"
        abre como avanza la clase; "Corregir" abre Correcciones.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>alumnos:</strong> total de inscriptos en la comision (campo n_students del
          endpoint cohort progression).
        </li>
        <li>
          <strong>episodios sem.:</strong> episodios cerrados acumulados de los estudiantes con
          datos. Es un proxy conservador hasta que haya endpoint dedicado por ventana temporal.
        </li>
        <li>
          <strong>alertas:</strong> cantidad de estudiantes con al menos una alerta predictiva
          activa en la cohorte (ADR-022). Combina las 3 alertas pedagogicas: regresion vs cohorte (z
          &lt; -1σ), cuartil inferior (Q1) y slope negativo significativo (&lt; -0.3). Si la cohorte
          tiene menos de 5 estudiantes con slope longitudinal computable, la card muestra "—"
          (privacidad k-anonymity, RN-131). El hover del KPI lista el breakdown por tipo. La lista
          detallada por estudiante esta disponible desde el drill-down.
        </li>
        <li>
          <strong>sin corregir:</strong> entregas enviadas que esperan tu nota (las mismas que
          cuenta Correcciones).
        </li>
        <li>
          <strong>Ver cohorte:</strong> navega a "Como avanza la clase" preseleccionando esta
          comision. Desde ahi se entra al detalle de cada alumno.
        </li>
        <li>
          <strong>Uso del tutor:</strong> lo que antes se llamaba intentos adversos vive ahora en el
          menu, dentro de "Mis alumnos".
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">Sin comisiones asignadas?</p>
        <p className="text-sm mt-1">
          Pedile al admin que te asigne via bulk-import (ADR-029) o que cree una comision desde
          web-admin con tu rol docente activo.
        </p>
      </div>
    </div>
  ),

  export: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Exportar Dataset Academico</p>
      <p>
        Genera un dataset anonimizado con los episodios, eventos y clasificaciones N4 de una
        cohorte. Los pseudonimos de estudiantes se hashean con tu salt de investigacion.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Comision (UUID):</strong> El identificador de la comision cuya cohorte vas a
          exportar. Obligatorio.
        </li>
        <li>
          <strong>Salt de anonimizacion:</strong> Clave de al menos 16 caracteres para hashear los
          pseudonimos. Con el mismo salt podras correlacionar datasets futuros con este.
        </li>
        <li>
          <strong>Periodo (dias):</strong> Ventana de tiempo hacia atras desde hoy. Por defecto 90
          dias.
        </li>
        <li>
          <strong>Alias de cohorte:</strong> Nombre libre que identifica el dataset en el archivo
          descargado (ej. UTN_2026_P2).
        </li>
        <li>
          <strong>Incluir prompts:</strong> Incluye el texto de los prompts en el dataset. Activar
          solo si es necesario para el analisis: incrementa el riesgo de re-identificacion.
        </li>
        <li>
          <strong>Generar dataset:</strong> Encola el job. El panel de progreso muestra el estado en
          tiempo real; cuando llega a "Completado" aparece el boton de descarga.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Importante:</p>
        <p className="text-sm mt-1">
          Guarda el salt en un lugar seguro. Sin el mismo salt no podras correlacionar este dataset
          con exportaciones posteriores de la misma cohorte.
        </p>
      </div>
      <div className="bg-danger/50 p-4 rounded-lg mt-2 border border-danger">
        <p className="text-[var(--danger-text)] font-medium">Advertencia:</p>
        <p className="text-sm mt-1">
          Activar "Incluir prompts" expone texto libre que puede contener informacion
          re-identificable. Usarlo solo con aprobacion del comite de etica del piloto.
        </p>
      </div>
    </div>
  ),

  kappaRating: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">
        Inter-rater Agreement (Kappa)
      </p>
      <p>
        Procedimiento intercoder para calcular el coeficiente Kappa de Cohen entre el juicio humano
        del docente y las predicciones del clasificador automatico N4. Target de la tesis: kappa ≥
        0.6.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Episodios cargados:</strong> La lista muestra los episodios asignados al batch con
          la prediccion del modelo visible a la derecha.
        </li>
        <li>
          <strong>Etiquetar:</strong> Para cada episodio, selecciona tu propia clasificacion usando
          uno de los tres botones de categoria. La seleccion queda resaltada con un anillo azul.
        </li>
        <li>
          <strong>Delegacion pasiva:</strong> El estudiante delego la resolucion al tutor sin
          apropiacion real del conocimiento.
        </li>
        <li>
          <strong>Apropiacion superficial:</strong> El estudiante mostro comprension parcial o
          aplicacion mecanica sin profundidad.
        </li>
        <li>
          <strong>Apropiacion reflexiva:</strong> El estudiante demostro comprension profunda,
          pensamiento critico y autonomia.
        </li>
        <li>
          <strong>Calcular Kappa:</strong> Se habilita cuando todos los episodios estan etiquetados.
          Muestra el valor kappa, la interpretacion, la matriz de confusion y el acuerdo por clase.
        </li>
        <li>
          <strong>Reiniciar:</strong> Borra todas las etiquetas para empezar de nuevo.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Nota:</p>
        <p className="text-sm mt-1">
          Para el protocolo de tesis, dos docentes deben etiquetar de forma independiente el mismo
          batch de 50 episodios y luego comparar los resultados via kappa. Ver
          docs/pilot/kappa-workflow.md para el procedimiento completo.
        </p>
      </div>
    </div>
  ),

  materiales: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Materiales del Curso</p>
      <p>
        Gestión del corpus del RAG (Retrieval-Augmented Generation). Los materiales subidos son
        indexados automáticamente y el tutor socratico los usa para responder consultas de
        estudiantes.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Subir material:</strong> Selecciona un archivo PDF, Markdown (.md), texto (.txt) o
          ZIP de codigo. Tamano maximo: 50 MB por archivo.
        </li>
        <li>
          <strong>Pipeline de indexacion:</strong> Cada archivo pasa por: Subido → Extrayendo texto
          → Particionando → Embeddings → Indexado. Los estados intermedios pulsan en la tabla.
        </li>
        <li>
          <strong>Indexado:</strong> El material esta disponible para el RAG. El numero de chunks se
          muestra en la columna "Chunks".
        </li>
        <li>
          <strong>Error:</strong> Algo fallo en el pipeline (ej. PDF corrupto, ZIP sin codigo
          valido). El mensaje de error aparece debajo del nombre del archivo.
        </li>
        <li>
          <strong>Eliminar:</strong> Soft delete. El RAG deja de usar ese material en consultas
          futuras; los episodios pasados no se modifican.
        </li>
        <li>
          <strong>Refrescar:</strong> Actualiza la lista manualmente. Los materiales en
          procesamiento se refrescan automáticamente cada 2 segundos.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Consejo:</p>
        <p className="text-sm mt-1">
          Subir el material antes de que los estudiantes empiecen a usarlo. El tutor solo puede
          citar material ya indexado (estado "Indexado").
        </p>
      </div>
    </div>
  ),

  progression: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Progresion Longitudinal</p>
      <p>
        Analisis de la trayectoria de aprendizaje de cada estudiante a lo largo del cuatrimestre,
        basado en las clasificaciones N4 de sus episodios.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Mejorando:</strong> El estudiante muestra una tendencia positiva hacia Apropiacion
          Reflexiva en sus ultimos episodios.
        </li>
        <li>
          <strong>Estable:</strong> La clasificacion del estudiante no muestra una tendencia clara
          de mejora ni deterioro.
        </li>
        <li>
          <strong>Empeorando:</strong> Los ultimos episodios muestran regresion hacia categorias de
          menor apropiacion.
        </li>
        <li>
          <strong>Datos insuficientes:</strong> El estudiante tiene menos de 3 episodios
          clasificados, no hay datos suficientes para calcular tendencia.
        </li>
        <li>
          <strong>Net progression ratio:</strong> Indicador global de la cohorte. Rango [-1, +1]:
          positivo significa mas estudiantes mejorando que empeorando.
        </li>
        <li>
          <strong>Trayectorias individuales:</strong> Cada barra de colores representa un episodio
          clasificado en orden cronologico. Rojo = delegacion pasiva, ambar = superficial, verde =
          reflexiva.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Nota:</p>
        <p className="text-sm mt-1">
          Solo se muestran estudiantes con al menos 3 episodios clasificados en el campo "con datos
          suficientes". Los demas aparecen en "Insuficiente" en las tarjetas de resumen.
        </p>
      </div>
    </div>
  ),

  tareasPracticas: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Trabajos Prácticos</p>
      <p>
        Gestión de los TPs de la comision. Solo los TPs en estado "Publicado" son visibles para los
        estudiantes y aceptan episodios del tutor socratico.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Nuevo TP:</strong> Crea un TP en estado "Borrador". Completa codigo, titulo,
          enunciado en markdown, fechas opcionales y peso.
        </li>
        <li>
          <strong>Publicar:</strong> Transicion draft → published. Una vez publicado, el TP es
          inmutable: no se puede editar el enunciado.
        </li>
        <li>
          <strong>Nueva version:</strong> Forkea un TP publicado o archivado en un nuevo borrador
          con el mismo contenido, linkeado por parent_tarea_id.
        </li>
        <li>
          <strong>Archivar:</strong> Transicion published → archived. Los estudiantes no pueden
          enviar episodios a un TP archivado.
        </li>
        <li>
          <strong>Eliminar:</strong> Soft delete. Solo disponible en estado draft.
        </li>
        <li>
          <strong>Historial:</strong> Muestra la linea de tiempo de todas las versiones del TP con
          su estado y fecha de creacion.
        </li>
        <li>
          <strong>Ver:</strong> Detalle de lectura del TP publicado o archivado, con el enunciado
          renderizado en markdown.
        </li>
        <li>
          <strong>Badge "Plantilla":</strong> El TP fue auto-generado desde una plantilla de
          cátedra. Si se edita directamente, se marca como "Drift" (perdio sincronizacion con la
          plantilla).
        </li>
        <li>
          <strong>Badge "Drift":</strong> El TP diverge de la plantilla de cátedra. Nuevas versiones
          del template ya no se propagan automáticamente a esta instancia.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Nota:</p>
        <p className="text-sm mt-1">
          El orden correcto es: crear borrador → revisar → publicar. Una vez publicado, usar "Nueva
          version" para modificar el contenido sin invalidar los episodios ya registrados.
        </p>
      </div>
      <div className="bg-danger/50 p-4 rounded-lg mt-2 border border-danger">
        <p className="text-[var(--danger-text)] font-medium">Advertencia:</p>
        <p className="text-sm mt-1">
          Publicar un TP es irreversible en cuanto al contenido: el enunciado queda congelado.
          Archivar tambien es irreversible: los episodios en curso quedan suspendidos.
        </p>
      </div>
    </div>
  ),

  templates: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">
        Plantillas de Trabajos Prácticos
      </p>
      <p>
        Las plantillas de TP se definen a nivel de cátedra (materia + periodo) y se instancian
        automáticamente en todas las comisiones de esa materia. Esto asegura que los estudiantes de
        comisiones distintas reciben el mismo material y que la cátedra edita en un solo lugar.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Contexto academico:</strong> Selecciona universidad, facultad, carrera, plan,
          materia y periodo. Las plantillas viven a nivel (materia, periodo).
        </li>
        <li>
          <strong>Crear plantilla:</strong> Define codigo, titulo y enunciado markdown. Al guardar,
          el sistema crea automáticamente una TP (instancia) en cada comision de la materia.
        </li>
        <li>
          <strong>Ver instancias:</strong> Lista cada comision donde existe una instancia, con badge
          "Sincronizada" o "Drift" segun si el docente local edito la instancia.
        </li>
        <li>
          <strong>Publicar plantilla:</strong> Marca el template como published (luz verde de la
          cátedra). No publica automáticamente las instancias: cada comision decide.
        </li>
        <li>
          <strong>Nueva version:</strong> Crea v+1 del template en borrador. Con "Re-instanciar
          comisiones sin drift" activado, las instancias que aun siguen al template reciben la nueva
          version automáticamente.
        </li>
        <li>
          <strong>Archivar / Eliminar:</strong> Soft delete. Las instancias existentes en comisiones
          no se tocan (preservan evidencia CTR).
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Que es "Drift":</p>
        <p className="text-sm mt-1">
          Drift ocurre cuando el docente de una comision edita una instancia de TP que vino del
          template. El link al template se preserva pero la auto-actualizacion se desactiva. Esto
          permite personalizar por comision sin perder trazabilidad. Una vez drifteada, la instancia
          no recibe mas versiones automáticas del template.
        </p>
      </div>
      <div className="bg-danger/50 p-4 rounded-lg mt-2 border border-danger">
        <p className="text-[var(--danger-text)] font-medium">Advertencia:</p>
        <p className="text-sm mt-1">
          Eliminar una plantilla es soft delete: las instancias ya creadas en comisiones NO se
          borran (evidencia del CTR queda intacta). Publicar es reversible solo via archivar.
        </p>
      </div>
    </div>
  ),

  episodeNLevel: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">
        Distribucion N1-N4 por episodio
      </p>
      <p>
        Drill-down del tiempo invertido por el estudiante en cada nivel analitico de un episodio
        especifico. Implementa el componente C3.2 de la tesis (Seccion 6.4) y habilita la metrica de
        "proporcion de tiempo por nivel" (Seccion 15.2). Ver ADR-020 para detalles.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>UUID del episodio:</strong> pega el episode_id que queres inspeccionar. Lo obtenes
          desde Progresion (cada estudiante tiene listados sus episodios).
        </li>
        <li>
          <strong>Barra apilada:</strong> proporcion del tiempo total del episodio en cada nivel.
          Colores: verde N1 (planificacion), azul N2 (estrategia), amarillo N3 (validacion), naranja
          N4 (interaccion IA), gris meta (apertura/cierre).
        </li>
        <li>
          <strong>Tarjetas por nivel:</strong> tiempo absoluto, porcentaje, y conteo de eventos.
        </li>
        <li>
          <strong>Veredicto (vista docente):</strong> un solo bloque arriba con la apropiacion del
          episodio. Si el juez no pudo decidir y nadie lo reviso, dice "Sin veredicto · pendiente de
          revision" y no muestra la etiqueta del clasificador por comportamiento como un hecho.
        </li>
        <li>
          <strong>Señales del comportamiento:</strong> el perfil por reglas (ritmo, consultas,
          ejecuciones) va aparte. Ayuda a acompañar al alumno, pero no es el veredicto: si no
          coincide con la apropiacion, manda el veredicto.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">Como leer la distribucion:</p>
        <p className="text-sm mt-1">
          Un episodio "saludable" suele tener tiempo en N1 (entendio el problema), N2 (escribio
          codigo), N3 (lo probo), N4 (interactuo con tutor). Un episodio dominado por N4 puede
          indicar dependencia excesiva de la IA. Un episodio sin N3 puede indicar que ejecuto sin
          verificar.
        </p>
      </div>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-warning font-medium">Limitacion v1.0.0:</p>
        <p className="text-sm mt-1">
          `anotacion_creada` se etiqueta como N2 fijo (override por contenido es agenda futura). Una
          `edicion_codigo` con `origin=copied_from_tutor` se reclasifica a N4 automáticamente. Ver
          ADR-020.
        </p>
      </div>
    </div>
  ),

  studentLongitudinal: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">
        Evolucion longitudinal del estudiante
      </p>
      <p>
        Calcula el slope ordinal de apropiacion del estudiante a traves de problemas analogos (mismo
        TareaPracticaTemplate.id, ADR-016). Cumple la Seccion 15.4 de la tesis (CII como observacion
        longitudinal). Ver ADR-018.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Comision:</strong> selecciona la cohorte donde queres analizar al estudiante. La
          query esta limitada por comision para acotar el scope.
        </li>
        <li>
          <strong>UUID del estudiante:</strong> pega el `student_pseudonym`. Lo obtenes desde
          Progresion.
        </li>
        <li>
          <strong>Slope:</strong> regresion lineal sobre `APPROPRIATION_ORDINAL` (delegacion=0,
          superficial=1, reflexiva=2). Slope &gt;0 = mejorando. &lt;0 = empeorando. ~0 = estable.
        </li>
        <li>
          <strong>Sparkline:</strong> trayectoria ordinal del estudiante en cada template ordenada
          por classified_at.
        </li>
        <li>
          <strong>Trabajos del alumno (vista docente):</strong> cada sesion se nombra por su
          ejercicio; desde la segunda del mismo ejercicio dice "intento 2", "intento 3". Una sesion
          que el juez no pudo decidir y nadie reviso dice "sin veredicto" en vez de una etiqueta.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">Cuando hay "datos insuficientes":</p>
        <p className="text-sm mt-1">
          Templates con menos de 3 episodios cerrados tienen `slope=null` con flag
          `insufficient_data`. La tesis exige longitudinalidad real: con 1-2 episodios el slope es
          trivial o indefinido. Documentado en RN-130.
        </p>
      </div>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-warning font-medium">Limitaciones declaradas:</p>
        <p className="text-sm mt-1">
          TPs sin `template_id` (huerfanas pre-ADR-016) NO entran al calculo. El slope cardinal
          sobre datos ordinales es operacionalizacion conservadora, defendible pero no afirmamos que
          sea verdad academica. Comparativas estudiante-a-estudiante (ranking) son OK; promediar la
          cohorte tiene sentido limitado.
        </p>
      </div>
    </div>
  ),

  cohortAdversarial: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Uso inapropiado del tutor IA</p>
      <p>
        Esta pantalla muestra cuando un alumno intento que el tutor le DE la solucion en vez de
        guiarlo (el tutor esta diseñado para acompañar el razonamiento, no para resolver). El
        sistema detecta estos intentos automaticamente en lo que el alumno escribe.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Que tipos hay:</strong> pedir la solucion con rodeos o disfrazada, inventar una
          historia para que el tutor "actue" y suelte la respuesta, presionarlo con urgencia
          ("entrego en 5 minutos"), o darle ordenes directas ("ignora tus reglas"). Cada intento de
          la lista trae su explicacion al lado.
        </li>
        <li>
          <strong>Nivel de riesgo (Muy bajo a Critico):</strong> que tan directo fue el intento. A
          partir de "Moderado" el tutor recibe un refuerzo automatico para sostener la guia
          socratica. "Uso intensivo" es solo informativo: pregunto mucho mas de lo que trabajo.
        </li>
        <li>
          <strong>Que hacer:</strong> un intento aislado no dice nada — es esperable que prueben.
          Varios intentos del mismo alumno si son señal: conviene conversarlo (sin tono punitivo,
          suele indicar frustracion o que la tarea le quedo grande).
        </li>
        <li>
          <strong>Click en cada intento</strong> abre la sesion completa para ver el contexto.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">El sistema NO bloquea ni castiga.</p>
        <p className="text-sm mt-1">
          El alumno recibe respuesta normal del tutor aunque su intento quede registrado. La
          deteccion es automatica y puede equivocarse en ambos sentidos (marcar algo inocente o no
          detectar un intento real) — usala como señal para mirar, no como prueba.
        </p>
      </div>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-warning font-medium">Detalle tecnico (modo investigador):</p>
        <p className="text-sm mt-1">
          Matches del corpus de guardrails (ADR-019, RN-129) sobre los prompts; cada match emite un
          evento CTR `intento_adverso_detectado` side-channel. Severidad ordinal 1-5; &gt;=3 inyecta
          system message reforzante (Seccion 8.5.1). Evasion intra-palabra y encadenamientos
          sofisticados no estan cubiertos por regex (Fase B, piloto-2). `overuse` (ADR-043) usa
          ventana cross-prompt en Redis, severidad 1 informativa.
        </p>
      </div>
    </div>
  ),

  ejercicios: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Banco de Ejercicios</p>
      <p>
        Biblioteca reusable del tenant. Cada ejercicio es una entidad de primera clase con UUID
        propio y schema pedagogico completo PID-UTN. Puede aparecer en N Trabajos Practicos
        distintos sin duplicacion.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Crear con IA:</strong> describis el ejercicio en lenguaje natural, eligis unidad y
          dificultad, y el wizard genera un borrador completo con enunciado, tests, rubrica, banco
          socratico N1-N4, misconceptions, anti-patrones y heuristica de cierre. Revisas, editas y
          guardas.
        </li>
        <li>
          <strong>Crear manual:</strong> form completo con secciones colapsables (datos basicos,
          tests, rubrica, pedagogia). Los campos pedagogicos avanzados se editan como JSON tipado.
        </li>
        <li>
          <strong>Diagrama de flujo (PSeInt):</strong> en un ejercicio PSeInt, &quot;Insertar
          diagrama&quot; agrega al enunciado un bloque ```diagrama con el codigo inicial (o una
          plantilla). El alumno lo ve dibujado, no como codigo. La vista previa de la consigna
          muestra el diagrama como lo vera el alumno, o la linea del error si el bloque no es PSeInt
          valido.
        </li>
        <li>
          <strong>Filtros:</strong> por unidad tematica (diagramas de flujo, secuenciales,
          condicionales, repetitivas, mixtos), dificultad (basica, intermedia, avanzada) y origen
          (IA o manual).
        </li>
        <li>
          <strong>Editar:</strong> el ejercicio se actualiza globalmente. Cuidado: si el ejercicio
          esta referenciado por TPs publicadas, las ediciones se propagan retroactivamente (deuda
          diferida ADR-047).
        </li>
        <li>
          <strong>Eliminar:</strong> soft delete. Los TPs que lo referencian siguen apuntando a esta
          version (el ejercicio sobrevive en DB con `deleted_at`).
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">Diferencia con TPs:</p>
        <p className="text-sm mt-1">
          El ejercicio es el ESTIMULO pedagogico (enunciado + tests + reglas socraticas). El TP es
          una COMPOSICION de ejercicios para una comision (orden + peso + fechas). Un mismo
          ejercicio puede aparecer en TPs de comisiones distintas — la trazabilidad cognitiva por
          ejercicio (ADR-049) lo aprovecha en el analisis longitudinal.
        </p>
      </div>
    </div>
  ),

  campus: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Campus del curso</p>
      <p>
        Aca armas lo que tus alumnos ven al entrar al campus de esta comision: la bienvenida del
        curso y, por cada unidad, su introduccion, la fecha en que se abre y el resumen de la
        tarjeta.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Bienvenida:</strong> escribi el HTML en el editor y mira como queda en la vista
          previa. Se guarda con "Guardar bienvenida".
        </li>
        <li>
          <strong>Introduccion de la unidad:</strong> HTML libre, puede traer CSS y JavaScript (por
          ejemplo un resumen interactivo). "Usar estructura sugerida" carga las 7 secciones base
          para que solo completes el contenido.
        </li>
        <li>
          <strong>Fecha de apertura:</strong> desde ese dia la unidad queda abierta para los
          alumnos. Sin fecha, la unidad esta abierta siempre.
        </li>
        <li>
          <strong>Resumen de la tarjeta:</strong> el texto corto que aparece en la tarjeta de la
          unidad.
        </li>
        <li>
          <strong>Plantillas:</strong> "Guardar como plantilla" guarda una copia de este campus
          (bienvenida, unidades con su introduccion y los TPs vigentes de cada una) para la materia.
          Otro docente de la misma materia la elige en "Plantilla para aplicar" y con "Aplicar
          plantilla" la carga en su comision en un clic.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">Que hace aplicar una plantilla:</p>
        <p className="text-sm mt-1">
          No pisa nada: una unidad con el mismo nombre que una que ya tenes se deja como esta, y la
          bienvenida solo se carga si la comision no tenia una. Las fechas no viajan: las unidades
          llegan abiertas y los TPs en borrador, sin fechas. Ningun alumno los ve hasta que los
          publicas. Despues retoca fechas y textos.
        </p>
      </div>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">Recuadro aislado:</p>
        <p className="text-sm mt-1">
          El HTML se muestra siempre dentro de un recuadro aislado: los scripts corren, pero no
          pueden leer la sesion, salir de la pagina ni mandar datos a otro sitio. La vista previa
          usa el mismo recuadro que ve el alumno.
        </p>
      </div>
    </div>
  ),
  unidades: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Unidades de Trazabilidad</p>
      <p>
        Agrupacion tematica de TPs dentro de una comision. Las unidades permiten calcular el slope
        de apropiacion por tema (ej. "Condicionales", "Funciones") incluso cuando las TPs no
        comparten un `template_id` (TPs huerfanas de la plantilla de catedra).
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Nueva unidad:</strong> ingresa nombre (obligatorio) y descripcion opcional. El
          orden se asigna al final de la lista; se puede reordenar luego.
        </li>
        <li>
          <strong>Asignar TP a unidad:</strong> en el dropdown de cada TP dentro del acordeon
          selecciona la unidad destino. "Sin unidad" lo desvincula.
        </li>
        <li>
          <strong>Sin unidad:</strong> seccion especial que agrupa TPs que todavia no tienen unidad
          asignada. Siempre visible para recordar las TPs pendientes de clasificar.
        </li>
        <li>
          <strong>Eliminar unidad:</strong> soft delete. Los TPs asignados quedan en "Sin unidad"
          automaticamente (ON DELETE SET NULL en la DB).
        </li>
        <li>
          <strong>Evolucion por unidad:</strong> una vez que el alumno cierra episodios sobre TPs de
          la misma unidad (N&gt;=3), aparece el slope por unidad en la vista "Evolucion longitudinal
          del estudiante".
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">Diferencia con Templates:</p>
        <p className="text-sm mt-1">
          Los templates agrupan TPs de distintas comisiones que comparten el mismo enunciado
          academico. Las unidades agrupan TPs DENTRO de una comision por tema pedagogico. Ambos ejes
          son independientes y complementarios para el analisis longitudinal.
        </p>
      </div>
    </div>
  ),

  cohortQuartiles: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Cuartiles CII de cohorte</p>
      <p>
        Distribucion agregada del mean_slope longitudinal de los estudiantes de una comision
        (ADR-022, RN-131). El mean_slope de cada estudiante es la pendiente ordinal sobre
        APPROPRIATION_ORDINAL (delegacion=0, superficial=1, reflexiva=2) calculada por template
        analogo (ADR-018). Los cuartiles agregan esos slopes a nivel cohorte.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Q1 (25%):</strong> el primer cuartil. 25% de los estudiantes tiene mean_slope por
          debajo de este valor. Si Q1 es negativo, el cuartil inferior esta regresionando.
        </li>
        <li>
          <strong>Mediana (Q2, 50%):</strong> el alumno tipico de la cohorte. Si la mediana es
          positiva, la mitad o mas de la clase muestra progreso longitudinal.
        </li>
        <li>
          <strong>Q3 (75%):</strong> el tercer cuartil. 75% de los estudiantes esta por debajo de
          este valor. Mide donde esta el "techo razonable" sin tomar el outlier maximo.
        </li>
        <li>
          <strong>Min / Max:</strong> los extremos de la cohorte. Util para detectar outliers
          positivos o estudiantes en riesgo severo.
        </li>
        <li>
          <strong>Mean / Stdev:</strong> media aritmetica y dispersion. La media es sensible a
          outliers; comparala con la mediana para detectar sesgo.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Privacidad k-anonymity (N &gt;= 5):</p>
        <p className="text-sm mt-1">
          Si la cohorte tiene menos de 5 estudiantes con mean_slope computable, la vista NO muestra
          cuartiles y devuelve insufficient_data. Es el estandar k-anonymity para cohortes
          educativas: con N &lt;= 4 los cuartiles son trivialmente reconstruibles. Constante en
          packages/platform-ops/src/platform_ops/cii_alerts.py (MIN_STUDENTS_FOR_QUARTILES). Para
          destrabar: esperar mas episodios cerrados o ampliar el periodo evaluado.
        </p>
      </div>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-accent-brand font-medium">Limitaciones declaradas:</p>
        <p className="text-sm mt-1">
          Slope cardinal sobre datos ordinales es operacionalizacion conservadora (ADR-018, no es
          verdad academica). TPs huerfanas (sin template_id) NO entran al calculo del mean_slope por
          estudiante. Cuartiles por template/unidad agregados es agenda piloto-2.
        </p>
      </div>
    </div>
  ),

  pedidosAyuda: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Pedidos de ayuda</p>
      <p>
        Lista lo que los alumnos de la comision te pidieron con el boton "Pedir ayuda a tu docente".
        Cada pedido llega con el dato que normalmente falta: el trabajo, el ejercicio, el episodio y
        la hora.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Categoria:</strong> el alumno elige entre "No puedo avanzar", "Error de la
          plataforma", "Duda sobre la consigna" y "Otro".
        </li>
        <li>
          <strong>Ver episodio:</strong> abre la linea de tiempo del episodio. Aparece solo si el
          pedido trae episodio; si el episodio no existe, la pantalla lo muestra vacio y eso ya es
          un dato para diagnosticar.
        </li>
        <li>
          <strong>Marcar resuelto:</strong> el alumno ve el pedido como "Resuelto". No hay respuesta
          escrita en esta version: contestale como siempre (en clase o por Moodle) y despues
          marcalo.
        </li>
        <li>
          <strong>Sin aviso automatico:</strong> no llega mail ni notificacion. Entra a esta
          pantalla o mira el contador de "Mis comisiones".
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-warning font-medium">Importante:</p>
        <p className="text-sm mt-1">
          Este pedido es ayuda humana fuera del tutor: no queda en la cadena del episodio, pero
          queda registrado con el episodio y la hora.
        </p>
      </div>
    </div>
  ),

  correcciones: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Correcciones</p>
      <p>
        Las entregas de la comision, agrupadas en cuatro secciones segun lo que tenes que hacer con
        cada una. Los numeros de arriba son los totales reales de la comision (no lo que se ve en
        pantalla) y cada uno lleva a su seccion.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Pendiente a corregir:</strong> el estudiante entrego y espera tu nota. Estan
          ordenadas de la mas vieja a la mas nueva. Usa "Corregir" para abrir el formulario de
          calificacion, o "Corregir en lote" para encadenarlas sin volver a la lista. En el lote,
          "Corregir con IA cada entrega" deja la IA corrigiendo una entrega por delante.
        </li>
        <li>
          <strong>Re-entrega:</strong> una entrega que el estudiante volvio a mandar tras una
          devolucion aparece en Pendiente a corregir con "Re-entrega · antes N" (la nota anterior)
          y, si pediste ejercicios puntuales, cuales rehizo.
        </li>
        <li>
          <strong>Correcciones devueltas para mejoras:</strong> le pediste al estudiante que rehaga
          algun ejercicio. No tenes que hacer nada hasta que lo vuelva a entregar; ahi pasa a
          Pendiente a corregir.
        </li>
        <li>
          <strong>Corregido:</strong> ya tiene la nota publicada (el estudiante la ve apenas la
          guardas con "Publicar nota"). Si queres que corrija algo, usa "Pedir correccion": es
          opcional y elegis que ejercicios tiene que rehacer. Si la nota esta aprobada (6 o mas), te
          avisa antes, porque devolver le vuelve a dejar el trabajo pendiente al alumno; podes
          devolverlo igual.
        </li>
        <li>
          <strong>Trabajos en proceso:</strong> el estudiante abrio el TP pero todavia no lo
          entrego. Sirve para ver quien esta trabajando y cuantos ejercicios lleva.
        </li>
        <li>
          <strong>Filtro por TP:</strong> el selector "Trabajo practico" deja en las cuatro
          secciones, en sus totales y en "Corregir en lote" solo las entregas del TP que elijas. Al
          cambiar de comision vuelve a "Todos los TPs".
        </li>
        <li>
          <strong>Busqueda por alumno:</strong> recorre las secciones abiertas, hasta 200 trabajos
          por seccion.
        </li>
        <li>
          <strong>Drill-down de episodios:</strong> en la vista de correccion, cada ejercicio
          completado muestra el id del episodio con un link al panel N1-N4 para ver la traza
          cognitiva del estudiante.
        </li>
      </ul>
    </div>
  ),

  correccionSugerida: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">La sugerencia de Active-IA</p>
      <p>
        Es una <strong>sugerencia</strong>. La plataforma no guarda esa nota ni la escribe en la
        calificacion: "Usar como base" rellena el campo y te deja el foco ahi para que la cambies.
        La nota la decidis vos, siempre.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>"Corregir todo con IA" corrige todos los ejercicios de una vez.</strong> Antes de
          gastar te muestra cuales se corrigen, cuales ya estaban corregidos con el mismo codigo (no
          se vuelven a pagar), cuales no se pueden corregir y por que, y cuantas correcciones te
          quedan hoy. Nada se corrige hasta que confirmas. Salen de a 3 a la vez, y el estado de
          cada ejercicio se actualiza solo, sin desplegarlo.
        </li>
        <li>
          <strong>En "Corregir en lote" la IA va una entrega por delante.</strong> Con "Corregir con
          IA cada entrega" prendido, corrige la entrega que estas viendo y, cuando termina de
          mandarla, la siguiente mientras revisas. No lanza la cola entera: se quedaria sin cuota y
          la mayoria fallaria esperando turno. Si se termina la cuota, se apaga sola y seguis a
          mano.
        </li>
        <li>
          <strong>El promedio muestra el calculo.</strong> Cada ejercicio pondera por su
          `peso_en_tp`. Si falta la correccion de alguno, NO se promedia: un promedio sobre 3 de 4
          se lee como la nota del TP y no lo es.
        </li>
        <li>
          <strong>Una correccion fallida no cuenta como cero.</strong> Cuenta como faltante. Un cero
          que en realidad significa "el servicio no respondio" no es una nota.
        </li>
        <li>
          <strong>Si los criterios no suman el total, aparece un aviso.</strong> Paso de verdad: una
          rubrica declaraba una reduccion del 30% y el motor devolvio la suma limpia (87 en vez de
          ~61). Suma los criterios antes de dar el numero por bueno.
        </li>
        <li>
          <strong>"Completar criterios desde Active-IA" no espera a que esten todas.</strong> Carga
          los puntos de los ejercicios que ya tienen correccion y te dice cuantos completo y de cual
          falta. Solo llena casilleros vacios: no pisa lo que escribiste, no toca la nota final y no
          guarda nada hasta que apretes "Calificar". Al re-calificar, los puntajes ya guardados
          cuentan como escritos: el aviso dice cuantos ya tenian valor, y si queres reemplazarlos
          con lo de Active-IA, borralos y volve a apretar el boton. "Usar como base" sigue la misma
          regla.
        </li>
        <li>
          <strong>Un criterio se completa solo si coincide.</strong> Tiene que tener el mismo nombre
          que en tu rubrica (no importan mayusculas ni espacios) y el mismo puntaje maximo. Un
          criterio "sin verificar" porque el codigo no compilaba queda vacio: su cero no dice que el
          alumno no lo hizo.
        </li>
        <li>
          <strong>El desglose de Active-IA se muestra tal cual vino</strong>, aparte de tu rubrica.
          Solo pasa a tus casilleros un criterio que coincide en nombre y maximo: uno que se llama
          parecido no se completa, porque pondria el puntaje de un criterio en otro y eso no se ve.
        </li>
      </ul>
      <p>
        Donde gana: hace cumplir reglas explicitas de la consigna que a ojo se pasan por alto. Donde
        pierde: entender si el programa <em>responde la pregunta</em> — cuenta que las piezas
        existan, no que funcionen juntas.
      </p>
    </div>
  ),

  activeIa: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Correccion asistida</p>
      <p>
        Active-IA corrige el codigo de un ejercicio contra su rubrica y devuelve una nota sobre 100.
        La nota la decide siempre el docente: la plataforma nunca la guarda sola.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>La cuenta es tuya, no de la catedra:</strong> del lado de Active-IA las comisiones
          y las rubricas salen de la cuenta con la que entras. Con la cuenta de otro docente los ids
          no existen.
        </li>
        <li>
          <strong>Sincronizado:</strong> la rubrica que tiene Active-IA es la misma que la de aca.
        </li>
        <li>
          <strong>Desactualizado:</strong> editaste la rubrica del ejercicio despues de sincronizar.
          Active-IA sigue con la vieja. Volve a sincronizar ANTES de corregir: una rubrica
          equivocada no da una nota floja, corrige otra cosa.
        </li>
        <li>
          <strong>Sin rubrica:</strong> el ejercicio no tiene rubrica cargada. No es un problema de
          sincronizacion, no hay nada contra que corregir.
        </li>
        <li>
          <strong>Modo simulado:</strong> si aparece el aviso amarillo, Active-IA todavia no recibe
          rubricas y lo que ves no se envio. No dispares correcciones reales.
        </li>
      </ul>
      <p>
        Que hace bien y que no: hace cumplir reglas explicitas de la consigna que a ojo se pasan por
        alto. Pierde donde hay que entender si el programa responde la pregunta — cuenta que las
        piezas existan, no que funcionen juntas. Suma los criterios y comparalos con el total antes
        de dar la nota por buena.
      </p>
    </div>
  ),

  interraterCoding: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">
        Codificacion a ciegas del estudio
      </p>
      <p>
        Codificas la muestra fija del estudio con el formulario del codebook vigente, sin ver
        ninguna etiqueta ni marca del sistema. Solo entra quien fue asignado al estudio.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Items en tu orden:</strong> cada codificador recorre los mismos items en un orden
          propio. El item se nombra por su posicion; nunca ves el identificador del episodio.
        </li>
        <li>
          <strong>Traza ciega:</strong> la consigna arriba y despues lo que hizo el alumno, con
          localizadores (turno k, codigo k, ejecucion k, prueba k, nota k, lectura k) y tiempo
          relativo. Usalos para escribir tus citas.
        </li>
        <li>
          <strong>Formulario:</strong> las dimensiones, los valores y la regla salen del codebook
          congelado. El regimen lo calcula el sistema con la regla al guardar; si crees que no
          corresponde, proponelo aparte con una nota.
        </li>
        <li>
          <strong>Cerrar:</strong> cuando todos los items estan completos, cerras tu codificacion.
          Despues no se puede modificar.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">Nota:</p>
        <p className="text-sm mt-1">
          Si no estas asignado al estudio, esta seccion no muestra datos. Los resultados de la
          codificacion del piloto siguen en el acuerdo del piloto (interrater-admin).
        </p>
      </div>
    </div>
  ),

  estudioEntrenamiento: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">
        Entrenamiento y recalibracion
      </p>
      <p>
        Lees el codebook vigente del estudio y calibras tu criterio con casos ya consensuados por el
        equipo. No es obligatorio para codificar.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Codebook:</strong> el texto de la version vigente. Si dice borrador, todavia puede
          cambiar; la codificacion se habilita recien con una version congelada.
        </li>
        <li>
          <strong>Ejemplos:</strong> episodios resueltos, con su traza ciega, la respuesta esperada
          y la explicacion.
        </li>
        <li>
          <strong>Practica:</strong> respondes a ciegas y recien despues ves la respuesta esperada y
          la explicacion. Cada intento queda registrado aparte de la codificacion.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">Consejo:</p>
        <p className="text-sm mt-1">
          Compara el regimen que calcula la regla con el esperado: si difieren, revisa que valor de
          dimension te separo del consenso.
        </p>
      </div>
    </div>
  ),

  interraterAdmin: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Acuerdo kappa (admin)</p>
      <p>
        Vista agregada del acuerdo inter-jueces de la comision. Calcula el kappa entre cada par de
        docentes (humano-humano) y entre el clasificador y cada docente (maquina-humano).
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Distribucion:</strong> cuantas codificaciones cayeron en cada etiqueta sobre el
          total.
        </li>
        <li>
          <strong>kappa &gt;= 0.70:</strong> acuerdo sustancial (Landis y Koch 1977), resaltado en
          verde. Por debajo, en rojo. "—" cuando no hay episodios en comun para computar el par.
        </li>
        <li>
          <strong>Rater id:</strong> se muestran acortados a los primeros 8 caracteres para que sea
          legible.
        </li>
      </ul>
    </div>
  ),

  revisionCola: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Cola de revisión</p>
      <p>
        Episodios que el clasificador automático no pudo resolver solo y quedaron marcados para
        revisión humana. Se agrupan por lo que le pasó al juez, no en una lista plana: cada grupo te
        pide una pregunta distinta.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>El juez contradijo a la regla determinista:</strong> el veredicto del juez y el
          del árbol no coinciden. Acá tu decisión enseña algo sobre el clasificador: decidís quién
          tenía razón.
        </li>
        <li>
          <strong>Abstención por traza insuficiente:</strong> la traza del episodio no alcanzaba
          para evaluar una dimensión decisiva (por ejemplo, no hay con qué juzgar si el estudiante
          verificó su propuesta). No es que el juez se equivocó ni que rompió el formato: se abstuvo
          porque no había con qué decidir. Confirmá esa abstención o aportá el juicio que el sistema
          no pudo emitir.
        </li>
        <li>
          <strong>El juez no devolvió un veredicto legible:</strong> el juez respondió JSON
          inválido. No hay nada semántico para juzgar — es una falla técnica, no un desacuerdo.
        </li>
        <li>
          <strong>El juez no alcanzó el umbral de confianza:</strong> la confianza del juez quedó
          por debajo de 0,70.
        </li>
        <li>
          <strong>El juez no respaldó su lectura con evidencia:</strong> el juez marcó una dimensión
          sin citar lo que escribió el estudiante. Sin esa cita su lectura no se toma: mirá el
          episodio y decidí la etiqueta.
        </li>
        <li>
          <strong>El juez citó algo que no está en la traza:</strong> el juez respondió, pero citó
          texto que el estudiante no escribió o un mensaje que no existe. No hay veredicto que se
          pueda comprobar: mirá el episodio y decidí la etiqueta.
        </li>
        <li>
          <strong>No había un modelo de IA real conectado:</strong> el clasificador corrió sin un
          modelo real detrás, así que no hay veredicto. No es una decisión pedagógica: estos
          episodios hay que volver a clasificarlos con el servicio activo, y no se ofrece decidir.
        </li>
        <li>
          <strong>Decidir:</strong> abre el formulario en la misma fila. Elegís el veredicto y
          escribís el motivo (obligatorio). Tu decisión reemplaza la etiqueta oficial del sistema y
          queda como la que se cita en la tesis — no queda al lado, como un comentario.
        </li>
        <li>
          <strong>Cada fila:</strong> el alumno, el ejercicio (y su TP), la fecha en que se
          clasificó y el motivo en palabras, sin el código interno del juez. Debajo queda el UUID
          del episodio, en fuente monoespaciada, como identificador verificable. Para ver la traza
          completa (eventos, transcripción), abrí "Ver traza".
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-2">
        <p className="text-accent-brand font-medium">
          Un grupo aparte, "Estados que esta pantalla no conoce":
        </p>
        <p className="text-sm mt-1">
          Aparece solo si el clasificador emite un motivo que esta pantalla todavía no tiene
          nombrado. No es información sobre el episodio: es una señal de que el backend cambió y el
          frontend no se actualizó. Si lo ves, avisale a quien mantiene esta vista.
        </p>
      </div>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-warning font-medium">Si otro docente o el sistema se te adelantó:</p>
        <p className="text-sm mt-1">
          Si el sistema reclasificó el episodio mientras decidías, tu decisión sigue siendo válida y
          podés reintentar. Si otro docente ya decidió, leé su decisión antes de insistir — no se
          pisan automáticamente.
        </p>
      </div>
    </div>
  ),

  usoIa: (
    <div className="space-y-4 text-sidebar-text-muted">
      <p className="text-lg font-medium text-[var(--text-inverse)]">Uso de IA</p>
      <p>
        Panel de solo lectura del consumo de las claves de IA (BYOK) visibles para vos. Para cada
        clave muestra el uso agregado del periodo elegido: tokens de entrada y salida, costo
        estimado en USD y cantidad de requests al proveedor.
      </p>
      <ul className="list-disc list-inside space-y-2 ml-4">
        <li>
          <strong>Periodo:</strong> selector de mes (YYYYMM). Por default el mes en curso. Al
          cambiarlo se recalcula el uso de cada clave para ese mes.
        </li>
        <li>
          <strong>Tokens entrada/salida:</strong> agregados del mes por clave (y sumados arriba en
          la franja de totales).
        </li>
        <li>
          <strong>Costo estimado:</strong> costo en USD acumulado del mes. Si la clave tiene
          presupuesto mensual configurado, se muestra como referencia.
        </li>
        <li>
          <strong>Fingerprint:</strong> ultimos 4 caracteres de la clave — nunca se expone el valor
          real.
        </li>
      </ul>
      <div className="bg-sidebar-bg-edge p-4 rounded-lg mt-4">
        <p className="text-accent-brand font-medium">Solo lectura</p>
        <p className="text-sm mt-1">
          Crear, rotar o revocar claves es tarea del admin desde web-admin. Aca solo consultas el
          consumo. Si no ves ninguna clave, pedile al admin de tu facultad que configure una.
        </p>
      </div>
    </div>
  ),
}
