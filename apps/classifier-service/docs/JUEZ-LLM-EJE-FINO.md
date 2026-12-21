# Juez LLM del eje superficial↔reflexiva

Componente de contenido que decide el eje **superficial ↔ reflexiva** leyendo la
conversación del episodio con un LLM, en lugar del proxy conductual del subgrupo
(`experimentacion >= REFLEX_EXP` en `services/subgrupo.py`). Desde `tree_version`
v4.0.0 el veredicto **gobierna** la etiqueta oficial `appropriation`
([ADR-057](../../../docs/adr/057-juez-llm-clasificador-oficial-y-eje-autonomo.md));
la regla trivaluada está en [ADR-062](../../../docs/adr/062-regla-trivaluada-kleene-y-bump-tree-version.md).

## Qué episodios juzga

- **Juez v1** (`EJE_FINO_JUEZ_VERSION=v1`, default, `services/regimen_llm.py`):
  subgrupos `colaborador_reflexivo`, `colaborador_funcional` y `desenganchado`
  (`SUBGRUPOS_JUZGADOS_POR_JUEZ`). La delegación pasiva la sigue decidiendo el
  árbol de subgrupos; el eje autónomo (sin prompts) y `indeterminado` no pasan
  por el juez.
- **Juez v2/v3** (`services/juez_v2.py`, `services/juez_v3.py`): además juzga
  `dependiente_delegador` y `dependiente_sobreuso`, lee la traza ciega del
  estudio (`services/traza_ciega.py`), verifica que cada cita sea textual y
  decide el régimen con `services/regla_mtac.py`.

## Garantías de diseño

- **La regla la garantiza el código, no el LLM.** `regimen_segun_regla()` aplica
  la regla a las 4 dimensiones (trivaluadas: `presente`, `ausente`,
  `no_evaluable`, con Kleene fuerte). Si el régimen del modelo no coincide,
  el estado es `inconsistente`.
- **Estados**: `ok`, `inconsistente`, `baja_confianza` (confianza < 0,70),
  `error_parseo`, `abstencion_traza_insuficiente`. Solo `ok` gobierna.
- **Fallback**: sin `ok`, o si el ai-gateway falla, se conserva la etiqueta del
  proxy conductual y el episodio queda `needs_review` (cola de revisión). Con
  v2/v3, un ex-pasiva sin `ok` queda `sin_clasificar`. Cerrar un episodio nunca
  falla por el LLM.
- **Auditoría**: el veredicto crudo se persiste siempre en
  `Classification.features['regimen_llm']`, con `prompt_version`
  (`eje_fino_v1.2.0` en v1; `juez_version` en v2/v3). Ni el prompt ni el modelo
  entran al `classifier_config_hash`.
- **Determinismo**: `temperature=0.0` y modelo fijado por `EJE_FINO_MODEL`.
  Los prompts v2/v3 están congelados por huella (`HUELLA_PROMPT_V2`,
  `HUELLAS_PROMPT_V3`): cambiarlos exige versión nueva.

## Archivos

| Archivo | Rol |
|---|---|
| `services/regimen_llm.py` | Juez v1: modelos, contexto, prompt (system + 3 few-shot + user), JSON schema, regla en código, `clasificar_regimen_llm`. |
| `services/juez_v2.py`, `services/juez_v3.py`, `services/regla_mtac.py` | Jueces MTAC y su regla. |
| `services/clients.py` | `AIGatewayClient.complete`. |
| `routes/classify_ep.py` | `_aplicar_juez_eje_fino` / `_aplicar_juez_mtac`: enganche en el POST de clasificación. |
| `config.py` | `EJE_FINO_LLM_ENABLED` (ON), `EJE_FINO_MODEL`, `EJE_FINO_MAX_TOKENS`, `EJE_FINO_JUEZ_VERSION`, `EJE_FINO_JUEZ_V3_PROMPT`, `AI_GATEWAY_URL`. |
| `tests/unit/test_regimen_llm.py`, `test_juez_v2.py`, `test_juez_v3.py`, `test_juez_v3_2.py` | Tests unitarios. |
| `scripts/validar-eje-fino-llm.py` (raíz del repo) | Harness: corre el juez sobre N episodios y calcula κ vs gold. |
| `scripts/exportar-episodios-eje-fino.py` (raíz del repo) | Export BD → JSON para el harness. |

## Cómo validar (antes de activar)

```bash
# 1. Exportar los episodios del eje fino (gold + events) desde la BD de prod.
uv run python scripts/exportar-episodios-eje-fino.py \
    --classifier-db "$CLASSIFIER_DB_URL" --ctr-db "$CTR_STORE_URL" \
    --out episodios_eje_fino.json --solo-zona-gris

# 2. Correr el juez y medir el κ (requiere el ai-gateway corriendo + key BYOK).
uv run python scripts/validar-eje-fino-llm.py \
    --input episodios_eje_fino.json --tenant-id <UUID> --model gpt-4o \
    --out detalle.json
```

El harness reporta los estados (ok / inconsistente / baja_confianza / error) y el
**κ + AC1 + IC** del juez con `platform_ops.kappa_analysis` (la misma maquinaria
que calcula el κ del piloto).

**Sin fuga de datos:** los episodios usados como few-shot
(`01ab7004`, `23ad4ade`) NO deben estar en el conjunto de evaluación — el harness
avisa si los detecta. Para la validación final, correr en k-fold rotando los
few-shot por fold (un input por fold).

## Cómo apagarlo o cambiar de juez

- `EJE_FINO_LLM_ENABLED=false`: la etiqueta queda la del subgrupo.
- `EJE_FINO_JUEZ_VERSION=v2|v3` y, para v3, `EJE_FINO_JUEZ_V3_PROMPT`.

Ninguno de los dos invalida clasificaciones existentes: cada veredicto dice con
qué prompt se emitió.

## Pendientes

- **k-fold + ablation** en el harness: el k-fold con rotación de few-shot requiere
  ejemplos con las 4 dimensiones anotadas por docentes. El ablation requiere
  variantes del system prompt.
- **Enunciado del TP**: el handler pasa `episode.get("enunciado")`, pero el
  ctr-service no devuelve ese campo, así que el juez lo recibe vacío;
  enriquecerlo desde `academic_main` mejoraría el contexto.
