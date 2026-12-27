-- Un rol de base por servicio, con lo minimo que cada uno necesita (ANV5-DB-001).
--
-- Ningun rol de servicio es superusuario, ni dueno de una base o de una tabla,
-- ni tiene BYPASSRLS: el aislamiento por tenant (ADR-001) se le aplica siempre.
-- Las tablas las crea y las altera quien MIGRA, con otra credencial
-- (`*_MIGRATION_DB_URL`).
--
--   rol              servicio                  permisos
--   svc_academic     academic-service          lee y escribe academic_main
--   svc_evaluation   evaluation-service        lee y escribe academic_main
--   svc_ctr          ctr-service y workers     lee y escribe ctr_store (en `events`
--                                              solo lee e inserta); lee
--                                              usuarios_comision de academic_main
--   svc_classifier   classifier-service        lee y escribe classifier_db; lee
--                                              usuarios_comision de academic_main
--   svc_content      content-service           lee y escribe content_db
--   svc_analytics    analytics-service         SOLO LEE academic_main, ctr_store y
--                                              classifier_db
--   svc_aigateway    ai-gateway                solo byok_keys y byok_keys_usage
--
-- COMO SE CORRE. Con psql, como el rol que migra (hoy `postgres`), DESPUES de
-- migrar las cuatro bases. Las contrasenas salen del entorno; sin las siete el
-- script corta sin tocar nada.
--
--   SVC_ACADEMIC_DB_PASSWORD=... (y las otras seis) \
--     psql -v ON_ERROR_STOP=1 -U postgres -f infrastructure/postgres/roles-de-servicio.sql
--
-- Se puede correr las veces que haga falta: crea lo que falta, vuelve a fijar la
-- contrasena y los permisos, y no quita nada a los roles que ya existian
-- (`postgres`, `academic_user`, `lector_estudio`, ...). Crear estos roles no
-- cambia nada para un servicio que sigue entrando con su URL de siempre.
--
-- TABLAS NUEVAS. `ALTER DEFAULT PRIVILEGES` deja dados los mismos permisos sobre
-- las tablas que cree despues el rol que corre este script. Si una migracion la
-- corre OTRO rol, hay que volver a correr este script. Un servicio que lee una
-- tabla puntual de otra base (usuarios_comision, byok_keys) no recibe nada por
-- defecto: una tabla nueva para el se agrega aca, a mano.
--
-- NO hace `REVOKE CONNECT ... FROM PUBLIC`: eso va al final, cuando todos los
-- servicios ya entran con su rol (docs/runbooks/roles-de-base-por-servicio.md).

\set ON_ERROR_STOP on

\getenv pw_academic   SVC_ACADEMIC_DB_PASSWORD
\getenv pw_evaluation SVC_EVALUATION_DB_PASSWORD
\getenv pw_ctr        SVC_CTR_DB_PASSWORD
\getenv pw_classifier SVC_CLASSIFIER_DB_PASSWORD
\getenv pw_content    SVC_CONTENT_DB_PASSWORD
\getenv pw_analytics  SVC_ANALYTICS_DB_PASSWORD
\getenv pw_aigateway  SVC_AIGATEWAY_DB_PASSWORD

-- Una variable sin definir o vacia corta aca, con error, antes de tocar nada.
\if :{?pw_academic} \else \set pw_academic '' \endif
\if :{?pw_evaluation} \else \set pw_evaluation '' \endif
\if :{?pw_ctr} \else \set pw_ctr '' \endif
\if :{?pw_classifier} \else \set pw_classifier '' \endif
\if :{?pw_content} \else \set pw_content '' \endif
\if :{?pw_analytics} \else \set pw_analytics '' \endif
\if :{?pw_aigateway} \else \set pw_aigateway '' \endif

SELECT count(*) > 0 AS hay_faltantes, coalesce(string_agg(nombre, ', '), '') AS faltantes
FROM (VALUES
    ('SVC_ACADEMIC_DB_PASSWORD',   :'pw_academic'),
    ('SVC_EVALUATION_DB_PASSWORD', :'pw_evaluation'),
    ('SVC_CTR_DB_PASSWORD',        :'pw_ctr'),
    ('SVC_CLASSIFIER_DB_PASSWORD', :'pw_classifier'),
    ('SVC_CONTENT_DB_PASSWORD',    :'pw_content'),
    ('SVC_ANALYTICS_DB_PASSWORD',  :'pw_analytics'),
    ('SVC_AIGATEWAY_DB_PASSWORD',  :'pw_aigateway')
) AS v(nombre, valor)
WHERE valor = ''
\gset

\if :hay_faltantes
    \echo 'ERROR: faltan variables de entorno:' :faltantes
    DO $$ BEGIN RAISE EXCEPTION 'roles-de-servicio.sql: faltan contrasenas, no se cambio nada'; END $$;
\endif

-- ── Roles ────────────────────────────────────────────────────────────

DO $$
DECLARE
    rol text;
BEGIN
    FOREACH rol IN ARRAY ARRAY[
        'svc_academic', 'svc_evaluation', 'svc_ctr', 'svc_classifier',
        'svc_content', 'svc_analytics', 'svc_aigateway'
    ] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = rol) THEN
            EXECUTE format('CREATE ROLE %I', rol);
        END IF;
    END LOOP;
END $$;

-- Los atributos se fijan siempre, tambien sobre un rol que ya existia: si
-- alguien le dio de mas, esta corrida se lo saca.
ALTER ROLE svc_academic   LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'pw_academic';
ALTER ROLE svc_evaluation LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'pw_evaluation';
ALTER ROLE svc_ctr        LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'pw_ctr';
ALTER ROLE svc_classifier LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'pw_classifier';
ALTER ROLE svc_content    LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'pw_content';
ALTER ROLE svc_analytics  LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'pw_analytics';
ALTER ROLE svc_aigateway  LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'pw_aigateway';

-- ── A que base entra cada uno ────────────────────────────────────────

GRANT CONNECT ON DATABASE academic_main
    TO svc_academic, svc_evaluation, svc_ctr, svc_classifier, svc_analytics, svc_aigateway;
GRANT CONNECT ON DATABASE ctr_store     TO svc_ctr, svc_analytics;
GRANT CONNECT ON DATABASE classifier_db TO svc_classifier, svc_analytics;
GRANT CONNECT ON DATABASE content_db    TO svc_content;

-- ── academic_main ────────────────────────────────────────────────────

\c academic_main

GRANT USAGE ON SCHEMA public
    TO svc_academic, svc_evaluation, svc_ctr, svc_classifier, svc_analytics, svc_aigateway;

-- academic y evaluation comparten la base: leen y escriben sus tablas.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO svc_academic, svc_evaluation;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO svc_academic, svc_evaluation;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO svc_academic, svc_evaluation;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO svc_academic, svc_evaluation;

-- analytics solo lee.
GRANT SELECT ON ALL TABLES IN SCHEMA public TO svc_analytics;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO svc_analytics;

-- ctr y classifier preguntan una sola cosa: si alguien es docente de una comision.
GRANT SELECT ON usuarios_comision TO svc_ctr, svc_classifier;

-- El ai-gateway guarda aca las claves BYOK y su uso, y nada mas.
GRANT SELECT, INSERT, UPDATE, DELETE ON byok_keys, byok_keys_usage TO svc_aigateway;

-- ── ctr_store ────────────────────────────────────────────────────────

\c ctr_store

GRANT USAGE ON SCHEMA public TO svc_ctr, svc_analytics;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO svc_ctr;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO svc_ctr;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO svc_ctr;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO svc_ctr;
-- `events` es append-only (ADR-010). Los triggers ya rechazan UPDATE, DELETE y
-- TRUNCATE; al rol del servicio ademas no se le da el permiso.
REVOKE UPDATE, DELETE, TRUNCATE ON events FROM svc_ctr;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO svc_analytics;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO svc_analytics;

-- ── classifier_db ────────────────────────────────────────────────────

\c classifier_db

GRANT USAGE ON SCHEMA public TO svc_classifier, svc_analytics;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO svc_classifier;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO svc_classifier;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO svc_classifier;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO svc_classifier;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO svc_analytics;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO svc_analytics;

-- ── content_db ───────────────────────────────────────────────────────

\c content_db

GRANT USAGE ON SCHEMA public TO svc_content;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO svc_content;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO svc_content;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO svc_content;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO svc_content;
