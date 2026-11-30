# Informe de preparación y pruebas — Docker Swarm

Fecha: 30 de noviembre de 2026. Rama `features/swarm`, creada desde `features/sqs-lambda` / `9aa7ec4`, con árbol limpio al inicio. No se hicieron merges ni modificaciones en EC2, Nginx, API Gateway o los recursos SQS/Lambda/CloudWatch.

## Resultado

Se preparó el stack completo con cinco servicios y se verificó localmente sobre **dos motores Docker independientes**, con roles manager y worker. Diario escaló de una a dos réplicas saludables en nodos distintos. Ambas utilizaron el mismo JWT y la misma base, y se comprobó persistencia al reemplazar la tarea PostgreSQL.

Los dos motores de prueba son contenedores Docker-in-Docker aislados en el equipo local, no dos instancias EC2. Permiten verificar Swarm real, distribución, red overlay y aplicación; no acreditan conectividad ni permisos AWS. Se detuvieron al finalizar, conservando contenedores, volúmenes y datos.

La guía de activación manual es [Docker_Swarm.md](Docker_Swarm.md). La implementación está preparada y probada localmente; el despliegue Swarm y sus evidencias reales en AWS siguen pendientes.

## Archivos creados y modificados

| Archivo | Contenido |
| --- | --- |
| `MindSet/swarm.yaml` | Stack v3 separado de Compose, cinco servicios, overlay, límites y políticas de actualización. |
| `MindSet/scripts/swarm.py` | Preparación/carga de imágenes, resolución segura de variables, validación y despliegue manual protegido. |
| `MindSet/scripts/tests/test_swarm.py` | 15 pruebas de configuración, distribución y protección de datos. |
| `MindSet/documentos/Docker_Swarm.md` | Preparación AWS, red, imágenes, respaldo, transición, escalamiento y retorno a Compose. |
| `MindSet/documentos/Informe_fase_Swarm.md` | Este informe de resultados y pendientes. |
| `.gitignore` | Exclusión adicional de archivos TAR de imágenes. |
| `README.md` | Estado y enlace a la fase Swarm. |

No se modificaron Java, Dockerfiles, contratos REST, scripts SQL, `.env`, Compose local ni la implementación SQS/Lambda. No se agregaron Kubernetes, registro privado, base replicada, servicios de descubrimiento, automatización CI/CD ni agentes adicionales.

## Decisiones de despliegue

- PostgreSQL 17: una instancia en el manager con `mindset.datos=true`, utilizando el volumen externo existente `mindset_postgres_data`. No publica puerto.
- Usuarios, Profesionales y Citas: una réplica en el manager. Citas conserva su entorno y acceso AWS; no se exige un nuevo rol de SQS en el worker.
- Diario: inicialmente una réplica; al escalar a dos, máximo una por nodo. Su estado reside en PostgreSQL y no en archivos/sesiones locales.
- Las actualizaciones usan `stop-first`, particularmente importante para impedir dos procesos PostgreSQL sobre el mismo volumen. Existe una ventana de mantenimiento al pasar de Compose a Swarm.
- Los puertos 8081–8084 usan ingress para conservar los destinos de Nginx. Swarm no los limita al loopback: la guía exige bloquearlos exteriormente con el grupo de seguridad y conservar el filtro Nginx. Los puertos de cluster se limitan a miembros de su grupo.
- El cluster de un manager y un worker no elimina las dependencias únicas del manager/base ni suma la RAM de ambos para una JVM. No se declara alta disponibilidad.

## Distribución de imágenes

El operador construye los cuatro servicios y etiqueta también la imagen PostgreSQL 17 ya presente, usando una versión `swarm-COMMIT`. El helper exporta cinco imágenes con `docker save`, genera SHA-256 y un manifiesto de IDs, y verifica esos valores al cargar en el worker con `docker load`.

No se envían imágenes a un registro ni se incluye configuración privada. El despliegue utiliza `--resolve-image never` y exige precarga en cada nodo; no hay distribución automática si se incorpora otro nodo. Los archivos se guardan fuera del repositorio y se transfieren mediante el acceso SSH del operador.

El helper interpreta `.env` a través de `docker compose config --format json`, captura el resultado en memoria y transmite las variables al proceso de stack. No utiliza `source`/`eval`, no imprime la configuración resuelta y no vuelve a interpolar una salida previamente renderizada. SQS permanece opcional, con credenciales limitadas a Citas.

## Pruebas automatizadas nuevas

Comando desde la raíz:

```bash
python -B -m unittest discover -s MindSet/scripts/tests -p 'test_*.py' -v
```

Resultado: **15 pruebas aprobadas**, sin instalar dependencias Python. Se verificó:

- Stack compatible con `docker stack config`, sin `build` ni `depends_on`.
- PostgreSQL único, fijado al manager, volumen externo y sin puerto publicado.
- Diario con dos réplicas en nodos distintos, overlay y conexión a la base compartida.
- JWT común y variables AWS solamente en Citas, ubicada en el manager.
- Rechazo de etiquetas mutables/incorrectas, archivo de salida existente y archivo dentro del repositorio.
- SHA-256 incorrecto impide cargar imágenes.
- Conservación de valores especiales al preparar el entorno; SQS activo exige región/URL.
- Un worker no puede desplegar; se exige respaldo y se bloquean Compose activo u otros escritores del volumen.

Se comprobó la sintaxis de los **16 bloques Bash** de la guía mediante `bash -n`, sin ejecutar esas instrucciones de AWS.

No se repitieron las 54 pruebas Java ni las 8 Python de Lambda de la fase anterior: sus archivos no cambiaron. No se presentan esos resultados anteriores como nuevas ejecuciones. Se reutilizaron las imágenes locales previamente construidas para verificar las aplicaciones reales sobre la nueva orquestación.

## Prueba local de dos nodos

Entorno: Docker Desktop/Engine habitual 29.9.3, con dos motores anidados **25.0.5**, comparables a la API de Engine 25 utilizada en EC2. El motor habitual permaneció con Swarm `inactive`; no se incorporó al cluster.

Recursos de prueba identificados:

- Manager: `mindset-swarm-prueba-5cdce5-manager`.
- Worker: `mindset-swarm-prueba-5cdce5-worker`.
- Etiqueta de imágenes: `swarm-prueba-3f69df`.

Se utilizaron bases y claves ficticias independientes. El volumen `mindset_postgres_data` de esa prueba pertenece al motor anidado del manager, **no** al motor habitual que conserva los datos locales del usuario. Se verificó que los motores fueran distintos antes de prepararlo.

Resultados comprobados:

| Comprobación | Resultado |
| --- | --- |
| Manager Leader y worker Ready/Active | Correcto |
| Exportación, carga e IDs de cinco imágenes | Correcto en ambos nodos |
| Transición de PostgreSQL independiente a servicio Swarm sobre su volumen de prueba | Correcta, con respaldo previo |
| Cinco servicios del stack | Operativos |
| Cuatro health desde loopback del manager | UP |
| Registro, login y consulta de cuenta | Correctos |
| JWT compartido entre servicios | Correcto |
| Sin JWT y permiso administrativo con estudiante | HTTP 401 y 403 |
| Diario: creación y lectura | Correctas |
| Consulta de Profesionales | HTTP 200 |
| Solicitud de Citas | Persistida en PENDIENTE |
| Escalamiento Diario 1 → 2 | Dos réplicas saludables, manager y worker |
| Lectura directa de ambas tareas con el mismo JWT | Mismo registro persistido |
| POST concurrentes a las dos réplicas, con un estudiante nuevo | Un HTTP 201, un HTTP 409 y un solo registro |
| Alta administrativa y perfil profesional | Correctos |
| Comunicación real Profesionales → Usuarios por overlay | Correcta |
| Reemplazo forzado de la tarea PostgreSQL | Recuperó salud con el mismo volumen |
| Lectura posterior de diario y solicitud | Datos conservados, cita PENDIENTE |

Al escalar hay cinco servicios y **seis tareas**: cuatro servicios con una tarea cada uno y Diario con dos. Se esperó salud, no solamente estado Running.

Las aplicaciones/servicios habituales del equipo no se detuvieron ni recrearon. Al cierre, los cinco contenedores Compose de MindSet seguían saludables y los contenedores ajenos seguían ejecutándose. Solo se detuvieron los dos motores de prueba, con tiempo de apagado suficiente. No se eliminaron volúmenes ni datos. Sus almacenamientos y los archivos de prueba se conservaron fuera de Git.

## Commits

1. `a34d000` — `feat(swarm): definir servicios y conservar PostgreSQL en manager`.
2. `b42c821` — `feat(swarm): distribuir imagenes y validar datos antes del despliegue`.

El commit de cierre incorpora documentación y este informe. Su identificador se consulta en `git log --oneline features/sqs-lambda..features/swarm`. El resultado del push se confirma al entregar la fase; este archivo no presupone su éxito.

## Verificaciones pendientes en AWS

1. Crear/configurar manualmente el worker y comprobar versiones/arquitectura, VPC, rutas y puertos de cluster. Elegir un CIDR overlay que no colisione con VPC/redes existentes.
2. Cargar el paquete correcto en ambos motores y verificar roles Ready/Active e IDs de imágenes.
3. Revisar cambios locales, respaldar las cuatro bases y preparar una ventana de mantenimiento. Una restauración del respaldo debe comprobarse en un entorno aislado, no sobre la base activa.
4. Detener Compose durante el cambio y activar el stack con el volumen original, sin inicializar otro directorio PostgreSQL.
5. Comprobar health, datos existentes, JWT/roles/propietario y el recorrido funcional a través de Nginx/API Gateway.
6. Escalar Diario y documentar dos tareas saludables en nodos distintos, lectura consistente y límites de recursos.
7. Verificar desde fuera de EC2 que los puertos de aplicaciones/PostgreSQL no sean accesibles y que las operaciones internas sigan bloqueadas por la entrada pública.
8. Con SQS habilitado, comprobar credenciales/IMDSv2, publicación real y correlación de IDs en Lambda/CloudWatch. Localmente se mantuvo SQS deshabilitado para no tocar recursos reales; no se acreditan estas llamadas AWS.

La guía incluye retorno controlado a Compose conservando el volumen externo. No se ejecutaron comandos SSH ni cambios en AWS. CI/CD y la evaluación posterior siguen esperando su fase y planificación correspondientes.
