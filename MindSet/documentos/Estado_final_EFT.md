# Estado final de MindSet — Examen Final Transversal

Estado documentado al **13 de diciembre de 2026**. La versión funcional evaluada y desplegada es [`94313b5198b74ddff6addfb92c3692bc2cbcc2b1`](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/commit/94313b5198b74ddff6addfb92c3692bc2cbcc2b1). El cierre documental conserva su código, contratos y configuración ejecutable.

La topología y los resultados funcionales AWS siguientes corresponden a las comprobaciones previas del operador. Durante este cierre se consultaron Git y los metadatos de ejecuciones históricas de GitHub Actions, y se revisaron evidencias locales; no se accedió a AWS ni se ejecutaron nuevamente pruebas funcionales, de carga o Maven.

## Despliegue AWS

Dos instancias EC2 Amazon Linux 2023 forman un clúster Docker Swarm: un Manager y un Worker. La configuración final tiene cinco servicios y seis réplicas:

| Servicio | Réplicas | Ubicación |
| --- | ---: | --- |
| `mindset_ms-usuarios` | 1 | Manager |
| `mindset_ms-diario` | 2 | Una en Manager y una en Worker |
| `mindset_ms-profesionales` | 1 | Manager |
| `mindset_ms-citas` | 1 | Manager |
| `mindset_postgres` | 1 | Manager con el volumen de datos |

La red `mindset_backend` es overlay. El DNS de Swarm resuelve las dependencias internas y el routing mesh permite mantener el destino de Nginx para Diario mientras sus tareas están distribuidas. `max_replicas_per_node: 1` separa las dos tareas de Diario. Nginx se ejecuta en el host Manager; no es un sexto servicio del stack.

PostgreSQL 17 es **un servidor**, con cuatro bases de datos lógicas:

- `usuarios_db`.
- `diario_emocional_db`.
- `profesionales_db`.
- `solicitudes_cita_db`.

Cada aplicación utiliza únicamente su base. La persistencia se conserva en `mindset_postgres_data`, un volumen local del Manager. No hay cuatro instancias PostgreSQL ni réplica de la base en el Worker. El stack no publica un puerto PostgreSQL.

El [diagrama EFT](../anexos/arquitectura-mindset-eft.png) y su [editable Draw.io](../anexos/arquitectura-mindset-eft.drawio) representan esta distribución. Los archivos `arquitectura-mindset.png` y `.drawio` son el diseño histórico de EP1; sus componentes propuestos no acreditan implementación de ECS, Fargate, RDS, Cloud Map, SES, Secrets Manager o Circuit Breaker.

## Entrada pública y protección del origen

El recorrido público es `cliente HTTPS → API Gateway HTTP API → HTTP → Nginx → microservicios`. Las nueve integraciones de API Gateway establecen la cabecera `X-MindSet-Gateway` mediante **overwrite**. Nginx verifica el valor compartido antes de redirigir la petición; una cabecera ausente o con valor distinto recibe HTTP 403. El valor privado no se incorpora a documentación, diagramas, evidencias ni al repositorio.

Esta protección del origen no sustituye JWT: los microservicios verifican autenticación, roles y propietario. Tampoco equivale a una integración privada VPC Link, a aislamiento mediante red privada o a cifrado TLS de extremo a extremo. El enlace entre Gateway y Nginx utiliza HTTP.

| Comprobación previa | Resultado |
| --- | --- |
| Endpoint protegido mediante API Gateway con JWT válido | HTTP 200 |
| Endpoint protegido mediante API Gateway sin JWT | HTTP 401 |
| Acceso directo al origen sin la cabecera privada | HTTP 403 |
| Prueba anterior de acceso directo sin la cabecera, aun con JWT válido | HTTP 403 |

Las pruebas comunicadas desde el Manager confirman el filtro de Nginx y la continuidad de JWT. **No acreditan una revisión externa completa de todos los puertos**: esa comprobación adicional permanece pendiente. Los puertos de aplicación publicados por Swarm requieren las restricciones de acceso de la infraestructura; la cabecera de Nginx por sí sola no protege un acceso que evite el proxy.

## REST interno y solicitudes de cita

- Profesionales consulta `GET /interno/usuarios/{id}/profesional-vigente` de Usuarios antes de publicar o gestionar perfiles profesionales.
- El cliente Java de Citas dispone de `POST /interno/reservas/{solicitudId}` en Profesionales. Los servicios comparten `INTERNAL_API_KEY`; no se publica su valor ni se exponen estos contratos como rutas públicas de Gateway.
- El procesamiento Java conserva la reserva transaccional/idempotente y las transiciones de estado. Su adaptador interno es optativo y está desactivado por defecto. La creación pública de una solicitud no llama automáticamente a ese procesamiento.

## SQS, DLQ, Lambda y CloudWatch

Citas guarda la solicitud como `PENDIENTE` y publica `SolicitudCitaCreada` después del commit mediante AWS SDK Java v2. El envío a SQS se realiza desde Citas; el consumo posterior es asíncrono. El contrato incluye versión, tipo, `eventoId`, `solicitudId` y `ocurridoEn`, sin comentarios emocionales ni credenciales.

Lambda Python valida los registros y escribe identificadores en CloudWatch Logs. Devuelve fallos parciales para que SQS pueda reintentar; la DLQ recibe mensajes que superan la política de redrive configurada. La existencia de la DLQ no demuestra por sí sola una prueba controlada de entrega fallida.

La Lambda **no reserva horarios, no llama al procesamiento Java y no confirma citas**. Recibir o registrar un evento no modifica `PENDIENTE`. La asignación automática completa y el correo de confirmación siguen pendientes.

Si publicar en SQS falla después del commit, el productor registra `SQS_PUBLICACION_FALLIDA` y conserva la solicitud y HTTP 201. No existe outbox ni recuperación persistente automática: puede requerirse una recuperación manual. Se admiten reentregas y logs duplicados; no se promete entrega exactamente una vez.

## CI/CD y evidencias históricas

| Ejecución | Versión y alcance comprobados |
| --- | --- |
| [47406450442](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/47406450442) | Commit `94313b5`, once trabajos aprobados: cuatro Java, uno Python/validaciones, cuatro imágenes, manifiesto y despliegue real en Swarm EC2. |
| [47235869341](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/47235869341) | Commit `59962ee687ae0e25964760a22a908448ee47ee40`, con los trabajos de plan y aplicación de configuración cloud finalizados correctamente. Es una ejecución distinta del despliegue de aplicaciones. |

El despliegue descarga imágenes GHCR por digest, comprueba la revisión y conserva réplicas, entorno y volumen PostgreSQL. La configuración cloud utiliza recursos existentes y operaciones autorizadas por manifiesto; no demuestra creación de toda la infraestructura desde cero ni creación del Worker por pipeline. La unión inicial del clúster y parte de la configuración fueron manuales.

Los tres workflows conservan sus condiciones originales:

- `ci.yml`: push solo a `features/ci-cd`; pull requests para pruebas; disparo manual condicionado. Publicación y despliegue limitados por rama, repositorio y actor; despliegue sujeto además a activación explícita y entorno protegido.
- `configurar-cloud.yml`: push solo a `features/ci-cd` y disparo manual, con condiciones adicionales para consultar y aplicar; no basta un push documental ordinario.
- `aprovisionar.yml`: exclusivamente `workflow_dispatch`, con validaciones y autorización para crear un Worker solo cuando corresponda.

No hay filtros `paths-ignore` en los eventos push de CI y configuración cloud. Un cambio Markdown en la rama autorizada puede iniciar CI; `features/cierre-eft`, `develop` y `main` no coinciden con esos filtros de rama. Los pull requests pueden ejecutar pruebas, aunque sean documentales. No se ejecutaron workflows ni se modificaron sus banderas, secretos o aprobaciones durante el cierre.

### Pruebas Java y verificación local posterior

El informe histórico de [CI/CD](Informe_fase_CI_CD.md) registra 58 pruebas Java aprobadas. Las evidencias locales posteriores del **11 de diciembre de 2026**, sobre `94313b5`, corroboran:

| Microservicio | Maven `verify` y JAR | Pruebas | Fallos / errores / omitidas |
| --- | --- | ---: | --- |
| Usuarios | Correctos | 9 | 0 / 0 / 0 |
| Diario | Correctos | 3 | 0 / 0 / 0 |
| Profesionales | Correctos | 17 | 0 / 0 / 0 |
| Citas | Correctos | 29 | 0 / 0 / 0 |
| **Total** | **Cuatro JAR generados** | **58** | **0 / 0 / 0** |

La ejecución local utilizó Java 21 y cuatro bases de prueba en PostgreSQL aislado, e incluyó los cuatro contextos Spring. También dejó evidencia de cinco contenedores saludables, cuatro health `UP` y 17 peticiones HTTP locales con 29 verificaciones mediante un ejecutor local de la colección Postman; no fue una ejecución de Postman Desktop ni Newman. Los logs originales se conservan fuera del repositorio. En este cierre únicamente se revisaron esos resultados; no se volvieron a ejecutar Maven ni las pruebas.

Las [mediciones de carga del 12 de diciembre](../anexos/pruebas-carga/README.md) corresponden a API Gateway/AWS y son distintas del ensayo local de la herramienta del día anterior.

## Limitaciones y pendientes

- Asignación automática completa de citas mediante Lambda y notificaciones por correo sin implementar.
- Publicación SQS sin outbox ni recuperación automática durable de envíos fallidos.
- PostgreSQL y Manager únicos, sin garantía de alta disponibilidad ni quorum redundante.
- Comunicación HTTP entre API Gateway y Nginx; cabecera compartida sin aislamiento privado ni TLS de extremo a extremo.
- Revisión externa completa de puertos pendiente; los resultados del filtro de origen no sustituyen esa revisión.
- Sin mejora de rendimiento observada al pasar a dos réplicas bajo las cargas ensayadas; máximo medido de 20 peticiones concurrentes, sin acreditación de 50 usuarios concurrentes.

Las guías operativas conservan los procedimientos de cada fase. Los informes fechados reflejan sus comprobaciones originales y se mantienen como historial; este documento reúne el estado posterior del EFT.
