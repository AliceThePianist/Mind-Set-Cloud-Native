# IE5: plan y configuración de los servicios cloud

Complementa [GitHub_Actions_CI_CD.md](GitHub_Actions_CI_CD.md). La ejecución histórica [47235869341](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/47235869341), del commit `59962ee`, finalizó correctamente. El [estado final del EFT](Estado_final_EFT.md) reúne esta evidencia y el despliegue posterior. Esta guía conserva los requisitos y límites del procedimiento; el cierre documental no repitió operaciones AWS ni cambió las banderas de los workflows.

## Alcance escrito de la evaluación

Fuente: extractos de `EP3_JVY0101_Estudiante.pdf` proporcionados por el usuario, páginas 2, 3 y 6; no se leyó el PDF completo durante esta fase.

- **IE4:** pipeline que automatice build, test y despliegue de microservicios en cloud.
- **IE5 (10%):** etapas específicas para provisión y configuración cloud mediante scripts, comandos o infraestructura como código. El nivel máximo requiere todas las etapas necesarias y su integración/funcionamiento correcto; una automatización básica o parcial corresponde a evidencia limitada.
- **IE6:** iniciar commit/push, observar build/test/deploy y demostrar el microservicio funcional y accesible en la nube.

El usuario indicó que los tres indicadores suman 25% y recordó la flexibilización verbal del profesor por las restricciones del laboratorio. Esta preparación busca automatizar lo posible con GitHub Actions y AWS CLI; no presume una excepción a los criterios escritos ni asigna una calificación.

## Recursos reales y tratamiento

| Recurso | Preparación automatizada | Conservación y límites |
| --- | --- | --- |
| EC2 manager existente | Describe y comprueba ejecución e IPv4 antes de configurar destinos; despliegue por SSH separado. | No lo reemplaza, redimensiona ni reinstala. |
| EC2 worker | Workflow opcional `aprovisionar.yml`, plan y creación aprobada. | Solo si falta; no sustituye un worker manual ni duplica uno identificado. Unión Swarm manual. |
| PostgreSQL 17, cuatro bases | Stack y SQL de inicialización existentes; despliegue conserva el servicio/volumen, respalda y comprueba salud de las cuatro aplicaciones. | No hay nueva instancia/RDS, migraciones, DDL ni cambios de permisos de bases en CI/CD. Preparación inicial/transición siguen la guía Swarm. |
| SQS y DLQ | Busca por los nombres exactos; reutiliza o crea solo si falta y el manifiesto autoriza. Configura visibilidad, espera, cifrado y redrive. | Sin purgar, recibir, borrar ni reenviar mensajes; no reduce retención existente. No sustituye colas FIFO/KMS. |
| Lambda | Busca por nombre; actualiza handler/configuración o crea si falta y se autoriza. Empaqueta únicamente el handler del repositorio. | Conserva rol, variables y red; no crea roles IAM ni confirma citas. |
| Trigger SQS→Lambda | Busca consumidores existentes, rechaza duplicados/consumidores ajenos; configura lote y fallos parciales. | Trigger nuevo apagado por defecto; un trigger activo existente no se desactiva por omitir la activación. |
| CloudWatch Logs | Reutiliza grupo exacto; si falta crea `/aws/lambda/NOMBRE` y establece siete días de retención. | No borra logs ni acorta retención de un grupo existente. Permisos de escritura del rol se verifican en el flujo real. |
| HTTP API Gateway existente | Consulta API, stage, nueve rutas e integraciones; permite actualizar únicamente URIs de integraciones HTTP_PROXY existentes, si se autoriza. | No crea/importa API, rutas, autorizadores, deployments ni stages. Conserva JWT en backend y filtrado Nginx. |
| IAM, red, Nginx y variables del productor | Prerrequisitos documentados; reutilización de roles/grupos y configuración actual. | No crea IAM, cambia Nginx ni publica `.env`. Activación `SQS_HABILITADO`/URL y permisos del productor siguen revisión manual en EC2. |

Se conservan los recursos existentes. Las consultas por sí solas no prueban que se haya aplicado una configuración nueva. El pipeline no aprovisiona toda la infraestructura desde cero: la preparación inicial de EC2, PostgreSQL y la unión Swarm conservan pasos manuales.

## Preparar el manifiesto con valores reales

El archivo `MindSet/infra/cloud.example.json` es una plantilla incompleta, sin IDs reales ni secretos. Copiar su contenido a la variable **de entorno protegido** `MINDSET_CLOUD_CONFIG`, tanto en `mindset-infra-plan` como en `mindset-infra-aplicar`, con idéntico contenido. No es una variable del `.env` de las aplicaciones. Utilizar los entornos, revisores, rama y credenciales descritos en la guía principal.

Completar:

1. ID del manager; nombres exactos de las colas y de la función que ya se crearon, si existen. Un nombre distinto identificaría otro recurso: comprobarlo en consola antes de autorizar creaciones.
2. ARN del rol **existente y permitido** de Lambda en la cuenta actual, con lectura/borrado de mensajes de la cola y escritura de logs. Las credenciales del pipeline, el rol Lambda y el rol EC2 son identidades diferentes.
3. Runtime `python3.14` (o 3.12/3.13 si lo exige el laboratorio), ID HTTP API y nombre de su stage.
4. Las **nueve rutas reales**, copiadas de la consola, con la clave completa, el identificador de su integración actual y el destino previsto en Nginx. No se inventa aquí la lista de rutas de una cuenta que no hemos consultado.

Formato de cada entrada de `gateway.rutas`, ejemplo de estructura que debe sustituirse por datos reales:

```json
{
  "route_key": "POST /api/usuarios/login",
  "integration_id": "ID_REAL",
  "uri": "http://IP_PUBLICA_MANAGER/api/usuarios/login"
}
```

La lista completa debe coincidir con las nueve rutas de AWS. Se rechazan `$default`, rutas fuera de `/api/usuarios`, `/api/diario`, `/api/profesionales`, `/api/citas`, destinos ajenos al manager, puertos ajenos a Nginx y rutas internas. Integraciones compartidas deben repetir un único destino coherente; el script no crea integraciones nuevas ni cambia su asociación con las rutas. Si la configuración manual usa un proxy compartido, conservar la URI y el mapeo correctos revisados para ese proxy; validar su comportamiento antes de autorizar cambios.

Comenzar con todos los booleanos en `false`:

- `sqs.permitir_crear` y `lambda.permitir_crear`: cambiar a `true` únicamente si el plan y la consola confirman que faltan esos recursos y se autoriza su creación. Un `AccessDenied` nunca se trata como ausencia.
- `lambda.activar_consumidor`: `true` solo cuando se autorice consumir los mensajes. No publica mensajes de prueba ni cambia estados de citas. El consumidor conserva el contrato anterior.
- `gateway.configurar`: `false` valida la API sin escribir. `true` solicita modificar únicamente URIs diferentes; requiere que el stage ya tenga `AutoDeploy=true`.

## Configurar y ejecutar después de autorización

Workflow: `.github/workflows/configurar-cloud.yml`. Utiliza runners de GitHub y los mismos entornos protegidos del aprovisionamiento, sin self-hosted.

Variables **del repositorio**, separadas de las del worker y del despliegue:

| Variable | Estado inicial | Aplicación autorizada |
| --- | --- | --- |
| `MINDSET_CLOUD_HABILITADO` | Ausente o `false`. | `true` para permitir el plan. |
| `MINDSET_CLOUD_MODO` | Ausente o `plan`. | `aplicar` para solicitar configuración por push. |
| `MINDSET_CLOUD_CONFIRMACION` | Ausente. | `CONFIGURAR_CLOUD_MINDSET`. |

1. Mantener CD y creación de worker desactivados. Configurar los dos entornos y el manifiesto; en el laboratorio, renovar los tres secretos temporales antes de aprobar.
2. Habilitar solo `MINDSET_CLOUD_HABILITADO`, mantener modo `plan`, realizar push autorizado de código y aprobar `mindset-infra-plan`. El plan ejecuta primero las pruebas de scripts y solo después obtiene credenciales. Consulta EC2/API/colas/función/trigger/logs y muestra ausencias y cantidad de cambios de URI propuestos. **No crea ni modifica recursos**; no valida todos los permisos de escritura.
3. Revisar íntegramente el manifiesto y los booleanos, no solo el resumen numérico del plan. Configurar la misma versión del JSON en ambos entornos. Si hay una configuración especial, error de permisos o discrepancia de rutas, detener esa integración y revisarla; no recrear la API.
4. Después de autorización, establecer modo `aplicar`, confirmación literal y ejecutar otro push de código. Aprobar el plan y luego `mindset-infra-aplicar` para ese commit. Cuando `workflow_dispatch` esté disponible en GitHub, sus inputs admiten los mismos valores. No se hace un merge para habilitar el botón.
5. La aplicación vuelve a consultar el estado actual antes de mutar. Reutiliza recursos identificados. En colas existentes preserva política de acceso y retención si era más larga; configura origen con visibilidad 180 s, espera 20 s, SSE-SQS y DLQ a cinco recepciones. Una DLQ previa distinta requiere revisión, no se reemplaza silenciosamente.
6. El ZIP temporal contiene solo `lambda_function.py`; Lambda usa handler `lambda_function.lambda_handler`, timeout 15 s y 128 MB. Configura `ReportBatchItemFailures`, lote 10 y ventana 0, sin añadir filtros ni polling provisionado. El código se compara mediante SHA-256 y las actualizaciones usan `RevisionId` para detectar cambios concurrentes.
7. La salida final es **`CONFIGURACION_CLOUD_SOLICITADA`**, no una afirmación de integración funcional: comprobar después la convergencia del event source mapping, estado Enabled cuando corresponda y el recorrido real.
8. Deshabilitar `MINDSET_CLOUD_HABILITADO` y retirar modo/confirmación tras la operación. No habilitar simultáneamente las tres automatizaciones para una demostración inicial.

La configuración de varios recursos no es una transacción: un permiso denegado o fallo puede dejar pasos anteriores aplicados. No existe rollback destructivo automático. Revisar lo ya creado/configurado antes de reintentar; los nombres y búsquedas evitan duplicar recursos en una repetición normal. No ejecutar dos configuraciones manual/pipeline simultáneas.

## IAM del laboratorio y denegación de API Gateway

Permisos de lectura del plan: `sts:GetCallerIdentity`, `ec2:DescribeInstances`, `sqs:GetQueueUrl`, `sqs:GetQueueAttributes`, `lambda:GetFunctionConfiguration`, `lambda:ListEventSourceMappings`, `logs:DescribeLogGroups` y `apigateway:GET` sobre la API/stage/rutas/integraciones seleccionados.

Según lo autorizado en el manifiesto, aplicar necesita además `sqs:CreateQueue`, `sqs:TagQueue`, `sqs:SetQueueAttributes`; `lambda:CreateFunction`, `lambda:UpdateFunctionConfiguration`, `lambda:UpdateFunctionCode`, `lambda:CreateEventSourceMapping`, `lambda:UpdateEventSourceMapping`, `lambda:GetFunction`; `logs:CreateLogGroup`, `logs:PutRetentionPolicy`. `GetFunction` se utiliza en los waiters V2 de creación/actualización. Crear Lambda puede requerir `iam:PassRole` limitado al rol de ejecución existente y a `lambda.amazonaws.com`. No se crean políticas ni se eluden denegaciones IAM. [Waiter de creación](https://docs.aws.amazon.com/cli/latest/reference/lambda/wait/function-active-v2.html), [waiter de actualización](https://docs.aws.amazon.com/cli/latest/reference/lambda/wait/function-updated-v2.html).

El laboratorio ya denegó `apigateway:PUT`, según lo informado durante la preparación. **En el cierre documental no se repitieron comprobaciones IAM.** `UpdateIntegration` de HTTP API utiliza PATCH y requiere el permiso correspondiente `apigateway:PATCH`; la denegación de PUT no demuestra que PATCH esté permitido. Para una operación futura, mantener `gateway.configurar=false` hasta revisar la autorización. Si PATCH también es rechazado, conservar la validación de lectura y completar la configuración manual autorizada, documentando la operación pendiente. No se cambia de producto, crea otra API ni intenta importar OpenAPI para rodear la restricción. [Operación HTTP API](https://docs.aws.amazon.com/apigatewayv2/latest/api-reference/apis-apiid-integrations-integrationid.html), [permisos API Gateway V2](https://docs.aws.amazon.com/service-authorization/latest/reference/list_apigatewayv2.html).

El rol de ejecución Lambda necesita los permisos de consumidor/logs de [SQS_Lambda_CloudWatch.md](SQS_Lambda_CloudWatch.md). Crear/configurar el trigger con éxito no acredita que EC2 tenga permiso de enviar. Si el laboratorio bloquea alguno de estos permisos, el pipeline debe fallar e informar la operación/código sin volcar datos privados.

## Evidencia de configuración y verificaciones funcionales

Conservar ejecución/commit aprobados, recursos identificados y sus atributos efectivos. Después verificar publicación real desde Citas, recepción por Lambda y log correlacionado por `eventoId`, retención/visibilidad/redrive y trigger sin errores. La solicitud debe continuar `PENDIENTE`. El caso DLQ debe demostrarse de forma controlada si lo solicita la evaluación, sin purgar datos existentes. API Gateway requiere flujo externo funcional y controles 401/403, además de que las integraciones apunten a Nginx.

Las pruebas automatizadas de preparación utilizan respuestas AWS simuladas; no se confunden con la ejecución real de configuración enlazada al inicio. El despliegue posterior corresponde a la ejecución CI/CD registrada en [Estado_final_EFT.md](Estado_final_EFT.md). Un workflow correcto no acredita por sí solo todos los permisos, una creación completa de infraestructura ni cada prueba de entrega/DLQ; esas comprobaciones deben conservar evidencia propia.

Referencias adicionales: [configurar SQS con Lambda](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html), [respuestas parciales de lotes](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html), [crear función y paquete](https://docs.aws.amazon.com/cli/latest/reference/lambda/create-function.html).
