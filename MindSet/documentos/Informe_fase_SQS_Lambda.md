# Informe de implementación — SQS, Lambda y CloudWatch

Fecha: 30 de noviembre de 2026. Rama: `features/sqs-lambda`, creada desde `features/docker` en `3e353c8`, con árbol limpio al inicio. No se modificaron `main`, `develop` ni la instancia EC2.

## Resultado

Se incorporó un productor real del SDK AWS en Citas y una Lambda Python lista para desplegar manualmente. La publicación está deshabilitada por defecto y se activa mediante variables de entorno. La construcción y las pruebas locales terminaron correctamente; la publicación y el consumo con recursos reales de AWS siguen pendientes de configuración y verificación del operador.

Flujo preparado:

`POST solicitud → commit PostgreSQL → SendMessage SQS → Lambda → CloudWatch Logs`.

El POST mantiene su contrato, HTTP 201 y estado `PENDIENTE`. Lambda registra `EVENTO_RECIBIDO`; no confirma, rechaza, completa ni reserva citas. No se modificó el procesamiento de reservas, su idempotencia, los permisos JWT ni la protección de endpoints internos. No se habilitó el adaptador REST provisional.

## Cambios de código y configuración

| Archivo | Cambio |
| --- | --- |
| `microservicios/ms-citas/pom.xml` | BOM AWS SDK 2.59.13, módulos SQS y URLConnection; sin Spring Cloud AWS. |
| `.../event/SolicitudCitaCreada.java` | Contrato versión 1, eventoId estable, solicitudId, tipo y fecha de creación. |
| `.../service/SolicitudCitaService.java` | Publicación de evento interno después de persistir la solicitud. |
| `.../service/SolicitudCitaSqsPublisher.java` | Envío real después del commit, correlación de IDs y registro de fallos sin cambiar el resultado persistido. |
| `.../config/SqsConfig.java` | Cliente condicional, región/cola obligatorias al activar y timeouts; cadena de credenciales del SDK. |
| `.../resources/application.properties` | Bandera, región y URL desde variables de entorno. |
| `compose.yaml` | Variables SQS y credenciales temporales opcionales solo para Citas; IMDSv1 deshabilitado. |
| `.env.example` | Nuevos nombres de variables con valores vacíos; SQS inicialmente deshabilitado. |
| `aws/lambda/citas_eventos/lambda_function.py` | Consumidor sin dependencias externas, validación de contrato, logs de IDs y respuesta parcial por lote. |
| `aws/lambda/citas_eventos/evento-sqs-ejemplo.json` | Evento completo para Lambda Test y pruebas locales. |
| `.gitignore` de la raíz | Exclusión de cachés Python y carpeta local `.aws`. |
| `README.md`, `documentos/Docker_local.md` | Estado actualizado y enlace a esta integración opcional. |
| `documentos/SQS_Lambda_CloudWatch.md` | Guía exacta de consola, IAM, credenciales, actualización EC2, pruebas, diagnóstico y recuperación. |

Los nombres Java abreviados corresponden a `microservicios/ms-citas/src/main/java/com/mindset/citas/`. No se introdujeron migraciones ni nuevas tablas/columnas. No se modificó el `.env` local ni se imprimieron sus valores.

## Compilación y pruebas ejecutadas

Se utilizó Java 21 y el Maven Wrapper de cada servicio con `-B -ntp '-Dtest=*Test' package`.

| Servicio | Pruebas Java | Fallos / errores / omitidas en la selección | Empaquetado |
| --- | ---: | --- | --- |
| Usuarios | 8 | 0 / 0 / 0 | Correcto |
| Diario | 2 | 0 / 0 / 0 | Correcto |
| Profesionales | 16 | 0 / 0 / 0 | Correcto |
| Citas | 28 | 0 / 0 / 0 | Correcto |
| **Total** | **54** | **0 / 0 / 0** | **Cuatro JAR generados** |

El total anterior de 38 aumenta en 16 casos Java. Incluye pruebas unitarias, contextos ligeros de configuración, transacciones Spring sin base y una prueba del SDK contra un servidor HTTP efímero en `127.0.0.1`. No se presenta todo ese conjunto como integración real con PostgreSQL o AWS. Los cuatro `*ApplicationTests` de contexto completo quedaron fuera de la selección, según el alcance previo.

Las pruebas nuevas comprueban:

- Crear conserva `PENDIENTE` y una solicitud activa; emite el evento con el ID persistido.
- Datos inválidos, conflicto por solicitud activa y fallo de persistencia no emiten otro evento.
- No hay envío antes del commit y un rollback no envía mensajes.
- Un fallo del SDK después del commit no propaga un error ni cambia la cita.
- El contrato serializado contiene solamente los cinco campos acordados.
- SQS deshabilitado no crea cliente; activado exige región/cola y rechaza FIFO.
- El publicador se integra con la autoconfiguración Jackson real de Spring Boot 4.1.1.
- El SDK real envía `SendMessage` a HTTP loopback y lee su acuse, sin credenciales o recursos AWS reales.

Tras fortalecer las dos clases de configuración/transporte, se reejecutaron sus seis casos y pasaron. No se repitió innecesariamente el resto, que no cambió.

Python: `python -B -m unittest discover -s MindSet/aws/lambda/citas_eventos -p 'test_*.py' -v`, **8 pruebas aprobadas** con Python 3.14, sin instalar paquetes. Incluyen contrato inválido, fallo parcial de un lote, campos desconocidos que no se imprimen, reentrega, ausencia de messageId/Records y origen incorrecto. La guía propone Python 3.14 para Lambda.

## Docker y documentación

- `docker compose config --quiet`: correcto.
- Validación con SQS activado y parámetros ficticios: correcta, sin efectuar envíos.
- Inspección de configuración en memoria: credenciales AWS solo en Citas; modo local inicialmente deshabilitado. No se imprimió la configuración resuelta ni secretos.
- `docker compose build ms-citas`: imagen `mindset/ms-citas:local` construida correctamente, con JDK/JRE 21 y el nuevo SDK.
- Usuario final de la imagen: `10001:10001`.
- ID de imagen inspeccionado: `sha256:525ca30201b47ab46b08b0347b47d18c065bca55811983f05954becaf38803c1`.
- El motor local estaba detenido: se inició Docker Desktop y el build se ejecutó con Docker Engine local 29.9.3. Esto no cambia ni acredita el motor de EC2.
- La construcción Docker omite pruebas por diseño del Dockerfile; las pruebas anteriores se ejecutaron por separado con Maven.
- Se verificó con Bash `-n` la sintaxis de los seis bloques Bash de la guía. No se ejecutaron esos comandos de despliegue ni de pruebas reales AWS.

No se recrearon los contenedores de aplicación ni PostgreSQL para esta fase; tampoco se borraron datos, volúmenes o recursos ajenos. No se volvió a ejecutar el recorrido funcional completo contra contenedores locales con la imagen nueva. Su funcionamiento previo en EC2 es el confirmado por el usuario, no una nueva comprobación remota de esta tarea.

## Commits

Commits de implementación y verificación:

1. `f7199f1` — `feat(citas): publicar eventos SQS despues del commit`.
2. `5ddd75e` — `feat(lambda): registrar eventos de citas desde SQS`.
3. `41062ab` — `test(sqs): verificar Jackson de Boot y acuse HTTP del SDK`.

El commit de cierre agrega Compose, variables de ejemplo, exclusiones y documentación, incluido este informe. Su identificador se consulta en `git log --oneline features/docker..features/sqs-lambda`. El estado del push se informa al entregar la fase, después de comprobar el remoto; este archivo no presupone un push exitoso.

## Límite de entrega y recuperación

Se eligió publicación después del commit para evitar eventos de solicitudes revertidas. No se agregó un outbox ni un sistema de reenvío persistente: si el proceso cae en la ventana entre commit y envío, o el envío falla definitivamente, el evento puede faltar aunque exista la solicitud. La guía documenta recuperación manual desde SQS con el mismo `eventoId`; no debe repetirse el POST ni alterar el estado de la cita.

Los mensajes estándar pueden duplicarse. La Lambda solo registra y permite logs repetidos; no introduce duplicación de reservas ni promete recepción exactamente una vez. La DLQ y `ReportBatchItemFailures` cubren fallos del consumidor, no mensajes que el productor nunca logró enviar.

## Continuación manual y verificaciones AWS pendientes

Seguir `SQS_Lambda_CloudWatch.md` en este orden:

1. Crear cola estándar y DLQ en la región elegida, sin acceso público; guardar URL/ARN.
2. Verificar permiso `SendMessage` del productor, credenciales o rol de instancia y acceso IMDSv2 desde Docker cuando corresponda.
3. Preparar rol Lambda permitido, con recepción/borrado/atributos SQS y logs. No asumir que `LabRole` exista ni crear administradores por una denegación IAM.
4. Crear Lambda Python, desplegar el handler y configurar SQS con respuestas parciales.
5. Incorporar esta rama en EC2 preservando cualquier ajuste local; agregar las variables sin sustituir `.env` y reconstruir/recrear únicamente Citas.
6. Crear una solicitud nueva por el endpoint existente, primero localmente y después mediante las rutas de Gateway ya configuradas.
7. Comparar `eventoId`, `solicitudId` y `mensajeSqsId` entre productor y CloudWatch. Verificar que la cita siga `PENDIENTE`.
8. Comprobar reintentos y DLQ reales con mensajes de prueba aislados cuando se realice esa verificación.

No se accedió a la cuenta AWS, no se modificó EC2/Nginx/Gateway y no se creó ningún recurso remoto. No se implementaron Swarm, CI/CD, notificaciones ni un nuevo mecanismo de confirmación de citas. La fase posterior de evaluación/examen sigue esperando su planificación expresa.
