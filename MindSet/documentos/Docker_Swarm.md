# MindSet — Docker Swarm con manager y worker

Esta guía conserva el procedimiento manual incorporado en `features/swarm`, basado en `features/sqs-lambda` / `9aa7ec4`. El [estado final del EFT](Estado_final_EFT.md) corresponde a dos EC2 operativas y al despliegue posterior por CI/CD. `compose.yaml` sigue disponible para desarrollo en un solo equipo; `swarm.yaml` es el archivo separado para `docker stack deploy`.

## 1. Distribución y límites

| Servicio | Ubicación | Réplicas finales EFT |
| --- | --- | ---: |
| PostgreSQL 17 | Manager con etiqueta `mindset.datos=true` | 1 |
| Usuarios | Manager | 1 |
| Profesionales | Manager | 1 |
| Citas | Manager | 1 |
| Diario | Una en Manager y una en Worker | 2 |

El estado final tiene cinco servicios y seis tareas. La plantilla conserva `DIARIO_REPLICAS` con valor predeterminado 1; el despliegue final utiliza 2. Las [mediciones de carga](../anexos/pruebas-carga/README.md) documentan el cambio temporal 2 → 1 → 2 y sus resultados, sin una mejora observada de rendimiento.

Diario no conserva archivos locales ni sesiones HTTP. Ambas réplicas verifican el mismo JWT y utilizan la misma base PostgreSQL. El índice único de estudiante/fecha conserva la regla de un registro diario incluso entre réplicas. `max_replicas_per_node: 1` exige nodos distintos al escalar a dos; con estos dos nodos no se deben pedir tres réplicas.

Citas permanece en el manager para conservar el rol IAM/acceso a SQS ya preparado. Sus variables, contrato y estado `PENDIENTE` no cambian. El worker no requiere credenciales AWS para Diario.

PostgreSQL utiliza **el volumen local existente `mindset_postgres_data`**, declarado externo y fijado al manager. No se monta SQL de inicialización ni se crean bases vacías durante la transición. No se escala PostgreSQL ni se comparte el mismo directorio entre dos procesos PostgreSQL. Un volumen local no se copia al worker y Swarm no convierte la base en alta disponibilidad.

Un manager y un worker demuestran roles, red overlay y réplicas; no dan tolerancia a la caída del manager, quorum redundante ni memoria combinada para una JVM. El manager y su disco siguen siendo dependencias únicas. No drenar el manager de datos para la demostración.

## 2. Diferencias frente a Compose

- Swarm utiliza el formato Compose v3 y no construye imágenes mediante `stack deploy`; se preparan y cargan antes.
- No se utiliza `depends_on`. Las aplicaciones pueden intentar arrancar antes de PostgreSQL; sus políticas de reinicio permiten recuperarse. Esperar salud real, no solo tareas Running.
- La red `backend` es overlay y mantiene los nombres `postgres`, `ms-usuarios` y `ms-profesionales` de las conexiones internas.
- Límites iniciales por aplicación: 768 MiB y una CPU; reserva de memoria 256 MiB. PostgreSQL tiene límite 1 GiB. Son valores iniciales que deben medirse en AWS.
- Actualizaciones `stop-first` evitan dos instancias PostgreSQL sobre el volumen y reducen picos de memoria. No se promete actualización sin interrupciones.
- Los healthchecks de las aplicaciones proceden de sus Dockerfiles; PostgreSQL usa `pg_isready`.

**Los puertos ingress de Swarm no quedan limitados a 127.0.0.1 como los publicados por Compose.** 8081–8084 se reservan en todos los nodos y el routing mesh distribuye las conexiones. Antes del cambio, cerrar esos puertos en los grupos de seguridad para Internet y otros equipos no autorizados. PostgreSQL no publica ningún puerto.

Nginx continúa instalado en el manager y puede usar `127.0.0.1:8081` a `:8084`. Su filtro de rutas sigue bloqueando `/interno/**` y `/actuator/**` desde el acceso público. Los puertos publicados se mantienen para conservar sus destinos, pero su protección exterior depende también del grupo de seguridad. No eliminar ese filtro ni abrir los puertos de las aplicaciones para resolver problemas de Swarm.

## 3. Preparar los dos nodos en AWS

Las siguientes acciones las realiza manualmente el operador. La implementación del repositorio no las ejecuta.

1. Conservar la EC2 actual Amazon Linux 2023 `t3.large` como manager, sus discos, Nginx, `.env` y datos.
2. Crear una segunda EC2 Amazon Linux 2023 **x86_64** para worker, en la misma VPC; utilizar conectividad privada entre ambas. `t3.medium` (4 GiB) es un punto de partida para una réplica Diario y el sistema operativo, sujeto a límites/capacidad del laboratorio y medición; no es un requisito de la rúbrica.
3. El worker solo necesita Docker Engine y Python 3.9 o posterior para cargar imágenes. No necesita Maven, JDK, Git, Compose, Nginx ni una copia de `.env`. Utilizar versiones Engine compatibles, preferiblemente la misma versión en ambos nodos; verificarlas antes de unir el cluster.
4. Conservar en el manager sus herramientas ya instaladas. No actualizarlo de forma indiscriminada para copiar un comando.

En el worker nuevo, desde su terminal:

```bash
sudo dnf install -y docker python3
sudo systemctl enable --now docker
sudo usermod -aG docker ec2-user
# Salir y reconectar la sesion SSH para aplicar el grupo.
docker version
python3 --version
```

### Grupos de seguridad y conectividad

Crear/asociar un grupo para los nodos Swarm, por ejemplo `mindset-swarm-nodos`, con origen **el propio grupo**, no Internet:

| Puerto/protocolo | Destino/uso |
| --- | --- |
| TCP 2377 | Administración del cluster en el manager |
| TCP 7946 | Descubrimiento entre nodos |
| UDP 7946 | Descubrimiento entre nodos |
| UDP 4789 | Datos de redes overlay/ingress |

Mantener SSH restringido al acceso administrativo autorizado. El acceso público HTTP/HTTPS existente corresponde al manager/Nginx; el worker no necesita exponer HTTP. No abrir 8081–8084 ni PostgreSQL al exterior. No abrir la API Docker 2375/2376. No se requiere un registro en el puerto 5000.

Revisar también NACL, rutas y firewall del sistema si los hubiera; el grupo de seguridad por sí solo no garantiza conectividad. El tráfico overlay de este ejercicio no agrega cifrado de datos entre nodos; se limita a la VPC y a los miembros del grupo. El plano de control Swarm sí utiliza sus mecanismos TLS.

### Inicializar y unir

Sustituir las IP por las **privadas reales** y asegurarse antes con `docker info` de que no se está operando otro cluster. Revisar el CIDR de la VPC, las rutas y las redes Docker: el rango overlay debe ser distinto para evitar colisiones. `10.210.0.0/16` es solo un ejemplo que debe comprobarse en ese entorno. Ejecutar en el manager:

```bash
IP_MANAGER=IP_PRIVADA_REAL_MANAGER
CIDR_OVERLAY=10.210.0.0/16
docker info --format '{{.Swarm.LocalNodeState}}'
ip -4 route
docker swarm init --advertise-addr "$IP_MANAGER" --data-path-addr "$IP_MANAGER" \
  --default-addr-pool "$CIDR_OVERLAY" --default-addr-pool-mask-length 24 >/dev/null
ID_MANAGER=$(docker info --format '{{.Swarm.NodeID}}')
docker node update --label-add mindset.datos=true "$ID_MANAGER"
docker node ls
# Consultar el token solo en una terminal privada; no publicarlo ni grabarlo.
docker swarm join-token -q worker
```

Si el manager ya pertenece al cluster correcto, no repetir `swarm init` ni abandonarlo. No usar `--force-new-cluster`.

En el worker, introducir el token sin escribir su valor literal en el historial:

```bash
IP_MANAGER=IP_PRIVADA_REAL_MANAGER
IP_WORKER=IP_PRIVADA_REAL_WORKER
read -rsp 'Token privado del worker: ' TOKEN_MINDSET
printf '\n'
docker swarm join --token "$TOKEN_MINDSET" --advertise-addr "$IP_WORKER" \
  --data-path-addr "$IP_WORKER" "$IP_MANAGER:2377"
unset TOKEN_MINDSET
```

Volver al manager: `docker node ls` debe mostrar un `Leader` y un `worker`, ambos Ready y Active. Solo el manager de los datos debe tener `mindset.datos=true`; no copiar esa etiqueta al worker.

## 4. Preparar y distribuir imágenes sin un registro adicional

La distribución manual utiliza `docker save/load`. Funciona con la imagen almacenada localmente en cada motor y `--resolve-image never`. Cada incorporación de un nodo o versión exige cargar primero sus imágenes; Swarm no las transfiere automáticamente desde el manager.

En el manager, conservar cualquier cambio local antes de actualizar el clon. Si Git muestra modificaciones, revisarlas y preservarlas; no forzar checkout/reset. Desde la raíz del clon:

```bash
git status --short --branch
git fetch origin
git switch --track origin/features/swarm
# Si ya existe localmente: git switch features/swarm
git pull --ff-only
ETIQUETA="swarm-$(git rev-parse --short=12 HEAD)"
cd MindSet
install -d -m 700 "$HOME/mindset-artefactos"
ARCHIVO_IMAGENES="$HOME/mindset-artefactos/${ETIQUETA}.tar"
python3 -B scripts/swarm.py imagenes --tag "$ETIQUETA" --archivo "$ARCHIVO_IMAGENES"
```

El comando construye los cuatro proyectos mediante sus Dockerfiles, uno a la vez, etiqueta sus imágenes y la imagen PostgreSQL 17 que ya existe en el manager. No hace un pull ni cambia la imagen del contenedor PostgreSQL en ejecución. Genera un TAR y un manifiesto `.tar.json` con SHA-256 e IDs. No sobrescribe archivos existentes y rechaza generarlos dentro del repositorio. No exporta `.env` ni capas de contenedores con datos.

`--sin-construir` sirve únicamente si las imágenes `:local` ya fueron construidas y comprobadas para ese código; no utilizarlo para etiquetar imágenes antiguas como si fueran una versión nueva. No reutilizar la misma etiqueta para contenidos distintos.

Transferir **TAR, manifiesto y `scripts/swarm.py`** al worker usando SCP desde el equipo del operador. No copiar claves SSH privadas al servidor ni incluirlas en Git. Ejemplo desde ese equipo, sustituyendo rutas, IP y COMMIT:

```bash
scp -i /ruta/privada/clave-manager.pem \
  ec2-user@IP_PUBLICA_MANAGER:/home/ec2-user/mindset-artefactos/swarm-COMMIT.tar \
  /ruta/privada/artefactos/
scp -i /ruta/privada/clave-manager.pem \
  ec2-user@IP_PUBLICA_MANAGER:/home/ec2-user/mindset-artefactos/swarm-COMMIT.tar.json \
  /ruta/privada/artefactos/
# Crear antes /home/ec2-user/mindset-artefactos en el worker.
scp -i /ruta/privada/clave-worker.pem \
  /ruta/privada/artefactos/swarm-COMMIT.tar \
  /ruta/privada/artefactos/swarm-COMMIT.tar.json \
  /ruta/local/del/clon/MindSet/scripts/swarm.py \
  ec2-user@IP_PUBLICA_WORKER:/home/ec2-user/mindset-artefactos/
```

En el worker:

```bash
python3 -B "$HOME/mindset-artefactos/swarm.py" cargar \
  --archivo "$HOME/mindset-artefactos/swarm-COMMIT.tar"
docker image ls --format '{{.Repository}}:{{.Tag}} {{.ID}}'
```

Sustituir COMMIT por la etiqueta real generada. La carga verifica el SHA-256 antes de importar y comprueba los cinco IDs después. Preparar/exportar desde el manager evita diferencias de representación de IDs entre motores con almacenes de imágenes distintos. Si hay una discrepancia, no continuar: revisar versiones de Engine/almacén y transferir el paquete correcto. El checksum detecta cambios del archivo, no reemplaza la confianza del canal SSH.

## 5. Respaldo y cambio controlado de Compose a Swarm

Programar una ventana de mantenimiento: hay una pausa al cambiar el único PostgreSQL y los puertos. Mantener el acceso de clientes detenido durante el respaldo final y la transición para que no haya nuevas escrituras. **No ejecutar Compose y Swarm simultáneamente sobre el volumen.**

Desde `MindSet/` en el manager, antes de detener PostgreSQL:

```bash
set -euo pipefail
umask 077
CARPETA_RESPALDO="$HOME/mindset-respaldos/$(date -u +%Y%m%dT%H%M%SZ)"
install -d -m 700 "$CARPETA_RESPALDO"
docker compose stop ms-usuarios ms-diario ms-profesionales ms-citas
docker compose exec -T postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 \
  -c "SELECT datname FROM pg_database WHERE datname IN ('usuarios_db','diario_emocional_db','profesionales_db','solicitudes_cita_db') ORDER BY datname;"
docker compose exec -T postgres pg_dumpall -U postgres > "$CARPETA_RESPALDO/pre-swarm.sql"
test -s "$CARPETA_RESPALDO/pre-swarm.sql"
chmod 600 "$CARPETA_RESPALDO/pre-swarm.sql"
docker volume inspect mindset_postgres_data --format '{{.Name}} {{.Driver}}'
```

Comprobar que aparecen las cuatro bases y que `pg_dumpall` terminó sin error. Un archivo no vacío no acredita por sí solo una restauración comprobada; esa prueba se debe hacer en un entorno aislado, nunca restaurando encima del servicio activo. Conservar el respaldo fuera de Git y de archivos compartidos: contiene datos privados y hashes de cuentas.

Mantener `.env`, su contraseña PostgreSQL, JWT e INTERNAL_API_KEY. No copiar un archivo de ejemplo encima ni regenerar claves. Los tokens existentes conservan su validez hasta su expiración normal si no cambia JWT_SECRET.

Con ambas imágenes cargadas y los nodos listos, desde la misma carpeta y sesión:

```bash
python3 -B scripts/swarm.py validar --tag "$ETIQUETA"
docker compose stop postgres
python3 -B scripts/swarm.py desplegar --tag "$ETIQUETA" \
  --respaldo "$CARPETA_RESPALDO/pre-swarm.sql"
docker stack services mindset
docker stack ps mindset --no-trunc
```

El helper utiliza Compose para resolver `.env` en memoria, sin `source`, `eval` ni imprimir su contenido. `docker stack deploy` no carga `.env` automáticamente; usar el helper para conservar correctamente los valores. No pasar a `stack deploy` una salida renderizada que pueda volver a interpolarse.

Antes de desplegar, exige manager/worker preparados, etiqueta de datos única, volumen local existente con `PG_VERSION=17` y archivos base, cinco imágenes locales y respaldo previo no vacío. Rechaza el despliegue si el Compose de MindSet sigue activo o si otro contenedor escribe en el volumen. La validación no puede comprobar por sí sola los permisos AWS, los grupos de seguridad ni que el worker recibió las imágenes; esos pasos se verifican separadamente.

El envío del stack es asíncrono: no significa que todo esté saludable. Esperar hasta obtener cinco servicios `1/1` y salud UP:

```bash
docker stack services mindset
for puerto in 8081 8082 8083 8084; do
  curl --fail --silent --show-error "http://127.0.0.1:$puerto/actuator/health"
  printf '\n'
done
docker service logs --tail 50 mindset_ms-citas
```

Los reintentos iniciales mientras arranca la base pueden aparecer en logs. Si no converge, revisar `docker service ps SERVICIO --no-trunc`, red y memoria antes de cambiar configuración. No publicar salidas completas de `docker service inspect` o `docker inspect`: contienen variables sensibles.

## 6. Demostrar el escalamiento de Diario

Primero repetir el recorrido funcional conocido con datos ficticios: registro/login, diario, perfil profesional y solicitud `PENDIENTE`, más 401/403. Con SQS habilitado, seguir también su guía y correlacionar el evento; la recepción en Lambda sigue sin confirmar la cita.

Desde el manager:

```bash
docker service inspect mindset_ms-diario --format '{{.Spec.Mode.Replicated.Replicas}}'
docker service scale mindset_ms-diario=2
docker service ps mindset_ms-diario --filter desired-state=running \
  --format '{{.Name}} {{.Node}} {{.CurrentState}}'
docker stack services mindset
```

Esperar `2/2` y dos filas Running en nodos distintos. Verificar además salud y acceso funcional: una tarea Running puede no estar lista todavía. El Nginx del manager conserva su destino `127.0.0.1:8082`; el routing mesh distribuye las solicitudes entre réplicas.

Comprobar con el mismo JWT que el registro creado sigue siendo uno y que sus datos se consultan desde ambas réplicas. Para una evidencia directa, con un estudiante ficticio que ya tenga su registro, introducir un JWT vigente y consultar desde una tarea Usuarios del manager las IP de tareas Diario en `mindset_backend`:

```bash
TAREA_USUARIOS=$(docker ps -q --filter label=com.docker.swarm.service.name=mindset_ms-usuarios)
test -n "$TAREA_USUARIOS"
read -rsp 'JWT privado del estudiante de prueba: ' JWT_PRUEBA_SWARM
printf '\n'
for tarea in $(docker service ps mindset_ms-diario --filter desired-state=running -q); do
  IP_DIARIO=$(docker inspect "$tarea" --format '{{range .NetworksAttachments}}{{if eq .Network.Spec.Name "mindset_backend"}}{{index .Addresses 0}}{{end}}{{end}}')
  IP_DIARIO="${IP_DIARIO%/*}"
  test -n "$IP_DIARIO"
  docker exec "$TAREA_USUARIOS" curl --fail --silent --show-error \
    -H "Authorization: Bearer $JWT_PRUEBA_SWARM" "http://$IP_DIARIO:8082/api/diario/registros"
  printf '\n'
done
unset JWT_PRUEBA_SWARM
```

No publicar IP internas, tokens ni abrir acceso exterior para esta prueba. Se comprueba el mismo registro desde ambas réplicas sin agregar endpoints de diagnóstico al backend.

Si se redepliega el stack después de escalar manualmente, el archivo vuelve al valor inicial 1 salvo que se indique:

```bash
python3 -B scripts/swarm.py desplegar --tag "$ETIQUETA" --diario-replicas 2 \
  --respaldo "$CARPETA_RESPALDO/pre-swarm.sql"
```

Para terminar la demostración y reducir consumo:

```bash
docker service scale mindset_ms-diario=1
```

La reserva Hikari es por réplica: cada Diario puede abrir hasta cinco conexiones. No escalar indefinidamente sin medir memoria, CPU y capacidad PostgreSQL. Una réplica adicional no elimina la dependencia del manager/base únicos.

## 7. SQS, acceso y vuelta a Compose

Swarm recibe la misma bandera, región, URL y credenciales opcionales de Citas resueltas por Compose. Con rol de instancia, comprobar acceso IMDSv2 desde la tarea del manager como en la fase SQS. No mover Citas al worker sin preparar allí sus permisos y acceso. El control de Docker permite inspeccionar variables: mantenerlo restringido y no compartir inspecciones completas.

Nginx, API Gateway, SQS y Lambda permanecen configurados manualmente. Verificar desde un equipo externo que los puertos 8081–8084 y PostgreSQL no responden, que Gateway sí funciona con JWT y que el acceso público a `/interno/**` sigue rechazado. Esta fase no agrega notificaciones ni cambia estados.

Para volver a Compose durante una ventana de mantenimiento, detener entradas de clientes y guardar un respaldo actualizado desde la tarea PostgreSQL del manager:

```bash
set -euo pipefail
: "${CARPETA_RESPALDO:?Definir el directorio privado donde guardar el respaldo de retorno}"
PG_SWARM=$(docker ps -q --filter label=com.docker.swarm.service.name=mindset_postgres)
test -n "$PG_SWARM"
umask 077
docker exec "$PG_SWARM" pg_dumpall -U postgres > "$CARPETA_RESPALDO/antes-retorno.sql"
test -s "$CARPETA_RESPALDO/antes-retorno.sql"
docker stack rm mindset
```

`stack rm` elimina servicios/redes del stack, **no el volumen externo**. Esperar en ambos nodos a que no existan tareas/contenedores del stack y, en particular, que PostgreSQL Swarm haya terminado. No iniciar otro PostgreSQL mientras el anterior sigue vivo. Revisar después que los puertos estén liberados. Solo entonces, en el manager:

```bash
docker ps --filter label=com.docker.stack.namespace=mindset
# Continuar unicamente cuando no haya contenedores del stack en ninguno de los nodos.
docker compose up -d --no-build --wait --wait-timeout 240
docker compose ps
```

No utilizar `down -v`, `volume rm`, `system prune`, `swarm leave --force` ni borrar carpetas de datos para cambiar de modalidad. No ejecutar Compose/Swarm de forma concurrente sobre el mismo volumen. No hay que eliminar el cluster para volver a Compose.

## 8. Pruebas locales y evidencias AWS

Desde la raíz del repositorio:

```bash
python3 -B -m unittest discover -s MindSet/scripts/tests -p 'test_*.py' -v
```

Las pruebas de formato utilizan el CLI Docker para validar el stack sin desplegarlo; las demás comprueban etiquetas, integridad, preservación de valores y protecciones para la base. No necesitan paquetes Python adicionales.

La prueba de dos motores locales, cuando esté disponible, no equivale a dos EC2 ni verifica sus reglas de red. Los resultados concretos están en [Informe_fase_Swarm.md](Informe_fase_Swarm.md). Guardar posteriormente en AWS:

1. Dos instancias/nodos con sus roles Ready/Active, sin exponer tokens.
2. Carga de las mismas imágenes versionadas en ambos nodos.
3. Cinco servicios operativos y cuatro health UP, con el volumen original en el manager.
4. Diario `1/1 → 2/2`, con tareas saludables en manager y worker.
5. Recorrido funcional, seguridad y lectura de datos existentes después del cambio.
6. Evento SQS/Lambda/CloudWatch correlacionado cuando esa integración esté habilitada.
7. Puertos internos inaccesibles desde Internet y entrada pública filtrada por Nginx/Gateway.

## Referencias oficiales

- [Stack deploy y formato v3](https://docs.docker.com/engine/swarm/stack-deploy/).
- [Servicios, caché local de imágenes y routing mesh](https://docs.docker.com/engine/swarm/services/).
- [Redes y puertos entre nodos](https://docs.docker.com/engine/swarm/networking/).
- [Routing mesh](https://docs.docker.com/engine/swarm/ingress/).
- [Variables .env: Compose frente a Swarm](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/).
- [Máximo de réplicas por nodo](https://docs.docker.com/reference/cli/docker/service/create/).
- [Tipos T3](https://aws.amazon.com/ec2/instance-types/t3/).
