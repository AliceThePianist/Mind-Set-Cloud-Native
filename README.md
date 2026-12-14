# MindSet Cloud Native

Proyecto de **Java: Diseño y Construcción de Soluciones Nativas en Nube (JVY0101)**. MindSet permite a estudiantes registrar su estado emocional y solicitar atención profesional. Incluye cuentas, perfiles profesionales, disponibilidad y solicitudes de cita; no realiza diagnósticos médicos.

La versión funcional desplegada y evaluada es el commit [`94313b5`](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/commit/94313b5198b74ddff6addfb92c3692bc2cbcc2b1). El [estado final del EFT](MindSet/documentos/Estado_final_EFT.md) reúne la topología, las verificaciones y las limitaciones de esa implementación.

## Funcionalidades y microservicios

- Registro, inicio de sesión y cuentas con roles ESTUDIANTE, PROFESIONAL y ADMINISTRADOR.
- Diario emocional con CRUD de registros propios, un registro por día, historial y resumen de los últimos siete días.
- Alta de profesionales por administrador, perfiles públicos activos y gestión de horarios.
- Solicitudes de cita, consulta de estado e historial. Java incluye reserva atómica e idempotente y procesamiento de estados; su ejecución automática desde Lambda está pendiente.
- Publicación de eventos al crear solicitudes; consumo y registro de identificadores en Lambda/CloudWatch.

| Microservicio | Puerto interno | Responsabilidad | Base lógica |
| --- | ---: | --- | --- |
| `ms-usuarios` | 8081 | Cuentas, credenciales BCrypt, roles y JWT. | `usuarios_db` |
| `ms-diario` | 8082 | Registros emocionales propios, historial y resumen semanal. | `diario_emocional_db` |
| `ms-profesionales` | 8083 | Perfiles, disponibilidad y reservas de horarios. | `profesionales_db` |
| `ms-citas` | 8084 | Solicitudes, estados, historial y productor SQS. | `solicitudes_cita_db` |

Las cuatro bases son independientes a nivel lógico y residen en **un servidor PostgreSQL 17**. Cada servicio accede únicamente a sus datos. Se utilizan Java 21, Spring Boot 4.1.1, Maven Wrapper, Spring Security/JWT, Spring Data JPA y arquitectura por capas; Lambda está escrita en Python.

## Arquitectura implementada

![Arquitectura final de MindSet para el EFT](MindSet/anexos/arquitectura-mindset-eft.png)

[Diagrama editable Draw.io](MindSet/anexos/arquitectura-mindset-eft.drawio).

El acceso público sigue `Postman → API Gateway HTTP API → Nginx → microservicios`. AWS utiliza dos instancias EC2 Amazon Linux 2023, un Manager y un Worker Docker Swarm. Hay **cinco servicios y seis réplicas**: Usuarios, Profesionales, Citas y PostgreSQL con una cada uno; Diario con dos, distribuidas entre ambos nodos. La red interna es overlay y PostgreSQL conserva el volumen `mindset_postgres_data` en el Manager.

API Gateway incorpora `X-MindSet-Gateway` mediante overwrite en sus nueve integraciones. Nginx valida el valor compartido antes de redirigir al backend. Esta protección del origen complementa JWT, roles y propietario: **no equivale a una integración privada VPC Link ni a TLS de extremo a extremo**. El tramo Gateway–Nginx utiliza HTTP. El valor de la cabecera no se publica.

**REST interno:** Profesionales consulta Usuarios para validar la vigencia de una cuenta profesional. Citas dispone del cliente de reserva de Profesionales y de un procesador Java optativo, protegido por contrato interno; crear una solicitud pública no ejecuta ese procesador.

**Mensajería:** tras confirmar la transacción de una solicitud `PENDIENTE`, Citas envía `SolicitudCitaCreada` a SQS. Lambda consume, valida y registra identificadores en CloudWatch Logs; los fallos repetidos pueden derivarse a la DLQ. Consumir el mensaje no reserva un horario ni confirma la cita.

El [diagrama inicial EP1](MindSet/anexos/arquitectura-mindset.png) y su [editable](MindSet/anexos/arquitectura-mindset.drawio) se conservan como evidencia histórica. Su propuesta con ECS/Fargate, RDS, Cloud Map, SES, Secrets Manager y Circuit Breaker no representa componentes implementados.

## Ejecución local

Desde `MindSet/`, con Docker en modo Linux y PowerShell 7, preparar la configuración según la [guía Docker Compose](MindSet/documentos/Docker_local.md). Si existe `.env`, conservar su contraseña PostgreSQL y sus claves; para un entorno nuevo, partir de `.env.example` y completar los valores localmente.

```powershell
.\scripts\preparar-entorno-docker.ps1
docker compose config --quiet
docker compose --parallel 2 build
docker compose up -d --no-build --wait --wait-timeout 240
docker compose ps
```

Compose ejecuta las cuatro aplicaciones y PostgreSQL en una red bridge: APIs en `127.0.0.1:8081–8084` y PostgreSQL en `127.0.0.1:5433` por defecto. Las cuatro aplicaciones comparten `JWT_SECRET`; Usuarios, Profesionales y Citas comparten `INTERNAL_API_KEY`. Mantener `SQS_HABILITADO=false` para pruebas locales sin AWS. Para detener conservando datos, usar `docker compose stop`; no eliminar el volumen.

## Swarm y CI/CD

[`swarm.yaml`](MindSet/swarm.yaml) define el despliegue distribuido; la [guía Docker Swarm](MindSet/documentos/Docker_Swarm.md) documenta nodos, red, volumen y escalamiento. El estado final de AWS conserva dos réplicas de Diario, aunque el valor predeterminado de la plantilla sea uno.

GitHub Actions compila y prueba Java/Python, construye cuatro imágenes versionadas en GHCR y permite desplegarlas por digest en un Swarm existente con autorización. La ejecución [`47406450442`](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/47406450442) terminó con **once trabajos aprobados, incluido el despliegue real** del commit funcional. La ejecución de configuración cloud [`47235869341`](https://github.com/AliceThePianist/Mind-Set-Cloud-Native/actions/runs/47235869341) se conserva como evidencia separada. Los workflows limitan las operaciones cloud a `features/ci-cd` y requieren sus condiciones de autorización; publicar imágenes y desplegar son etapas distintas.

## Verificaciones y límites

Se conservan resultados de **58 pruebas Java aprobadas**: Usuarios 9, Diario 3, Profesionales 17 y Citas 29. Incluyen contextos Spring; la comprobación local posterior del 11 de diciembre de 2026 utilizó PostgreSQL aislado. El cierre documental no repitió esas pruebas.

Las [pruebas de carga de Diario](MindSet/anexos/pruebas-carga/README.md) registran 1.200 peticiones medidas y cero errores mediante API Gateway, con concurrencias 5 y 20. Las muestras con una y dos réplicas se tomaron con varias horas de diferencia y **no mostraron mejora de rendimiento** al aumentar las réplicas. No constituyen una prueba de 50 usuarios concurrentes.

Permanecen pendientes la asignación automática completa desde Lambda y las notificaciones por correo. No hay outbox para recuperar automáticamente publicaciones fallidas, ni alta disponibilidad de PostgreSQL o del Manager. La comprobación externa completa de los puertos del origen también sigue pendiente. El [estado final](MindSet/documentos/Estado_final_EFT.md) distingue estos límites de los controles 200/401/403 ya comprobados.

## Guías técnicas

- [Contratos REST y desarrollo local](MindSet/documentos/Desarrollo_local.md) y [administrador de desarrollo](MindSet/documentos/Administrador_desarrollo.md).
- [Docker Compose](MindSet/documentos/Docker_local.md) y [Docker Swarm](MindSet/documentos/Docker_Swarm.md).
- [SQS, Lambda y CloudWatch](MindSet/documentos/SQS_Lambda_CloudWatch.md).
- [GitHub Actions y despliegue](MindSet/documentos/GitHub_Actions_CI_CD.md) y [configuración cloud](MindSet/documentos/Aprovisionamiento_cloud_IE5.md).
- Informes históricos: [backend](MindSet/documentos/Cierre_backend.md), [SQS/Lambda](MindSet/documentos/Informe_fase_SQS_Lambda.md), [Swarm](MindSet/documentos/Informe_fase_Swarm.md) y [CI/CD](MindSet/documentos/Informe_fase_CI_CD.md). Describen lo verificado al cerrar cada fase; el estado vigente se reúne en el documento EFT.

## Autor

**Alexis Carrasco Salgado** · GitHub: [AliceThePianist](https://github.com/AliceThePianist).
