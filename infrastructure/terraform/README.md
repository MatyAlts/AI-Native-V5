# Terraform

## Estado

**No se usa.** `main.tf` es un esqueleto: declara los providers `kubernetes`
y `helm` y una variable `kubeconfig_path`, sin ningún recurso, módulo ni
backend de estado configurado. Ningún workflow, target de `make` ni script lo
invoca.

La plataforma se despliega en EasyPanel a partir de los Dockerfiles del
repositorio, sin Kubernetes ni infraestructura como código: ver
[`docs/EASYPANEL-DEPLOY.md`](../../docs/EASYPANEL-DEPLOY.md).

## Si se retoma

El esqueleto suponía aprovisionar un clúster de Kubernetes y desplegar con el
chart de `infrastructure/helm/platform/`, que tampoco se usa y está incompleto
(no incluye el execution-service, el runner ni los workers del CTR; ver
[`ops/k8s/README.md`](../../ops/k8s/README.md)). Retomarlo implica elegir
proveedor, escribir los recursos y decidir dónde vive el estado; nada de eso
está hecho.
