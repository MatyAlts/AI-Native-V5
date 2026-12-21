# Cómo contribuir

## Proceso

1. Leer [`CLAUDE.md`](./CLAUDE.md): verdades operativas, invariantes y constantes que no se
   cambian. La documentación de cada servicio está en [`docs/servicios/`](./docs/servicios/README.md).
2. Antes de un cambio arquitectónico, leer los [ADRs](./docs/adr/) que lo tocan.
3. Crear una rama desde `main` con prefijo `feat/`, `fix/`, `docs/`, `refactor/` o `chore/`.
4. Abrir el PR contra `main` completando la plantilla
   ([`.github/pull_request_template.md`](./.github/pull_request_template.md)).
5. Esperar a que el CI pase y pedir review. `main` no recibe pushes directos.

Para cambios grandes o que tocan varios servicios se usa el flujo OpenSpec
(`openspec/`): propuesta, specs, diseño y tareas antes de implementar.

## Convenciones de código

### Python

- Python 3.12 y `uv` para dependencias (workspace con todos los `apps/*` y `packages/*`).
- `ruff check` y `ruff format` para lint y formato.
- `mypy` sobre todo el repo (strict relajado en `pyproject.toml`, opt-in por módulo).
- `pytest` con `pytest-asyncio`. Los tests corren con `--import-mode=importlib`: no agregar
  `__init__.py` en `apps/<svc>/tests/` (sí en sus subcarpetas).
- Los servicios se arrancan desde la raíz del repo: `pydantic_settings` busca `.env`
  relativo al directorio de trabajo.

### TypeScript

- TypeScript estricto (`noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`).
- `biome` para lint y formato.
- React 19, TanStack Router y Vitest.
- `PascalCase` para componentes, `camelCase` para funciones y variables.
- Toda página nueva lleva `HelpButton` con contenido en `helpContent.tsx`
  (ver [`.claude/skills/help-system-content/SKILL.md`](./.claude/skills/help-system-content/SKILL.md)).

### Commits

[Conventional Commits](https://www.conventionalcommits.org/):

```
feat(academic): agregar endpoint de búsqueda de comisiones
fix(ctr): reparar race condition en el worker de la partición 3
docs(servicios): actualizar tutor-service
```

## Cambios arquitectónicos

Todo cambio que afecte una decisión existente necesita un ADR:

1. Copiar [`docs/adr/_template.md`](./docs/adr/_template.md) a `docs/adr/NNN-titulo.md`.
2. Completarlo. Si reemplaza a otro ADR, marcar el anterior como superado.
3. Abrir el PR con el código y el ADR juntos.

Cambios que exigen cuidado especial (leer `CLAUDE.md` primero): fórmulas de hash del CTR y
del clasificador, `LABELER_VERSION`, `tree_version`, contratos de eventos del CTR,
`ROUTE_MAP` del api-gateway y políticas RLS.

## Qué tiene que traer un PR

- **Feature nueva:** tests unitarios, y de integración si toca base, red o bus.
- **Bug fix:** un test que reproduce el bug.
- **Tabla nueva con `tenant_id`:** policy RLS; `make check-rls` lo verifica en CI.
- **Endpoint nuevo para frontends:** entrada en el `ROUTE_MAP` del api-gateway.
- **Ruta de escritura nueva (POST, PUT, PATCH, DELETE):** declarala en
  `tests/unit/test_arquitectura_rutas_mutantes.py` del servicio, con el control que la
  protege. Con Clerk toda cuenta trae `estudiante,docente`, así que el rol solo no
  alcanza: hace falta membresía, que el recurso sea del que llama, o un permiso que
  tenga solo la supervisión. El test falla si la ruta no está declarada o si el
  control declarado no está en el código.
- **Cambio de contrato de evento:** actualización en `packages/contracts` y sus tests.
- **Epic cerrado:** smoke tests en `tests/e2e/smoke/`.

## CI

El workflow [`.github/workflows/ci.yml`](./.github/workflows/ci.yml) corre lint (ruff y
biome), typecheck (mypy y tsc), tests unitarios de Python con gate de cobertura
(`--cov-fail-under=60`), tests de frontend, build de frontends e imágenes Docker,
migraciones en seco, tests de RLS, smoke E2E, el escaneo de seguridad (Trivy) y el control
de drift numérico de `CLAUDE.md` (`make check-claude-md`).

## Dudas

Abrir un issue antes de empezar un cambio grande.
