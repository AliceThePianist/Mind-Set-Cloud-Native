# Informe de implementación y verificación — CI/CD EP3

Fecha: 30 de noviembre de 2026. Rama `features/ci-cd`, creada desde `features/swarm` / `13ed6c1`, con árbol limpio al comienzo. Repositorio público `AliceThePianist/Mind-Set-Cloud-Native`.

## Resultado

GitHub Actions compiló y probó los cuatro microservicios y publicó cuatro imágenes versionadas en GHCR. La ejecución final de código [46496196283](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/46496196283) terminó **success**, para el commit **`f4d636ea3d357a0b117274bd476f620c51574d31`**, entre 16:31:43 y 16:33:55, hora de Santiago: **2 min 12 s** de extremo a extremo en esa ejecución.

No se ejecutó un despliegue ni una operación de configuración/aprovisionamiento en AWS. Las tres banderas habilitadoras se comprobaron ausentes antes de publicar código. El trabajo de despliegue quedó `skipped`; los workflows de worker y configuración cloud también quedaron `skipped`, no aprobados como operaciones reales.

El código está preparado para una activación posterior autorizada. Todavía no hay evidencia completa de IE4/IE5/IE6 en cloud. No se inició la evaluación posterior a EP3.

## Implementación

| Archivos | Cambio |
| --- | --- |
| `.github/workflows/ci.yml` | Matriz Java 21/PostgreSQL 17, Python, actionlint, cuatro imágenes, manifiesto por digest y despliegue condicionado. |
| `.github/workflows/aprovisionar.yml` | Plan de worker y creación explícitamente aprobada, deshabilitados por defecto. |
| `.github/workflows/configurar-cloud.yml` | Plan/configuración de recursos cloud reales mediante AWS CLI, con entorno protegido y confirmación propia. |
| `MindSet/scripts/ci_cd.py` | Valida manifiestos y revisiones; actualización de aplicaciones de un Swarm existente, respaldo privado y comprobación de tareas/digests/salud. |
| `MindSet/scripts/desplegar-ci.sh` | Transferencia SSH con clave de servidor verificada, bloqueo de concurrencia y material privado temporal. |
| `MindSet/scripts/pipeline_aws.py` | Acceso SSH limitado al runner, cierre por ID de regla y worker idempotente; errores AWS sin volcar contenido privado. |
| `MindSet/scripts/cloud_existente.py` | Reutiliza o crea recursos expresamente autorizados; configura SQS/DLQ, código/trigger Lambda, logs e integraciones HTTP existentes. |
| `MindSet/infra/worker-user-data.sh` | Preparación básica de una EC2 worker nueva, sin token Swarm ni credenciales. |
| `MindSet/infra/cloud.example.json` | Plantilla de configuración sin IDs reales ni secretos; exige completar las nueve rutas reales de AWS. |
| `MindSet/scripts/tests/test_ci_cd.py`, `test_cloud_existente.py` | 43 pruebas nuevas de contratos, errores, permisos y preservación de recursos, con AWS simulado. |
| `PublicacionTransaccionalTest.java` de Citas | Aísla su configuración de prueba mediante `@TestConfiguration` para que no contamine el contexto completo. |
| Guías CI/CD e IE5, este informe y `README.md` | Operación, configuración segura, evidencia, límites y continuidad. |

No se modificaron clases Java de producción, reglas, estados, JWT, relaciones JPA, contratos REST, Dockerfiles, Compose, stack Swarm, SQL de inicialización ni handler Lambda de negocio. No se cambió el `.env`. Los valores de contraseña/JWT visibles en CI son fixtures ficticios de prueba, no los del proyecto ni de EC2.

## Compilaciones y pruebas

Se ejecutó `mvnw verify` en los cuatro proyectos con Java 21 y PostgreSQL 17 de prueba. Los contextos Spring que estaban pendientes en fases anteriores ahora se ejecutaron, además de las pruebas unitarias.

| Servicio | Compilación local | Java local y GitHub Actions | Fallos / errores / omitidas |
| --- | --- | --- | --- |
| Usuarios | BUILD SUCCESS | 9 | 0 / 0 / 0 |
| Diario | BUILD SUCCESS | 3 | 0 / 0 / 0 |
| Profesionales | BUILD SUCCESS | 17 | 0 / 0 / 0 |
| Citas | BUILD SUCCESS | 29 | 0 / 0 / 0 |
| **Total** | **4 aprobadas** | **58** | **0 / 0 / 0** |

Los XML JUnit de Actions se descargaron y contrastaron con los resultados locales. El PostgreSQL de las pruebas locales fue un contenedor adicional aislado, con cuatro bases vacías y valores ficticios, publicado solo en loopback y puerto aleatorio. Se detuvo al terminar, conservando su volumen; las cinco aplicaciones/base de MindSet permanecieron saludables y los contenedores ajenos no se modificaron.

Python, tanto local como en el trabajo real de Actions:

- Lambda: **8** pruebas existentes.
- Swarm: **15** pruebas existentes.
- CI/CD y worker: **25** nuevas.
- Configuración cloud IE5: **18** nuevas.
- **Total Python: 66 aprobadas**, sin dependencias nuevas.

Se verificaron, entre otros, rechazo de PR/ramas/actores no autorizados; manifiestos incompletos, tags mutables y registros ajenos; rollback o tareas con imagen anterior sin falso éxito; PostgreSQL único; regla SSH `/32` y limpieza de su ID; worker sin duplicación; plan sin mutaciones; permisos denegados sin creación alternativa; reutilización de colas/función; retención de mensajes sin reducción; trigger nuevo desactivado por defecto; protección de rutas internas y paquete Lambda limitado al handler.

Actionlint 1.7.12 aprobó los tres workflows. Se comprobó SHA-256 de la herramienta y `bash -n` de ambos scripts Bash; no se ejecutaron esos scripts contra EC2. `git diff --check` quedó limpio en el resultado final. Los tests AWS son simulaciones, no prueban IAM, cuotas, conectividad ni consumo real.

## Imágenes y resultados reales de Actions

Las cuatro imágenes usan la etiqueta `sha-f4d636ea3d357a0b117274bd476f620c51574d31`, plataforma Linux AMD64 y revisión OCI del mismo commit. El artefacto `release-f4d636ea3d357a0b117274bd476f620c51574d31` contiene los digests siguientes:

| Imagen GHCR (`ghcr.io/alicethepianist/`) | Digest `sha256:` |
| --- | --- |
| `mindset-ms-usuarios` | `6201b22b539d45393f24aa1d586dea1c33944142e88981161e50c9043b2eb551` |
| `mindset-ms-diario` | `810c0556ea3928b067481b91d34aac68b3725c567a4a8a62dc914bec3a47d86d` |
| `mindset-ms-profesionales` | `c0b6853906ef4491bcf8cb50135a684dd7ee0bc70c0672d4ba55f69f0644dfde` |
| `mindset-ms-citas` | `6c161d64413f9ff127c07ee4e7a28cffa7a9b300250f98929380eda213d03665` |

| Ejecución / trabajo | Resultado verificado |
| --- | --- |
| [CI inicial 46494144801](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/46494144801), `8ec96cd` | success: 58 Java, 48 Python, cuatro imágenes y manifiesto; deploy omitido. |
| [CI final 46496196283](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/46496196283), `f4d636e` | success: 58 Java, 66 Python, cuatro imágenes y manifiesto; deploy omitido. |
| [Worker 46496195923](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/46496195923) | skipped, bandera ausente. No creó una instancia. |
| [Servicios cloud 46496196962](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/46496196962) | skipped, bandera ausente. No ejecutó siquiera el plan contra AWS. |

Son **10 trabajos exitosos y un despliegue omitido** en el CI final. El registro inicial mantiene otra versión identificada por su propio commit. La documentación posterior no dispara otra compilación porque los workflows ignoran cambios exclusivamente Markdown; las imágenes corresponden al SHA de código indicado, no a un commit posterior de documentación.

No se cambió la visibilidad de los paquetes automáticamente. Antes de descargar anónimamente desde los nodos, el propietario debe comprobar y, si lo aprueba, establecer visibilidad pública de los cuatro paquetes; ser público el repositorio no basta.

## Rúbrica y metodología

Se incorporaron los extractos exactos de IE4, IE5 e IE6 que compartió el usuario durante el trabajo. No se relejeron grabaciones ni el PDF completo en esta fase. Se conserva la metodología acordada: archivos YAML en `.github/workflows`, etapas explícitas de build/test/publicación/despliegue, AWS CLI y scripts sencillos, con evidencia por ejecución/commit. No se agregaron Terraform, CloudFormation, Kubernetes, Eureka ni un nuevo microservicio.

| Indicador | Evidencia disponible | Lo que todavía falta acreditar |
| --- | --- | --- |
| IE4 | Build y tests reales, cuatro imágenes publicadas; despliegue implementado y protegido. | Ejecutar el despliegue autorizado sobre Swarm en AWS y comprobar los cuatro servicios. |
| IE5, 10% | Etapas separadas preparadas y documentadas para EC2 y servicios de mensajería/API, con 43 tests nuevos de salvaguardas. | Permisos IAM efectivos, aplicación real y flujo integrado. PostgreSQL, roles/red, Nginx y activación del productor conservan preparación manual; no se declara cobertura máxima. |
| IE6 | Push y ejecución automática reales de build/test/publicación. | Mostrar un run con deploy real, comparar revisión anterior/nueva y demostrar acceso funcional público en AWS. |

La denegación previa de `apigateway:PUT` fue informada por el usuario. La preparación no la rodea: la actualización de integración usa PATCH, cuyo permiso tampoco se presume. Con `gateway.configurar=false` se conserva validación; si se deniega escritura debe registrarse esa limitación. No se otorgan nuevos permisos IAM desde el pipeline.

## Commits y publicación

Todos se realizaron en `features/ci-cd`, publicados a `origin/features/ci-cd`:

1. `d1c4f32` — compilar, probar y publicar los cuatro microservicios.
2. `5fa88ec` — preparar despliegue Swarm con acceso y verificación controlados.
3. `8ec96cd` — preparar aprovisionamiento aprobado de worker EC2.
4. `603951f` — configurar SQS/Lambda/Gateway conservando recursos existentes.
5. `f4d636e` — separar plan y configuración cloud aprobada para IE5.
6. Commit posterior de documentación — guías de operación, resultados y pendientes de AWS.

No se hicieron merges ni cambios en `main`, `develop`, ramas previas o EC2. No se publicaron `.env`, credenciales, grabaciones, transcripciones, JAR, ZIP, SQL ni logs. Los artefactos de pruebas/versión permanecen en Actions y en una carpeta de evidencias fuera del repositorio.

## Pasos pendientes en AWS, por orden

1. Terminar las verificaciones de API Gateway, SQS/Lambda y la activación manual de Swarm de dos nodos, manteniendo Nginx y PostgreSQL protegidos. Elegir si el worker faltante se creará mediante el pipeline para aportar evidencia de IE5; no crear otro innecesariamente.
2. Configurar entornos protegidos, revisores, rama permitida y variables/secretos según [GitHub_Actions_CI_CD.md](GitHub_Actions_CI_CD.md). Mantener las tres banderas apagadas hasta autorizar cada operación.
3. Completar el JSON con IDs y las nueve rutas reales; revisar IAM y ejecutar primero el plan autorizado de [IE5](Aprovisionamiento_cloud_IE5.md). Aplicar solo lo autorizado y verificar estado efectivo, entrega SQS/CloudWatch e integración. No basta el mensaje de solicitud de configuración.
4. Comprobar visibilidad GHCR/descarga desde ambos nodos, clave del servidor SSH, acceso administrativo y espacio para respaldos. El pipeline de despliegue exige un Swarm operativo; no automatiza la transición inicial de Compose.
5. Autorizar un despliegue concreto, aprobar su entorno y conservar `DESPLIEGUE_VERIFICADO`, release y digests reales. Repetir con otro commit aprobado para demostrar que cambió la revisión activa.
6. Ejecutar flujo público por Postman/API Gateway con los cuatro servicios, 401/403, solicitud `PENDIENTE` y correlación de evento en CloudWatch. Revisar limpieza de la regla SSH temporal y continuidad de datos.

Las imágenes se publicaron y los tests pasaron. El despliegue real y la demostración completa de EP3 siguen pendientes de esas autorizaciones y verificaciones.
