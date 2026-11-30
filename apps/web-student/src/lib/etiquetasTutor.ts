/**
 * Filtro de PRESENTACION de las etiquetas internas del metodo que a veces
 * escribe el modelo del tutor (HU-053, hallazgo M1 del testing con alumnos
 * simulados): el nivel «(N1)»…«(N4)» al principio de la respuesta y los
 * segmentos entre corchetes con nombres de fases o movimientos del metodo
 * socratico («[Inicia el movimiento de Aporia]», «[Cierra el lazo (completo)]»).
 *
 * Solo cambia lo que ve el alumno en el chat. Lo que guarda la traza (CTR)
 * sigue siendo la respuesta tal cual la dio el modelo.
 *
 * No toca codigo: los bloques ``` y los `inline` quedan intactos, y un
 * corchete pegado a un nombre (`v[i]`, `historial[movimiento]`) es una
 * indexacion, no una etiqueta. Un «(N3)» que no esta al principio tampoco se
 * toca: puede ser parte de lo que el tutor esta explicando.
 */

const NIVEL_AL_PRINCIPIO = /^\s*\(N[1-4]\)\s*/

// Palabras del metodo que delatan una etiqueta interna. Con limites de letra
// Unicode: `\b` de JS no entiende la «í» de «Aporía».
const PALABRA_DEL_METODO =
  /(?<![\p{L}\p{N}_])(aporia|aporía|elenchos|mayeutica|mayéutica|lazo|movimiento|fase)(?![\p{L}\p{N}_])/iu

// Un segmento entre corchetes de una sola linea, que no esta pegado a un
// nombre ni a otro cierre (eso seria indexar), con el espacio que lo sigue.
const SEGMENTO_ENTRE_CORCHETES = /(?<![\p{L}\p{N}_\])])\[([^[\]\n]*)\][ \t]*/gu

// Partes de codigo que nunca se tocan: bloques ``` y codigo inline.
const CODIGO = /(```[\s\S]*?(?:```|$)|`[^`\n]*`)/

function limpiarProsa(prosa: string): string {
  return prosa.replace(SEGMENTO_ENTRE_CORCHETES, (segmento, interior: string) =>
    PALABRA_DEL_METODO.test(interior) ? "" : segmento,
  )
}

export function limpiarEtiquetasTutor(texto: string): string {
  // Con el grupo de captura, `split` deja el codigo en las posiciones impares.
  const partes = texto.split(CODIGO)
  let cambio = false
  const limpias = partes.map((parte, i) => {
    if (i % 2 === 1) return parte
    const limpia = limpiarProsa(parte)
    if (limpia !== parte) cambio = true
    return limpia
  })
  let resultado = limpias.join("")
  if (cambio) resultado = resultado.replace(/[ \t]+$/gm, "")
  if (NIVEL_AL_PRINCIPIO.test(resultado)) {
    resultado = resultado.replace(NIVEL_AL_PRINCIPIO, "")
    cambio = true
  }
  return cambio ? resultado : texto
}

/**
 * Variante para la respuesta que todavia se esta escribiendo por streaming:
 * ademas de lo de arriba, esconde una etiqueta que llego a medias (el chunk
 * corto en «(N» o en «[Inicia el movimiento»), para que no parpadee antes de
 * que llegue el resto. Cuando el stream termina se usa la funcion normal.
 */
export function limpiarEtiquetasTutorParcial(texto: string): string {
  let limpio = limpiarEtiquetasTutor(texto)
  // Un nivel sin cerrar al principio: «(», «(N», «(N3».
  if (/^\s*\((N[1-4]?)?$/.test(limpio)) return ""
  // Un corchete abierto al final, en prosa y no pegado a un nombre.
  const abierto = /(?<![\p{L}\p{N}_\])])\[[^[\]\n`]*$/u.exec(limpio)
  if (abierto && (limpio.match(/```/g)?.length ?? 0) % 2 === 0) {
    limpio = limpio.slice(0, abierto.index).replace(/[ \t]+$/, "")
  }
  return limpio
}
