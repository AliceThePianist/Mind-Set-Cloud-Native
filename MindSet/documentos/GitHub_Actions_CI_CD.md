# GitHub Actions: compilación, publicación y despliegue de MindSet

Los workflows autorizan operaciones cloud únicamente desde `features/ci-cd`, con sus condiciones de actor, activación y entorno protegido. La ejecución [47406450442](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/47406450442) desplegó el commit `94313b5` en Swarm EC2 y terminó con once trabajos aprobados. El [estado final del EFT](Estado_final_EFT.md) distingue ese despliegue de las pruebas locales y de la preparación inicial descrita en los informes históricos. Esta guía no habilita por sí sola nuevas operaciones.

## 1. Qué hace cada etapa

| Etapa | Ejecución | Evidencia |
| --- | --- | --- |
| Compilar y probar | Push a `features/ci-cd`, incluido Markdown; pull requests con runners temporales sin secretos de AWS. | Cuatro `mvn verify`, XML JUnit y pruebas Python. |
| Publicar | Solo repositorio, rama y actor autorizados, después de aprobar todas las pruebas. | Cuatro imágenes GHCR, etiquetas `sha-COMMIT` y artefacto `release-COMMIT`. |
| Desplegar | Bandera habilitada, entorno protegido y aprobación del operador. Requiere Swarm ya operativo. | Digests realmente ejecutados, revisión del commit, salud y `DESPLIEGUE_VERIFICADO`. |
| Aprovisionar | Workflow separado, bandera, confirmación literal y aprobación. | Una instancia worker nueva creada mediante `RunInstances`, identificador y comprobaciones EC2. |

Una compilación o publicación exitosa no demuestra despliegue. Un plan de aprovisionamiento tampoco demuestra creación de infraestructura.

Se utiliza GitHub Actions, Maven, los Dockerfiles existentes, GHCR, SSH, Python estándar y AWS CLI. No se agrega un servidor de automatización, Terraform, CloudFormation ni otra plataforma. El aprovisionamiento del worker es independiente de actualizar las aplicaciones.

## 2. Workflows y pruebas

`.github/workflows/ci.yml` ejecuta:

1. Cuatro trabajos Java con Temurin 21 y PostgreSQL 17 temporal independiente por servicio. `./mvnw -B -ntp verify` incluye las pruebas unitarias y los cuatro contextos Spring; los valores de prueba del workflow son ficticios y no sirven para producción.
2. Python 3.14: Lambda, helper Swarm y controles del pipeline. No se consulta AWS durante esos tests; sus respuestas se simulan.
3. Validación YAML/expresiones con actionlint 1.7.12, descarga y SHA-256 fijados. Este paso desactiva los analizadores externos ShellCheck/Pyflakes; no equivale a esos análisis adicionales.
4. Construcción de las cuatro imágenes Linux AMD64 y publicación en GHCR. Las acciones están fijadas a commits; cada imagen lleva las etiquetas OCI `revision` y `source`.
5. Generación de `release.json` con el commit completo y cuatro referencias `@sha256:...`. El despliegue usa esos digests, no `latest` ni una etiqueta mutable.
6. Despliegue condicionado según la sección 5.

No hay filtros `paths-ignore` en CI ni en configuración cloud: un push exclusivamente Markdown a `features/ci-cd` puede iniciar los workflows. Los jobs cloud exigen además sus condiciones explícitas. Los push a `features/cierre-eft`, `develop` o `main` no coinciden con sus filtros de rama. Los pull requests ejecutan pruebas en runners hospedados por GitHub y no publican ni acceden a AWS. No se utilizan `pull_request_target` ni artefactos recibidos desde otro workflow no confiable.

El workflow separado `aprovisionar.yml` tiene un plan de lectura y una creación aprobada. Su único evento es `workflow_dispatch`: no se activa por push. La ejecución manual también exige la rama `features/ci-cd`, el actor autorizado, la bandera y los entornos protegidos. Que el archivo esté disponible desde `main` no autoriza ejecutarlo sobre esa rama.

## 3. Seguridad del repositorio público y configuración de GitHub

No registrar un runner self-hosted en EC2 para este repositorio público. Todos los trabajos utilizan `ubuntu-24.04` temporal de GitHub. Un runner con acceso al grupo Docker del manager tendría capacidad administrativa sobre la máquina y sus datos; las etiquetas de un runner no constituyen una barrera frente a código no confiable.

En **Settings > Environments**, crear estos entornos antes de habilitar las banderas:

| Entorno | Uso | Protección necesaria |
| --- | --- | --- |
| `mindset-ec2` | Actualización de aplicaciones. | Required reviewers y Selected branches: exactamente `features/ci-cd`. |
| `mindset-infra-plan` | Consultas del worker y de servicios cloud. | Misma restricción de rama; aprobación para entregar credenciales. |
| `mindset-infra-aplicar` | Creación opcional de worker o configuración cloud. | Required reviewers y restricción exacta de rama. |

Elegir un revisor autorizado y deshabilitar el bypass administrativo de las reglas. Si hay un único responsable, debe poder aprobar expresamente su propia ejecución: no activar `Prevent self-review` en ese caso. Configurar y comprobar estas reglas antes de guardar credenciales o habilitar operaciones. Los YAML no crean por sí mismos revisores ni protecciones.

En **Settings > Actions > General**, permitir las acciones usadas y los permisos mínimos. El token global es de lectura; solo los trabajos de imágenes reciben `packages: write`. No se necesita un PAT para publicar desde Actions. El repositorio, la rama y el actor `AliceThePianist` se comprueban antes de publicar o acceder a AWS; los scripts repiten las comprobaciones relevantes. Proteger la rama y revisar cambios en workflows/scripts antes de aprobar un despliegue.

En **Settings > Secrets and variables > Actions > Variables**, las banderas son variables del repositorio:

| Variable | Valor inicial seguro | Uso posterior autorizado |
| --- | --- | --- |
| `MINDSET_CD_HABILITADO` | Ausente o `false`. | `true` para permitir que una ejecución solicite aprobación de despliegue. |
| `MINDSET_APROVISIONAMIENTO_HABILITADO` | Ausente o `false`. | `true` para ejecutar el plan de infraestructura. |

El modo y la confirmación del aprovisionamiento son inputs del disparo manual, no variables que lo activen por push. Mantener aprovisionamiento deshabilitado durante los despliegues normales y volver a deshabilitarlo después de una creación. Habilitar una bandera no sustituye la aprobación del entorno. Los valores de la tabla son la preparación inicial; este documento no revela ni verifica los valores privados actualmente configurados.

## 4. Credenciales AWS y paquetes Docker

Configurar `AWS_REGION` en las variables de cada entorno. Hay dos alternativas:

- Si el laboratorio permite un rol para GitHub OIDC: variable `AWS_ROLE_ARN` del entorno y relación de confianza limitada a `aud=sts.amazonaws.com` y al `sub=repo:AliceThePianist/Mind-Set-Cloud-Native:environment:NOMBRE_ENTORNO` correspondiente. Como ese `sub` identifica el entorno, su restricción de rama en GitHub es obligatoria. No se crean roles ni proveedores automáticamente.
- Si el laboratorio impide configurar OIDC: dejar `AWS_ROLE_ARN` ausente y guardar **las tres credenciales temporales** en los secretos del entorno: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`. Renovarlas al expirar la sesión. No copiar las credenciales de una EC2 ni publicarlas en comandos, informes o archivos versionados.

Permisos que debe permitir la identidad ya autorizada por el laboratorio:

| Operación | Acciones EC2 requeridas |
| --- | --- |
| Acceso temporal al manager | `DescribeInstances`, `AuthorizeSecurityGroupIngress`, `RevokeSecurityGroupIngress`; las dos últimas limitadas al grupo SSH del manager. |
| Plan de worker | `DescribeImages`, `DescribeSubnets`, `DescribeSecurityGroups`, `DescribeInstances`. |
| Crear worker | Las anteriores, `RunInstances`, `CreateTags` y `DescribeInstanceStatus` para esperar sus comprobaciones. |

El worker no recibe un perfil IAM ni permisos de SQS; Citas continúa en el manager con la configuración anterior. No se requiere `iam:PassRole` para esta solicitud. Si el laboratorio rechaza permisos, registrar el bloqueo y solicitar la alternativa autorizada; no abrir SSH a todo Internet ni instalar un runner privilegiado como atajo.

Los paquetes nuevos de GHCR pueden comenzar privados aunque el repositorio sea público. Antes del primer despliegue, el propietario debe revisar en **GitHub > perfil > Packages > cada mindset-ms-* > Package settings > Change visibility** y, si aprueba su publicación, seleccionar **Public** en los cuatro. Esa decisión de visibilidad no se automatiza y puede ser irreversible. Las imágenes solo contienen la aplicación; los Dockerfiles no copian `.env`.

La propuesta usa descarga anónima desde los nodos, sin distribuir un PAT. Comprobarla usando cada referencia del artefacto, desde ambos nodos:

```bash
docker pull ghcr.io/alicethepianist/mindset-ms-diario@sha256:DIGEST_REAL_DEL_RELEASE
```

Si se mantienen privados, este despliegue todavía no está preparado: requeriría diseñar la autenticación del registro en ambos nodos antes de habilitarlo.

## 5. Condiciones para desplegar en EC2

Prerrequisitos:

1. Completar SQS/Lambda y la transición manual Compose a Swarm según las guías anteriores. Deben existir `mindset_postgres` y los cuatro servicios `mindset_ms-*`, activos, con PostgreSQL único en el manager. El pipeline rechaza contenedores Compose MindSet independientes; las tareas Swarm con etiquetas Compose heredadas se distinguen mediante `is-task=false` y no bloquean el despliegue.
2. Mantener `mindset_postgres_data`, etiqueta del manager, red overlay y reglas de cluster de [Docker_Swarm.md](Docker_Swarm.md). Nginx debe conservar sus destinos 8081–8084 y su filtro de operaciones públicas. No abrir esos puertos ni PostgreSQL a Internet.
3. Python 3.9 o superior, Docker, `flock` y SSH en el manager; `ec2-user` debe poder operar Docker. Comprobar los cuatro `/actuator/health`, el acceso saliente a GHCR en ambos nodos y el espacio para imágenes y respaldos.
4. Preparar acceso SSH por una clave elegida por el operador y verificar la clave pública del servidor desde una sesión administrativa confiable. No usar `StrictHostKeyChecking=no` ni aceptar automáticamente una clave obtenida sin verificar.

En el entorno **mindset-ec2**, configurar:

| Tipo | Nombre | Contenido |
| --- | --- | --- |
| Variable | `MANAGER_INSTANCE_ID` | ID real de la EC2 manager en ejecución. |
| Variable | `SSH_SECURITY_GROUP_ID` | Grupo ya asociado al manager donde se permite gestionar una regla SSH temporal. |
| Secreto | `EC2_HOST` | IPv4 pública real del manager, coincidente con AWS. |
| Secreto | `EC2_SSH_PRIVATE_KEY` | Clave privada autorizada para `ec2-user`, con saltos de línea reales. |
| Secreto | `EC2_SSH_KNOWN_HOSTS` | Línea `IPv4 tipo_clave clave_publica` verificada del servidor. |

Obtener la clave pública dentro de una sesión confiable del servidor, por ejemplo `sudo cat /etc/ssh/ssh_host_ed25519_key.pub`; es pública. Formar la entrada `known_hosts` con la IPv4 correcta. La clave **privada** de acceso se carga exclusivamente en el secreto de GitHub.

Después de autorización para desplegar:

1. Configurar las protecciones, variables y secretos anteriores. Mantener la bandera de aprovisionamiento desactivada.
2. Con `MINDSET_CD_HABILITADO=true`, solicitar una ejecución que cumpla la activación explícita definida en `ci.yml`, ya sea por push autorizado o por el input manual de despliegue. Un push ordinario no basta para desplegar.
3. Revisar pruebas, commit y `release.json`. Aprobar únicamente el trabajo esperado en el entorno `mindset-ec2`.
4. El runner consulta AWS para comprobar host/instancia/grupo y abre **solo TCP 22 para su IPv4 /32**. Guarda el identificador de esa regla. El paso `always()` revoca únicamente ese identificador al terminar.
5. SSH con verificación estricta transfiere código y manifiesto públicos a `/home/ec2-user/mindset-releases/COMMIT-RUN-INTENTO`. Un `flock` impide dos actualizaciones simultáneas. La clave privada temporal se elimina del runner al terminar.
6. El manager comprueba salud, descarga y verifica la revisión OCI de las cuatro imágenes antes de actualizar, y crea un `pg_dumpall` privado en `/home/ec2-user/mindset-respaldos`. Si falla ese respaldo no actualiza aplicaciones. No sube SQL como artefacto.
7. Cambia secuencialmente **solo las imágenes y etiquetas de revisión de las cuatro aplicaciones**, preservando variables, réplicas, restricciones, PostgreSQL, volumen, Nginx y configuración SQS. Espera digest y tareas reales de cada servicio, vuelve a comprobar salud y acceso sin JWT=401.

La actualización conserva la política Swarm existente, incluyendo `stop-first`; no promete ausencia de interrupciones. No sincroniza el `.env`, no actualiza la imagen PostgreSQL ni ejecuta DDL/migraciones explícitas. Se conserva `spring.jpa.hibernate.ddl-auto=update`: una versión futura que cambie entidades podría ajustar el esquema al arrancar y requiere revisión antes de desplegar. En esta fase no se cambian entidades ni lógica de negocio. Las modificaciones de infraestructura o variables requieren revisión aparte.

Si se cancela el trabajo, expiran las credenciales o falla la red durante la limpieza, revisar en el grupo SSH cualquier regla con descripción `mindset-ci-RUN` y retirar **solo la creada por esa ejecución**. El paso de limpieza es una medida de recuperación, no una garantía ante toda interrupción.

Si falla un servicio, Swarm puede revertir ese servicio según su política; no existe una transacción global entre los cuatro. El trabajo termina con error ante pausa o rollback y puede haber una versión mixta. Consultar el snapshot privado `COMMIT-RUN-INTENTO-imagenes-anteriores.json`, los estados de actualización y los logs antes de recuperar únicamente las aplicaciones. No restaurar/eliminar bases automáticamente. Reintentar usa un número de intento distinto y conserva el respaldo anterior.

No volver a aplicar inadvertidamente el stack manual con sus etiquetas antiguas después de un despliegue CI: podría reemplazar las imágenes recién desplegadas. Coordinar cualquier cambio futuro del stack con el manifiesto de la versión activa.

## 6. Cómo demostrar una actualización real

Guardar los siguientes resultados **antes y después** del despliegue, desde el manager:

```bash
for servicio in ms-usuarios ms-diario ms-profesionales ms-citas; do
  docker service inspect "mindset_$servicio" \
    --format '{{.Spec.Name}} {{.Spec.TaskTemplate.ContainerSpec.Image}} revision={{index .Spec.Labels "mindset.commit"}}'
  docker service ps "mindset_$servicio" --no-trunc --filter desired-state=running \
    --format '{{.Name}} | {{.Image}} | {{.Node}} | {{.CurrentState}}'
done
for puerto in 8081 8082 8083 8084; do
  curl --fail --silent --show-error "http://127.0.0.1:$puerto/actuator/health"
  printf '\n'
done
```

Conservar el enlace a la ejecución aprobada, su commit, el `release.json`, los digests activos y `DESPLIEGUE_VERIFICADO`. Los contenedores tienen además `org.opencontainers.image.revision`. No imprimir un `docker inspect` completo porque contiene variables privadas.

Para acreditar **que actualizó** debe haber una versión anterior diferente: repetir la demostración con un segundo commit aprobado y contrastar revisión/digest/tareas. No hace falta modificar lógica de negocio para esta fase. Que un workflow o `/health` esté verde no sustituye esa comparación.

Después, repetir el recorrido funcional acordado mediante Nginx/API Gateway con Postman: autenticación, Diario, Profesionales y creación de solicitud en `PENDIENTE`, controles 401/403 y recepción SQS/Lambda/CloudWatch cuando esté habilitada. Los tests del pipeline no acreditan por sí solos las integraciones públicas ni el flujo real AWS.

## 7. Aprovisionamiento cloud mediante pipeline

El texto de IE4, IE5 e IE6 de `EP3_JVY0101_Estudiante.pdf`, páginas 2, 3 y 6, fue proporcionado durante la preparación de esta fase. La [guía de configuración cloud](Aprovisionamiento_cloud_IE5.md) documenta una etapa separada para SQS, DLQ, Lambda, CloudWatch y las integraciones existentes de HTTP API. La ejecución [47235869341](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/47235869341) finalizó correctamente. Esta evidencia de configuración no equivale a crear toda la infraestructura ni acredita que el worker existente haya sido creado por pipeline.

El workflow de esta sección crea **un worker EC2 nuevo**, únicamente cuando haga falta y exista autorización. No reemplaza el manager ni crea redes, grupos, bases, API Gateway o colas.

Antes de autorizarlo, confirmar que realmente falta ese worker. Si ya existe un segundo nodo creado manualmente, acordar cómo demostrar el criterio sin crear instancias adicionales innecesarias. No etiquetar retrospectivamente una instancia manual y afirmar que fue creada por el pipeline.

En **mindset-infra-plan** y **mindset-infra-aplicar**, configurar AWS y las mismas variables:

| Variable | Valor elegido desde la consola AWS |
| --- | --- |
| `WORKER_PROVISION_ID` | Identificador estable de esta solicitud, por ejemplo `ep3-worker-01`; no cambiarlo para reintentar. |
| `WORKER_AMI_ID` | AMI oficial Amazon Linux 2023 x86_64 disponible en la región. |
| `WORKER_SUBNET_ID` | Subnet pública de la VPC del cluster, con salida necesaria para instalar Docker y descargar imágenes. |
| `WORKER_SECURITY_GROUP_IDS` | IDs de grupos existentes, separados por coma sin espacios, con reglas privadas de Swarm y SSH administrativo según la guía. |
| `WORKER_KEY_NAME` | Nombre de un par de claves existente; conservar su privada fuera de Git. |
| `WORKER_INSTANCE_TYPE` | `t3.medium` por defecto o `t3.large`, según cuota y recursos autorizados. |

No se selecciona una AMI por un ID fijo de otra región. El script valida origen Amazon, AL2023 x86_64 y VPC común de subnet/grupos; el operador debe verificar ruta pública y compatibilidad con la red del manager. El plan no prueba permisos `RunInstances`, cuotas ni toda la conectividad.

Secuencia autorizada:

1. Preparar revisores, variables, credenciales y grupos existentes. Dejar CD desactivado durante la creación.
2. Habilitar solamente aprovisionamiento y solicitar manualmente `aprovisionar.yml` con `modo=plan` desde la rama autorizada. Revisar `PLAN_VALIDADO`; no crea recursos.
3. Solo si falta el worker y existe autorización, utilizar los inputs manuales `modo=aplicar` y `confirmacion=APROVISIONAR_WORKER_MINDSET`, y aprobar **mindset-infra-aplicar** después de revisar el plan. La creación también requiere `WORKER_EXISTENTE_ID` vacío y `PERMITIR_NUEVO_WORKER=true`. No ejecutar este procedimiento para duplicar el worker del despliegue final.
4. La solicitud limita la creación a **una instancia**, usa `ClientToken` estable y etiquetas `Project=MindSet`, `Role=swarm-worker`, `ProvisionId=...`. Una instancia ya identificada y en un estado permitido se informa como existente: no se crea ni actualiza; ese caso tampoco acredita una nueva creación. Estados ambiguos o terminados bloquean otro recurso con la misma identificación.
5. Se crea un disco raíz nuevo cifrado de 20 GiB que se conserva al terminar la instancia y se habilita protección contra terminación. No modifica discos/volúmenes anteriores. `user-data` instala Docker/Python e inicia Docker; no contiene secretos, token Swarm ni lógica de negocio.
6. El trabajo registra ID real y espera comprobaciones EC2. Si falla después de solicitar la instancia, inspeccionar ese ID antes de reintentar; no hay borrado automático. La idempotencia evita crear otra solo por repetir la ejecución.
7. Comprobar manualmente `sudo cloud-init status --wait`, `docker version` y unir el nodo con el procedimiento privado de [Docker_Swarm.md](Docker_Swarm.md). Las comprobaciones EC2 no garantizan finalización de `cloud-init` ni que el worker esté `Ready` en Swarm. Conservar como evidencia el run que realmente creó el ID y la instancia etiquetada en AWS.
8. Deshabilitar la bandera al terminar. Los inputs de creación corresponden solo a esa ejecución manual. No se ejecutan terminaciones ni eliminaciones desde este pipeline.

## Referencias oficiales

- [Seguridad de GitHub Actions y runners](https://docs.github.com/en/actions/reference/security/secure-use).
- [Entornos y protección de despliegues](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments).
- [Disparadores de workflows](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow).
- [Visibilidad y acceso de paquetes](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility).
- [AWS CLI RunInstances](https://docs.aws.amazon.com/cli/latest/reference/ec2/run-instances.html) y [user-data EC2](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/user-data.html).
