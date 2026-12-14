# MindSet — SQS, Lambda y CloudWatch

Esta fase agrega `ms-citas → SQS estándar → Lambda Python → CloudWatch Logs`. Se conserva Java 21, Spring Boot 4.1.1, PostgreSQL 17 y Compose. La Lambda registra la recepción del evento; no reserva horarios, confirma citas, consulta bases ni envía correos. El POST conserva HTTP 201 y estado `PENDIENTE`.

La implementación se incorporó en `features/sqs-lambda`, desde `features/docker` / `3e353c8`, y se conserva en la versión funcional `94313b5`. El [estado final del EFT](Estado_final_EFT.md) describe su integración con API Gateway, Nginx, Swarm y CI/CD. Los pasos siguientes sirven como procedimiento de configuración y verificación; no se repitieron en el cierre documental.

## 1. Contrato y publicación

Después de persistir una solicitud, `SolicitudCitaService` publica un evento interno inmutable. `SolicitudCitaSqsPublisher` lo envía a SQS mediante `@TransactionalEventListener(AFTER_COMMIT)`. Si PostgreSQL revierte, no se envía nada. El envío HTTP a SQS es síncrono después del commit; el consumo por Lambda es asíncrono. No se agrega un hilo, scheduler o microservicio de mensajería.

Se utiliza AWS SDK for Java **2.59.13**, módulos `sqs` y `url-connection-client`, alineados con el BOM oficial. No requiere Spring Cloud AWS. Jackson 3 de Spring Boot serializa el evento. El cliente tiene límites de conexión, lectura, intento y llamada de 2, 3, 4 y 10 segundos, respectivamente; el SDK gestiona sus reintentos dentro de esos límites. La resolución de credenciales también depende de los proveedores del SDK.

Cuerpo del mensaje, sin envolverlo en `Records`:

```json
{
  "version": 1,
  "eventoId": "cita-solicitada-31",
  "tipo": "SOLICITUD_CITA_CREADA",
  "solicitudId": 31,
  "ocurridoEn": "2026-11-30T12:00:00Z"
}
```

`eventoId` es estable para la solicitud dentro de este entorno y su base conservada. `ocurridoEn` corresponde a `creadaEn`. Cada ambiente debe utilizar su propia cola. No se envían correo, JWT, clave interna, comentario emocional, ID de estudiante ni preferencias horarias.

El productor registra `SQS_PUBLICADO` con `eventoId`, `solicitudId` y `mensajeSqsId`. Lambda registra los mismos identificadores y `resultado=EVENTO_RECIBIDO`. Ese resultado es observabilidad: no es el estado de la cita.

### Fallos y límites de esta versión

- Si SQS falla después del commit, la solicitud permanece guardada y `PENDIENTE`; el cliente conserva HTTP 201 y se registra `SQS_PUBLICACION_FALLIDA`. No se devuelve un error que invite a repetir un POST ya persistido.
- No hay una transacción distribuida, outbox ni reenvío persistente automático. Una caída entre el commit y el envío, un apagado o un error definitivo puede dejar una solicitud sin evento. La recuperación manual se explica en la sección 8. Esta es una limitación explícita del alcance sencillo, no una garantía de entrega sin pérdida.
- Activar SQS no publica retrospectivamente las solicitudes anteriores. Repetir el POST de una cuenta con solicitud activa continúa devolviendo 409.
- SQS estándar y los reintentos pueden duplicar mensajes. Lambda puede repetir un log; no tiene efectos de negocio que duplicar. No promete recepción exactamente una vez. La reserva idempotente existente no se modifica ni se ejecuta desde Python.

## 2. Variables y credenciales

Solo `ms-citas` recibe las variables AWS desde Compose:

| Variable | Valor inicial | Uso |
| --- | --- | --- |
| `SQS_HABILITADO` | `false` | Permite desarrollo sin AWS. |
| `AWS_REGION` | vacío | Región de la cola y Lambda. |
| `SQS_QUEUE_URL` | vacío | URL de la cola origen; no es su ARN. |
| `AWS_ACCESS_KEY_ID` | vacío | Solo para la alternativa de credenciales temporales. |
| `AWS_SECRET_ACCESS_KEY` | vacío | Solo para la alternativa de credenciales temporales. |
| `AWS_SESSION_TOKEN` | vacío | Necesario junto a las dos anteriores en el laboratorio. |
| `AWS_EC2_METADATA_V1_DISABLED` | `true` en Compose | Impide recurrir a IMDSv1; IMDSv2 permanece disponible. |

Con `false` no se crea el cliente SQS ni se requieren región, cola o credenciales. Con `true`, región y URL son obligatorias y una cola `.fifo` se rechaza porque este contrato utiliza una cola estándar. Una configuración incompleta debe fallar al arrancar, no aparentar que publica.

El SDK utiliza su cadena predeterminada. En EC2 se prefiere un **rol de instancia** con permiso de envío a esa cola. No se incluyen claves en código, Dockerfile, argumentos de build ni imágenes. No hay que montar `~/.aws` dentro del contenedor.

Fuera de Docker, las credenciales deben estar en el entorno real del proceso o en un proveedor admitido por el SDK. Que Spring importe `.env` como propiedades no convierte sus entradas de credenciales en variables de entorno para el SDK; Compose sí las transmite explícitamente.

Si el laboratorio solamente ofrece credenciales temporales, introducir los tres valores en el `.env` ignorado, directamente en el servidor, con un editor privado. No pegarlos como comandos ni imprimir el archivo. Renovarlos al vencer la sesión y recrear únicamente Citas. Credenciales de entorno presentes y vencidas tienen prioridad sobre el rol de instancia: vaciar esas tres variables si se vuelve al rol. No generar claves IAM permanentes para resolverlo.

Con rol de instancia y red bridge de Docker, comprobar manualmente que IMDSv2 sea accesible desde el contenedor. Un límite de saltos de metadatos de 1 puede impedirlo; si la política permite ajustarlo, conservar tokens obligatorios y utilizar límite 2. No desactivar IMDSv2 ni cambiar a red host. Esta guía no realiza ese ajuste y no debe asumirse que esté autorizado por el laboratorio.

## 3. Crear las colas desde la consola SQS

Usar la misma cuenta y región previstas para Lambda y el productor. Los nombres siguientes son propuestos; guardar URL y ARN reales en las notas privadas del despliegue.

1. Abrir **Amazon SQS → Queues / Colas → Create queue / Crear cola**.
2. Crear primero una cola **Standard**, nombre `mindset-citas-eventos-dlq`, retención **14 días**, cifrado **SSE-SQS** y política básica de acceso del propietario. No hacerla pública.
3. Crear otra cola **Standard**, nombre `mindset-citas-eventos`.
4. Configurar visibilidad **180 segundos**, retención **4 días**, retraso **0 segundos** y espera de recepción **20 segundos**.
5. Mantener cifrado **SSE-SQS**; no elegir una clave KMS personalizada para este ejercicio.
6. En **Dead-letter queue / Cola de mensajes fallidos**, habilitar la DLQ anterior y establecer **Maximum receives / Recepciones máximas = 5**. En la DLQ, limitar la política de redrive a la cola origen cuando la consola permita seleccionarla.
7. Crear y copiar la **URL** para `SQS_QUEUE_URL` y el **ARN** para las políticas IAM.

La DLQ recoge mensajes que el consumidor no logra aceptar después de varios intentos; no recupera mensajes que el productor nunca llegó a enviar. No purgar ni eliminar colas para diagnosticar problemas.

## 4. Permisos separados para productor y consumidor

Los marcadores `REGION` y `CUENTA` deben sustituirse por los valores reales. Los ejemplos no se aplican automáticamente.

### Productor en EC2

El rol de instancia debe permitir únicamente el envío a la cola origen para esta función:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": "sqs:SendMessage",
    "Resource": "arn:aws:sqs:REGION:CUENTA:mindset-citas-eventos"
  }]
}
```

No necesita permiso para recibir/borrar mensajes, invocar Lambda ni escribir directamente en CloudWatch. Los logs del productor continúan en Docker; en esta fase no se instala un agente CloudWatch en EC2.

### Rol de ejecución de Lambda

Debe confiar en `lambda.amazonaws.com` y permitir recibir/borrar mensajes y consultar atributos de la cola origen:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"],
    "Resource": "arn:aws:sqs:REGION:CUENTA:mindset-citas-eventos"
  }]
}
```

Para logs, puede adjuntarse `AWSLambdaBasicExecutionRole`. Si se permiten políticas propias, limitar escritura de logs al grupo `/aws/lambda/mindset-citas-eventos`; permitir `logs:CreateLogGroup` si el grupo no existe y `logs:CreateLogStream`/`logs:PutLogEvents` sobre sus streams. La política administrada `AWSLambdaSQSQueueExecutionRole` reúne permisos de SQS y logs, aunque su alcance es más amplio que la política limitada anterior.

En un laboratorio con `iam:CreateRole` denegado, elegir un rol existente permitido que ya tenga los permisos y confianza necesarios. `LabRole` es un ejemplo del profesor, no una garantía sobre nuestra cuenta. Seleccionar un rol puede requerir `iam:PassRole`; modificar políticas también puede estar restringido. Si falta un permiso, registrar acción y recurso y gestionar ese permiso con el responsable del laboratorio. No crear roles administradores ni hacer públicas las colas como solución.

El usuario de la consola también necesita crear/configurar colas, funciones y event source mappings. El rol de instancia de EC2 y el rol de ejecución de Lambda son responsabilidades distintas.

## 5. Crear Lambda y conectar SQS

1. Abrir **Lambda → Functions / Funciones → Create function**.
2. Elegir creación desde cero, nombre `mindset-citas-eventos`, **Python 3.14**, arquitectura **x86_64**. El código solo usa biblioteca estándar y también es compatible con Python 3.12/3.13 si el laboratorio ofrece esas versiones.
3. En permisos, seleccionar el rol de ejecución permitido de la sección anterior. No necesita variables de credenciales, acceso a PostgreSQL, VPC, URL pública ni un disparador API Gateway.
4. Sustituir el contenido de `lambda_function.py` por `aws/lambda/citas_eventos/lambda_function.py` del repositorio. Handler: **`lambda_function.lambda_handler`**. Pulsar **Deploy**.
5. En **Configuration → General configuration**, establecer **128 MB** y **timeout 15 segundos**. Mantener el almacenamiento temporal por defecto.
6. En configuración de logs, utilizar formato de aplicación **Text** para que los JSON que emite el código se vean sin un envoltorio JSON adicional. Comprobar nivel INFO si la consola ofrece filtro de nivel.
7. Opcionalmente probar el handler con el contenido completo de `evento-sqs-ejemplo.json` mediante **Test**. Debe devolver `{"batchItemFailures":[]}` y registrar el evento. Esto solo prueba una invocación manual, no el enlace con SQS.
8. Abrir **Add trigger / Agregar desencadenador → SQS** y seleccionar el ARN de `mindset-citas-eventos`.
9. Usar lote **10**, ventana de lote **0 segundos**, polling normal y sin filtros. No activar provisioned mode. Activar **Report batch item failures / Informar errores de elementos de lote**, correspondiente a `ReportBatchItemFailures`; revisar también **Configuration → Triggers → Edit** si la opción aparece allí.
10. Habilitar el desencadenador y esperar estado **Enabled**, sin error de permisos. La visibilidad de 180 segundos supera seis veces el timeout de 15 segundos.
11. En **Monitor → View CloudWatch logs**, comprobar el grupo `/aws/lambda/mindset-citas-eventos`. Establecer retención de **7 días** para esta demostración si hay permiso.

La respuesta parcial es necesaria: cuando un mensaje es inválido, el código devuelve su `messageId` en `batchItemFailures`, y los válidos no deben reintentarse por ese fallo. Si no se activa la opción, Lambda puede interpretar una respuesta normal como éxito de todo el lote. Un retorno parcial puede dejar la métrica de invocación sin errores; revisar logs `EVENTO_INVALIDO` y la DLQ además de esa métrica.

Para una prueba manual desde **SQS → Send and receive messages → Send message**, pegar solamente el JSON de la sección 1, sin `Records`. Para **Lambda → Test**, utilizar el archivo completo con `Records`. No pulsar **Poll for messages** durante la comprobación normal: compite temporalmente con el consumidor.

## 6. Incorporar el avance en EC2 manualmente

Estos comandos son instrucciones para el operador; no se han ejecutado contra EC2. Antes de cambiar de rama, revisar cambios locales de Compose/Nginx. Si `git status` no está limpio, conservar y revisar ese trabajo; no usar reset, clean, checkout forzado ni sobreescribir archivos. La configuración Nginx externa al repositorio no debe sustituirse.

Desde la raíz del clon:

```bash
git status --short --branch
git fetch origin
git switch --track origin/features/sqs-lambda
# Si la rama local ya existe: git switch features/sqs-lambda
git pull --ff-only
cd MindSet
```

Con un editor privado, agregar/modificar solamente estas entradas del `.env` existente; reemplazar región, cuenta y URL por los valores reales:

```dotenv
SQS_HABILITADO=true
AWS_REGION=REGION_REAL
SQS_QUEUE_URL=https://sqs.REGION_REAL.amazonaws.com/CUENTA_REAL/mindset-citas-eventos
```

Con rol EC2, dejar vacías las tres variables de credenciales temporales. Conservar contraseña PostgreSQL, JWT, clave interna y las demás configuraciones. No copiar `.env.example` encima del archivo existente.

```bash
chmod 600 .env
git check-ignore --quiet .env
docker compose config --quiet
docker compose build ms-citas
docker compose up -d --no-build --no-deps --wait --wait-timeout 240 ms-citas
docker compose ps
curl --fail --silent --show-error http://127.0.0.1:8084/actuator/health
```

Solo se reconstruye/recrea Citas. No reiniciar PostgreSQL, borrar el volumen ni reconstruir los otros servicios. `restart` por sí solo no incorpora variables nuevas. No ejecutar `docker compose config` sin `--quiet` al compartir salidas: expone variables resueltas.

AWS SQS usa salida HTTPS/443; no requiere abrir un puerto entrante nuevo en EC2. Nginx y las nueve rutas públicas de Gateway no necesitan cambios para este evento. El POST existente produce el mensaje.

## 7. Comprobación real del flujo y evidencias

Con cola, rol y trigger listos, ejecutar desde `MindSet/` en EC2. Crea un estudiante ficticio nuevo para evitar el 409 por una solicitud anterior. Las contraseñas/JWT solo se conservan en memoria del subshell. No habilita el adaptador de procesamiento.

```bash
(
set +x
set -euo pipefail
usuarios="${BASE_USUARIOS:-http://127.0.0.1:8081}"
citas="${BASE_CITAS:-http://127.0.0.1:8084}"
marca="$(date -u +%Y%m%d%H%M%S)-$(openssl rand -hex 4)"
correo="sqs-${marca}@example.test"
clave="$(openssl rand -hex 24)"
credenciales=$(printf '{"correo":"%s","contrasena":"%s"}' "$correo" "$clave")

printf '%s' "$credenciales" |
  curl --fail-with-body --silent --show-error \
    -H 'Content-Type: application/json' --data-binary @- \
    "$usuarios/api/usuarios/registro" | python3 -m json.tool

token=$(printf '%s' "$credenciales" |
  curl --fail-with-body --silent --show-error \
    -H 'Content-Type: application/json' --data-binary @- \
    "$usuarios/api/usuarios/login" |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')

desde=$(date -u -d '+2 days' +%Y-%m-%dT%H:%M:%SZ)
hasta=$(date -u -d '+2 days +1 hour' +%Y-%m-%dT%H:%M:%SZ)
solicitud=$(printf '{"desde":"%s","hasta":"%s"}' "$desde" "$hasta" |
  curl --fail-with-body --silent --show-error \
    -H "Authorization: Bearer $token" -H 'Content-Type: application/json' \
    --data-binary @- "$citas/api/citas/solicitudes")

printf '%s' "$solicitud" | python3 -m json.tool
id=$(printf '%s' "$solicitud" |
  python3 -c 'import json,sys; s=json.load(sys.stdin); assert s["estado"] == "PENDIENTE"; print(s["id"])')
curl --fail-with-body --silent --show-error \
  -H "Authorization: Bearer $token" \
  "$citas/api/citas/solicitudes/$id" | python3 -m json.tool
printf '\nBuscar eventoId=cita-solicitada-%s en productor y Lambda.\n' "$id"
)

docker compose logs --since 10m ms-citas | grep 'SQS_'
```

Para repetir a través de las rutas ya creadas en API Gateway, antes del bloque definir `BASE_USUARIOS` y `BASE_CITAS` con la misma base HTTPS `https://ID_API.execute-api.REGION.amazonaws.com`, sin `/api/...`. No utilizar valores de ejemplo sin sustituirlos.

Guardar evidencia de:

1. Solicitud creada y consultada con estado `PENDIENTE`.
2. Log del productor `SQS_PUBLICADO` con su `eventoId` y `mensajeSqsId` reales.
3. CloudWatch → grupo de Lambda → stream reciente, buscar el mismo `cita-solicitada-ID`. Comparar **también** `mensajeSqsId` con el productor.
4. Invocación Lambda y JSON `EVENTO_RECIBIDO` sin datos personales. Ver la cola vacía por sí sola no acredita consumo.
5. Consulta posterior de la misma solicitud: sigue `PENDIENTE`, sin reserva/confirmación creada por esta Lambda.

Para probar fallos de formato sin alterar el servicio, usar **Lambda → Test** con una copia del evento de ejemplo y un `body` inválido. La respuesta debe señalar el ID fallido. Eso no prueba reentrega ni redrive real. La comprobación de reintentos/DLQ requiere un mensaje de prueba inválido enviado a SQS, esperar los intentos y observarlo en la DLQ; no mezclar ese ejercicio con datos reales.

## 8. Diagnóstico y recuperación manual

| Resultado | Revisar |
| --- | --- |
| No hay log SQS | Bandera, contenedor actualizado y solicitud realmente nueva; no se emiten eventos retroactivos. |
| Citas no arranca al activar | Región/URL obligatorias y cola estándar. |
| `SQS_PUBLICACION_FALLIDA` / `SdkClientException` | Cadena de credenciales, vencimiento, IMDSv2 en Docker y salida HTTPS/DNS. |
| `SQS_PUBLICACION_FALLIDA` / `SqsException` | Permiso `SendMessage`, URL, región y política de la cola; revisar identidad/permisos sin imprimir secretos. |
| SQS tiene mensajes, Lambda no recibe | Trigger Enabled, región, confianza y permisos del rol de Lambda. |
| `EVENTO_INVALIDO` | Cuerpo JSON, versión/tipo/campos y respuesta parcial activada. |
| Función invoca, no aparecen logs | Permisos CloudWatch, grupo/stream correcto, nivel INFO y despliegue del código. |
| Cita sigue `PENDIENTE` tras recibir | Es el comportamiento esperado de esta fase. |

Si el envío falló, no repetir el POST ni modificar el estado de la cita. Consultar la solicitud propia existente con su JWT y construir un cuerpo de recuperación con su **mismo ID y creadaEn**, por ejemplo desde el JSON obtenido:

```bash
# solicitud debe contener la respuesta GET de la solicitud existente.
printf '%s' "$solicitud" | python3 -c '
import json,sys
s=json.load(sys.stdin)
print(json.dumps({"version":1,"eventoId":"cita-solicitada-"+str(s["id"]),
 "tipo":"SOLICITUD_CITA_CREADA","solicitudId":s["id"],"ocurridoEn":s["creadaEn"]}))'
```

Enviar ese cuerpo desde la consola SQS una vez corregido el permiso o la conectividad y dejar constancia de la recuperación. Si el envío original tuvo un resultado incierto, puede aparecer más de un log con el mismo `eventoId`, con distintos `mensajeSqsId`. Esto no duplica reservas porque el consumidor solo registra. La recuperación no sustituye un outbox para una futura necesidad de entrega durable.

Para volver al funcionamiento sin AWS: cambiar solo `SQS_HABILITADO=false` en el `.env` y recrear Citas con el comando de la sección 6. No borrar solicitudes, colas, logs o datos para hacerlo.

## 9. Pruebas locales y verificaciones pendientes

Desde cada carpeta Maven, con Java 21:

```bash
./mvnw -B -ntp '-Dtest=*Test' package
```

El patrón excluye los cuatro `*ApplicationTests` que requieren contexto completo y bases. Desde la raíz del repositorio:

```bash
python3 -B -m unittest discover -s MindSet/aws/lambda/citas_eventos -p 'test_*.py' -v
```

Las pruebas nuevas cubren contrato, publicación después del commit, rollback sin envío, fallo SQS sin cambiar estado, solicitud activa sin un evento adicional, configuración habilitada/deshabilitada, SDK real contra HTTP loopback, mensajes válidos/inválidos, fallos parciales y reentrega sin efectos de negocio. Usan mocks/servidor local, no una cola real.

Las pruebas de esta sección no acreditan permisos IAM, publicación SQS real, event source mapping, logs CloudWatch ni una entrega a DLQ real. El [estado final del EFT](Estado_final_EFT.md) distingue las comprobaciones posteriores de AWS de esas pruebas de preparación. Para repetir una verificación funcional, seguir el procedimiento de esta guía con autorización. El informe histórico de implementación se conserva en `Informe_fase_SQS_Lambda.md`.

## Referencias oficiales

- [SDK Java v2 y BOM Maven](https://docs.aws.amazon.com/sdk-for-java/latest/developer-guide/setup-project-maven.html).
- [Cadena predeterminada de credenciales](https://docs.aws.amazon.com/sdk-for-java/latest/developer-guide/credentials-chain.html).
- [Timeouts del SDK](https://docs.aws.amazon.com/sdk-for-java/latest/developer-guide/timeouts.html).
- [IMDSv2 y límite de saltos en contenedores](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configuring-instance-metadata-options.html).
- [Configuración del origen SQS de Lambda](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html).
- [Respuestas parciales por lote](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html).
- [Entrega al menos una vez](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues-at-least-once-delivery.html).
- [Python y logs de Lambda](https://docs.aws.amazon.com/lambda/latest/dg/lambda-python.html).
