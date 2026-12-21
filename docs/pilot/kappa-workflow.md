# Procedimiento intercoder para el κ de Cohen

Cómo dos docentes etiquetan por separado un conjunto de episodios y cómo se
calcula el acuerdo entre ellos y con el clasificador. Es la evidencia de
confiabilidad intercoder del piloto.

Referencias: RN-095 (interpretación y objetivo κ ≥ 0,70, ADR-046), RN-096
(etiquetas) y RN-111 (gold standard humano para el A/B) en
[`../specs/reglas.md`](../specs/reglas.md). Endpoint:
`POST /api/v1/analytics/kappa`
(`apps/analytics-service/src/analytics_service/routes/analytics.py`).
Cálculo: `packages/platform-ops/src/platform_ops/kappa_analysis.py`.

Este procedimiento es el del piloto. El estudio de codificación ciega
(ADR-063) tiene su propio circuito en el panel docente («Codificación» y
«Entrenamiento», menú Investigación) y sus propias tablas; no se mezclan.

## 1. Cuándo

Antes de abrir el piloto a los alumnos, y otra vez cada vez que cambia el
perfil de referencia del clasificador. Si κ cae **durante** el piloto, ver el
incidente I04 del [`runbook.md`](runbook.md).

## 2. Requisitos

- Al menos 50 episodios cerrados y clasificados en el tenant del piloto.
- Dos docentes designados por el equipo de investigación: uno responsable
  pedagógico de la cátedra y otro externo a la implementación. La designación
  queda registrada en el acta del piloto.
- Los dos con acceso al panel docente y asignados a la comisión
  (`usuarios_comision`). El endpoint de κ exige identidad (`X-Tenant-Id` y
  `X-User-Id`, que pone el api-gateway); la muestra exige además membresía en
  la comisión.

## 3. Muestra

- **Tamaño**: 50 episodios (60 a 80 si hay mucho desbalance entre clases).
- **Estrategia**: aleatoria y estratificada por la clasificación automática,
  para que estén las tres categorías. Excluir episodios con
  `integrity_compromised = true` (RN-039/RN-040).
- **Reproducibilidad**: el criterio, el script y la semilla se guardan en
  `docs/pilot/kappa-tuning/sample-AAAA-MM-DD.md`.

`GET /api/v1/analytics/kappa/sample?comision_id=<uuid>&limit=<n>` devuelve
episodios de la comisión con su clasificación vigente (`clasificacion_ia`),
pero **no es aleatorio ni estratificado**: toma los primeros `n` que devuelve
la base. Sirve para la vista rápida del panel; para la muestra del estudio,
armarla aparte con el criterio de arriba.

## 4. Etiquetado

1. El investigador copia
   [`kappa-tuning/gold-standard-template.json`](kappa-tuning/gold-standard-template.json),
   completa `cohort_id`, `sample_date`, `sample_strategy`, `sample_seed` y los
   `episode_id`, y le da una copia a cada docente. Hay un ejemplo completo en
   [`kappa-tuning/gold-standard-example.json`](kappa-tuning/gold-standard-example.json).
2. Cada docente revisa cada episodio en el panel docente (línea de tiempo del
   episodio: enunciado, eventos del CTR, código) y completa `human_label` con
   `delegacion_pasiva`, `apropiacion_superficial` o `apropiacion_reflexiva`.
3. **Sin colusión**: ni notas compartidas ni mirar la etiqueta del clasificador
   antes de etiquetar.
4. Tiempo estimado: 5 a 10 minutos por episodio; partir en dos sesiones.
5. El investigador arma el cuerpo del pedido con `rater_a` = docente 1 y
   `rater_b` = docente 2, siempre en el mismo orden.

## 5. Cálculo

Por el gateway, con el token de una cuenta del piloto:

```bash
curl -X POST https://<dominio-frontend>/api/v1/analytics/kappa \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d @- <<'JSON' | jq .
{
  "ratings": [
    {"episode_id": "<uuid-1>", "rater_a": "apropiacion_reflexiva",   "rater_b": "apropiacion_reflexiva"},
    {"episode_id": "<uuid-2>", "rater_a": "apropiacion_superficial", "rater_b": "apropiacion_reflexiva"},
    {"episode_id": "<uuid-3>", "rater_a": "delegacion_pasiva",       "rater_b": "delegacion_pasiva"}
  ],
  "cohort_id": null
}
JSON
```

Opcional: `?language=<lenguaje>` filtra los pares por lenguaje del
episodio.

Etiquetas aceptadas: además de las tres categorías, el endpoint acepta los
subgrupos del árbol (`autonomo_competente`, `autonomo_trabado`,
`escribe_sin_validar`, `desenganchado`, `colaborador_reflexivo`,
`colaborador_funcional`, `dependiente`, `indeterminado`) y `N1` a `N4`. Para
este procedimiento se usan solo las tres categorías. Una etiqueta desconocida
rechaza el pedido entero con 422.

La respuesta trae:

| Campo | Qué es |
|---|---|
| `kappa`, `interpretation` | κ de Cohen y su lectura (§6). |
| `observed_agreement`, `expected_agreement` | Acuerdo observado y esperado por azar. |
| `per_class_agreement`, `confusion_matrix` | Para ver qué clase falla. |
| `ac1`, `ac1_interpretation` | AC1 de Gwet, para defender el resultado ante la paradoja de prevalencia. |
| `kappa_se`, `kappa_ci_95` | Error estándar e intervalo de confianza del 95 %. |
| `languages_present` | Lenguajes de los episodios incluidos. |
| `insufficient_data` | Verdadero si no hay datos suficientes para calcular. |

Para comparar al clasificador con un docente, se manda la etiqueta automática
en un lado y la humana en el otro. La vista `/teacher/kappa?comisionId=<uuid>`
del panel hace eso (IA = `rater_a`, docente = `rater_b`); la ruta existe pero
no figura en el menú.

## 6. Interpretación

Escala de Landis y Koch, tal como la devuelve `interpretation`:

| κ | Interpretación |
|---|---|
| < 0,20 | pobre |
| 0,20 a 0,40 | justo |
| 0,41 a 0,60 | moderado |
| 0,61 a 0,80 | sustancial |
| 0,81 o más | casi perfecto |

Objetivo de la tesis: **κ ≥ 0,70** (ADR-046). Mirar también
`per_class_agreement`: una clase por debajo de 0,5 con κ global aceptable es un
problema localizado.

## 7. Qué hacer según el resultado

| Resultado | Acción |
|---|---|
| κ ≥ 0,70 | Documentar en `docs/pilot/kappa-tuning/kappa-baseline-AAAA-MM-DD.md` κ, n, matriz de confusión, fecha y la respuesta completa. Habilita el piloto. |
| 0,40 ≤ κ < 0,70 | Reunión de calibración: revisar los desacuerdos, refinar los criterios escritos y etiquetar **otra** muestra de 50. No reusar la anterior. |
| κ < 0,40 | Revisar el perfil del clasificador, no solo los criterios docentes (runbook, I04). |

## 8. Errores comunes

- Compartir notas o mirar la etiqueta automática: invalida la independencia.
- Reusar la muestra después de un κ insuficiente: mide ajuste, no acuerdo.
- Intercambiar `rater_a` y `rater_b` entre episodios del mismo lote.
- Dejar un `human_label` en `null` o con un error de tipeo: 422 del lote entero.

## 9. Relacionado

- El JSON etiquetado sirve también como gold standard para
  `POST /api/v1/analytics/ab-test-profiles` (RN-111; runbook, I04).
- `scripts/eval-retrieval.py` es el control análogo para el RAG del
  content-service, con `docs/golden-queries/`.
