# MindSet Cloud Native

Proyecto semestral desarrollado para la asignatura **Java: Diseño y Construcción de Soluciones Nativas en Nube (JVY0101)**.

## Descripción

MindSet es una plataforma pensada para estudiantes que necesitan registrar su estado emocional y solicitar una cita con un profesional. Los profesionales pueden administrar su disponibilidad y revisar las citas que les han sido asignadas.

Esta versión corresponde a una adaptación simplificada de una idea trabajada anteriormente. El alcance se redujo para que el proyecto pueda ser desarrollado de forma individual durante el semestre.

## Funcionalidades principales

- Registro e inicio de sesión de usuarios.
- Administración de roles de estudiante, profesional y administrador.
- Registro diario de un estado emocional y un comentario opcional.
- Consulta del historial emocional y del promedio de los últimos siete días.
- Registro de profesionales por parte del administrador.
- Administración de la disponibilidad de cada profesional.
- Solicitud y asignación de citas.
- Consulta del estado y del historial de las solicitudes.
- Envío de una confirmación cuando la solicitud es procesada.

La plataforma no realiza diagnósticos médicos ni utiliza inteligencia artificial para interpretar el estado emocional del estudiante.

## Microservicios

El sistema se divide en cuatro microservicios:

1. **Autenticación y Usuarios:** administra cuentas, credenciales, roles y autenticación mediante JWT.
2. **Diario Emocional:** registra los estados emocionales, comentarios, historial y promedio semanal.
3. **Profesionales y Disponibilidad:** administra los perfiles profesionales, horarios y reserva de horas disponibles.
4. **Solicitudes de Cita:** registra las solicitudes, controla sus estados y conserva su historial.

Cada microservicio administra sus propios datos y no accede directamente a la base de datos de otro servicio.

## Arquitectura propuesta

La aplicación utiliza un API Gateway como punto de entrada. Las operaciones normales se comunican mediante REST/HTTPS y la asignación de citas se procesa de forma asíncrona mediante Amazon SQS y AWS Lambda.

La arquitectura también considera:

- Amazon ECS y AWS Fargate para ejecutar los microservicios.
- Amazon RDS PostgreSQL para la persistencia de datos.
- AWS Cloud Map para el registro y descubrimiento de servicios.
- Circuit Breaker para evitar fallos en cascada.
- Amazon SES para enviar confirmaciones.
- Amazon CloudWatch para registros, métricas y alertas.
- JWT, RBAC, IAM, TLS, BCrypt y Secrets Manager para seguridad.

El diagrama editable y su imagen exportada se encuentran en la carpeta `MindSet/anexos`.

![Diagrama de arquitectura de MindSet](MindSet/anexos/arquitectura-mindset.png)

## Estado del proyecto

Los cuatro microservicios cuentan con implementación REST, persistencia PostgreSQL y protección por roles y propietario. Usuarios permite el alta administrativa de profesionales; Profesionales administra perfiles, horarios y reservas; Citas conserva solicitudes y estados. Diario mantiene el registro personal y el resumen informativo semanal.

La asignación dispone de un adaptador REST local provisional, desactivado por defecto. `features/sqs-lambda` agrega publicación opcional de un evento al crear una solicitud y una Lambda Python que registra su recepción en CloudWatch. Esa recepción conserva `PENDIENTE`: no implementa la asignación asíncrona ni notificaciones. La comprobación contra recursos AWS se realiza manualmente según la guía de la fase.

Consulta la [guía de desarrollo local y contratos](MindSet/documentos/Desarrollo_local.md) para configurar los servicios, conocer los endpoints, las garantías de concurrencia y las verificaciones realizadas. La rama acumulativa de este desarrollo es `features/citas`; no se ha integrado en `main`.

La rama `features/docker` incorpora la ejecución local de los cuatro servicios y PostgreSQL 17 mediante Docker Compose. La [guía de Docker local](MindSet/documentos/Docker_local.md) explica las claves compartidas, salud, persistencia y comprobaciones desde Postman. PostgreSQL se publica por defecto en `127.0.0.1:5433` y las APIs en 8081–8084, sin exposición pública. Se conserva el volumen `mindset_postgres_data`.

La arquitectura propuesta con ECS/Fargate y RDS corresponde al diseño inicial. El objetivo actual de EP3 utiliza EC2 y las integraciones acordadas. El usuario confirmó el despliegue funcional de los cuatro servicios y PostgreSQL en EC2; esa instancia se administra manualmente. La [guía de SQS, Lambda y CloudWatch](MindSet/documentos/SQS_Lambda_CloudWatch.md) documenta contrato, permisos, variables, configuración desde consola y límites de entrega del productor. `features/swarm` incorpora un stack separado, distribución manual de imágenes y una [guía manager/worker con escalamiento de Diario](MindSet/documentos/Docker_Swarm.md), conservando el volumen PostgreSQL del manager. Su activación en AWS sigue pendiente.

`features/ci-cd` agrega [GitHub Actions para pruebas, imágenes y despliegue aprobado](MindSet/documentos/GitHub_Actions_CI_CD.md). Compila los cuatro servicios con Java 21, prueba Python, publica imágenes versionadas en GHCR y prepara actualización por digest de un Swarm existente. Incluye un workflow opcional para aprovisionar un worker EC2 y otro para [configurar servicios cloud según IE5](MindSet/documentos/Aprovisionamiento_cloud_IE5.md), reutilizando SQS, DLQ, Lambda y HTTP API. Las operaciones AWS están desactivadas por defecto y requieren configuración y aprobación; publicar imágenes no acredita un despliegue. No se usa un runner self-hosted en este repositorio público. Los [resultados de la fase CI/CD](MindSet/documentos/Informe_fase_CI_CD.md) distinguen las verificaciones reales de las pendientes.

La [revisión técnica del backend](MindSet/documentos/Cierre_backend.md) detalla RF-01 a RF-19, reglas de negocio y 38 pruebas unitarias aprobadas. El [procedimiento de administrador de desarrollo](MindSet/documentos/Administrador_desarrollo.md) permite preparar una cuenta elegida por el operador, con simulación por defecto y sin credenciales fijas. Profesionales verifica la vigencia de las cuentas mediante un contrato interno de Usuarios; configurar `INTERNAL_API_KEY` en Usuarios, Profesionales y Citas antes de usar ese flujo.

## Autor

**Alexis Carrasco Salgado**  
Usuario de GitHub: **AliceThePianist**
