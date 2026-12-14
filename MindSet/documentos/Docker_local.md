# MindSet — Docker Compose local

Esta guía describe la ejecución local de los cuatro microservicios Java 21 y PostgreSQL 17. Conserva Spring Boot 4.1.1, los contratos REST y las reglas de negocio. La publicación SQS es opcional: ver [SQS, Lambda y CloudWatch](SQS_Lambda_CloudWatch.md). Con `SQS_HABILITADO=false` se mantiene el funcionamiento local sin AWS. La topología desplegada en dos EC2 se documenta separadamente en el [estado final del EFT](Estado_final_EFT.md).

## Preparación

Utilizar Docker Desktop con contenedores Linux y Docker Compose. Ejecutar los comandos desde `MindSet/`. Los scripts requieren PowerShell 7.

```powershell
docker version
docker compose version
```

Si el servidor no responde, abrir Docker Desktop desde Inicio, esperar a que su motor esté ejecutándose y repetir `docker version`. Cambiar a contenedores Linux si corresponde. Un error de permisos del terminal también puede impedir acceder al motor.

Conservar el `.env` existente. Solo si no existe, copiar `.env.example` y configurar `POSTGRES_PASSWORD` con la contraseña correcta. No reemplazar la contraseña de una base ya inicializada.

```powershell
.\scripts\preparar-entorno-docker.ps1
docker compose config --quiet
docker compose config --services
```

La preparación genera únicamente JWT_SECRET e INTERNAL_API_KEY ausentes/vacías, con un generador criptográfico y sin imprimir valores. Conserva las claves válidas, contraseña PostgreSQL y demás configuración. JWT_SECRET es Base64 de al menos 32 bytes; INTERNAL_API_KEY necesita al menos 32 caracteres. Son claves distintas.

Las cuatro aplicaciones reciben el mismo JWT_SECRET. Usuarios, Profesionales y Citas comparten INTERNAL_API_KEY. No se copian secretos a las imágenes ni se usan como argumentos de construcción. No compartir la salida de `docker compose config` sin `--quiet`: incluye las variables resueltas. `.env` está ignorado por Git.

## Conexiones

| Servicio | Acceso desde el equipo | Base interna |
| --- | --- | --- |
| Usuarios | http://localhost:8081 | `postgres:5432/usuarios_db` |
| Diario | http://localhost:8082 | `postgres:5432/diario_emocional_db` |
| Profesionales | http://localhost:8083 | `postgres:5432/profesionales_db` |
| Citas | http://localhost:8084 | `postgres:5432/solicitudes_cita_db` |
| PostgreSQL | `127.0.0.1:5433` por defecto | `postgres:5432` |

El puerto PostgreSQL del equipo se ajusta con POSTGRES_HOST_PORT; el default 5433 evita interferir con instalaciones nativas en 5432. No cambia el puerto interno ni las bases. Todos los puertos publicados por Compose se enlazan a 127.0.0.1 para desarrollo. En AWS se utiliza el recorrido API Gateway → Nginx → Swarm descrito en el estado final; esta configuración local no sustituye sus reglas de acceso.

Compose sobrescribe la configuración nativa mediante SPRING_DATASOURCE_URL, SPRING_DATASOURCE_USERNAME y SPRING_DATASOURCE_PASSWORD. Profesionales utiliza `http://ms-usuarios:8081`; Citas, `http://ms-profesionales:8083`. Estos valores se establecen aunque `.env` conserve URLs localhost para desarrollo nativo. La red bridge backend resuelve los nombres de los servicios.

## Construir e iniciar

```powershell
docker compose --parallel 2 build
docker compose up -d --no-build --wait --wait-timeout 240
docker compose ps

8081..8084 | ForEach-Object {
    Invoke-RestMethod "http://localhost:$_/actuator/health"
}
docker compose exec -T postgres pg_isready -U postgres -d postgres
docker compose exec -T postgres psql -U postgres -d usuarios_db -c 'SELECT 1;'
```

La primera construcción descarga imágenes y dependencias Maven. Los cinco contenedores deben quedar saludables. Las APIs exponen únicamente Actuator health por HTTP, sin componentes ni detalles de configuración; pueden aparecer nombres de grupos de salud. El estado integra el DataSource. Los endpoints de negocio mantienen JWT, rol y propietario. Un 401 no acredita una operación funcional correcta.

Usuarios y Diario esperan a PostgreSQL saludable; Profesionales espera también a Usuarios y Citas a Profesionales. Esto ordena el arranque, pero no sustituye la recuperación ante fallos posteriores.

Cada aplicación ejecuta como UID/GID 10001, con límite de 768 MiB y una CPU, heap máximo del 65 % y pool JDBC de hasta cinco conexiones. Son valores iniciales de desarrollo sujetos a medición. Los Dockerfiles construyen con JDK 21 y Maven Wrapper, reutilizan caché y ejecutan únicamente el JAR con JRE 21. El build Docker omite ejecutar tests; se comprueban por separado con Maven.

## Detener, reiniciar y reconstruir conservando datos

```powershell
docker compose stop
docker compose up -d --no-build --wait --wait-timeout 240

docker compose restart
docker compose up -d --no-build --wait --wait-timeout 240

# Aplicar cambios de código.
docker compose --parallel 2 build
docker compose up -d --no-build --wait --wait-timeout 240

docker compose logs --tail 100 ms-citas
docker compose logs --tail 100 ms-profesionales
```

Conservar `name: mindset` y el volumen postgres_data, cuyo nombre efectivo es mindset_postgres_data. No utilizar opciones que eliminen volúmenes ni limpiar recursos Docker globalmente. Si un puerto está ocupado, ajustar el publicado por MindSet; no detener aplicaciones ajenas.

Cambiar variables requiere `docker compose up` para recrear el contenedor afectado; `restart` por sí solo no incorpora el entorno nuevo. Recrear un contenedor con el mismo volumen conserva los datos.

## PostgreSQL existente

Se mantienen PostgreSQL 17, las cuatro bases, el volumen y el usuario postgres configurado anteriormente. Separar cuentas de aplicación queda pospuesto: requiere respaldo, revisión de propietarios de tablas/secuencias, permisos y una transición comprobada sobre datos existentes.

El SQL de docker/postgres/init crea las bases solo cuando se inicializa un volumen vacío. No vuelve a ejecutarse sobre datos existentes. Cambiar POSTGRES_PASSWORD en `.env` tampoco cambia automáticamente la contraseña guardada en PostgreSQL. No eliminar el volumen para resolver errores de autenticación.

Se conserva ddl-auto=update para desarrollo, sin cambiar a create/create-drop. Antes de conectar código nuevo a datos existentes, guardar respaldos en una ubicación privada fuera del repositorio. No subir dumps a GitHub.

## Verificación funcional reproducible

```powershell
.\scripts\verificar-docker.ps1 -ProcesarCita -VerificarPersistencia
```

El script crea cuentas y registros ficticios nuevos, sin eliminar datos ni modificar cuentas existentes. Prepara su administrador mediante el SQL ya existente, limitado al ID y correo recién registrados, con acceso local de operador a PostgreSQL. Las contraseñas son aleatorias y solo se usan en memoria; no hay credenciales fijas ni creación automática de administradores al iniciar contenedores.

En la rama de mensajería, conservar `SQS_HABILITADO=false` al ejecutar este script para que las pruebas funcionales locales no publiquen eventos de prueba en una cola AWS. Las pruebas reales de SQS se ejecutan separadamente según su guía.

Comprueba las cuatro bases, login/JWT, 401/403, alta profesional administrativa, perfil, disponibilidad, diario y solicitud. Profesionales consulta realmente Usuarios. Con ProcesarCita habilita temporalmente en el proceso el adaptador REST síncrono existente, comprueba reserva e idempotencia y restaura la configuración anterior mediante finally. No modifica `.env` ni implementa una cola.

Con VerificarPersistencia reinicia únicamente los cinco contenedores de MindSet y consulta nuevamente diario, perfil y solicitud con los mismos JWT y volumen. Crea la disponibilidad después de los horarios existentes para evitar reservar agendas ajenas. Los datos ficticios quedan como evidencia; cada ejecución utiliza identidades nuevas. No sustituye una evaluación funcional exhaustiva ni ejecuta los cuatro ApplicationTests de Spring.

## Postman

Crear variables locales usuarios=http://localhost:8081, diario=http://localhost:8082, profesionales=http://localhost:8083 y citas=http://localhost:8084. Usar datos ficticios y una contraseña elegida localmente. No sincronizar secretos en espacios públicos.

1. `POST {{usuarios}}/api/usuarios/registro`, JSON con correo y contrasena: 201, ESTUDIANTE.
2. `POST {{usuarios}}/api/usuarios/login`, mismas credenciales: 200 y token. Guardarlo localmente como jwtEstudiante.
3. Seleccionar Authorization → Bearer Token con `{{jwtEstudiante}}` en las siguientes peticiones.

| Servicio | Petición | Resultado esperado |
| --- | --- | --- |
| Usuarios | `GET {{usuarios}}/api/usuarios/mi-cuenta` | 200, cuenta propia |
| Diario | `POST {{diario}}/api/diario/registros` con `{"estadoEmocional":3,"comentario":"Prueba Docker"}` | 201; un registro diario por estudiante |
| Diario | `GET {{diario}}/api/diario/registros` | 200, historial propio |
| Profesionales | `GET {{profesionales}}/api/profesionales` | 200, perfiles activos y vigentes |
| Citas | `POST {{citas}}/api/citas/solicitudes` con `{"desde":"{{inicio}}","hasta":"{{fin}}"}` | 201, PENDIENTE |
| Citas | `GET {{citas}}/api/citas/solicitudes/{{solicitudId}}` | 200, solicitud propia |

Definir inicio y fin como instantes ISO-8601 futuros con zona UTC y fin posterior al inicio. Puede no haber perfiles hasta prepararlos. Cada estudiante solo puede tener una solicitud activa.

Para preparar profesionales manualmente, seguir [Administrador_desarrollo.md](Administrador_desarrollo.md): registrar una cuenta elegida, comprobar ID/correo, promoverla y obtener un JWT nuevo. El SQL se puede ejecutar dentro del contenedor:

```powershell
# Sustituir ID_OBTENIDO y CORREO_ELEGIDO; primero simular.
Get-Content -Raw .\scripts\promover-admin-desarrollo.sql |
  docker compose exec -T postgres psql -U postgres -d usuarios_db `
    -v usuario_id=ID_OBTENIDO -v correo=CORREO_ELEGIDO -v confirmar=NO
```

Tras revisar la cuenta seleccionada, repetir con confirmar=SI_PROMOVER. Con el JWT administrativo, crear la cuenta mediante POST /api/usuarios/profesionales. Con el JWT profesional, crear POST /api/profesionales/mi-perfil (nombre, especialidad, descripcion, activo) y POST /api/profesionales/mis-horarios (inicio, fin futuros).

El POST público de Citas no confirma automáticamente. Para probar manualmente el adaptador provisional, habilitarlo solo durante la comprobación:

```powershell
$env:PROCESAMIENTO_LOCAL_HABILITADO = 'true'
docker compose up -d --no-build --no-deps --wait ms-citas
# Postman: POST /interno/solicitudes/{id}/procesar con X-MindSet-Internal-Key.
# La clave se configura solo localmente. Un JWT no la sustituye.
Remove-Item Env:PROCESAMIENTO_LOCAL_HABILITADO
docker compose up -d --no-build --no-deps --wait ms-citas
```

Si existía un valor previo en el entorno del proceso, restaurarlo en lugar de quitarlo. El script automatizado ya lo hace con finally. Mantener la bandera del `.env` deshabilitada en el arranque habitual y no exponer /interno públicamente en AWS.

## Diagnóstico

Ante un contenedor unhealthy, revisar logs y bases antes de cambiar configuración. Si hay 503 entre servicios, comprobar dependencia, salud y clave compartida; no significa automáticamente falta de horarios. Si health responde pero una operación falla, revisar rol, propietario, datos y reglas. No desactivar JWT para resolver estas comprobaciones.

## Verificación realizada — 29 de noviembre de 2026

Los cuatro proyectos completaron compilación y empaquetado con Java 21, Spring Boot 4.1.1 y ejecución de sus pruebas unitarias: Usuarios 8, Diario 2, Profesionales 16 y Citas 12; total 38, sin fallos, errores ni omisiones entre las clases seleccionadas. Los cuatro ApplicationTests de contexto Spring no se ejecutaron.

Compose validó su configuración, construyó las cuatro imágenes y levantó PostgreSQL y las cuatro aplicaciones como saludables. Las aplicaciones ejecutan con UID/GID 10001. La prueba automatizada completó 33 comprobaciones: acceso a las cuatro bases, login/JWT, permisos 401/403, alta administrativa, diario, perfil y disponibilidad, consulta real de vigencia y reserva Citas → Profesionales → Usuarios, repetición idempotente y conservación de datos/JWT después de reiniciar los cinco contenedores. La bandera temporal de procesamiento se restauró.

Se conservó el volumen mindset_postgres_data y se guardaron respaldos previos fuera del repositorio. No se alteraron credenciales PostgreSQL ni se migraron usuarios de base de datos. Los datos ficticios de comprobación permanecen en las bases. La verificación HTTP se ejecutó mediante PowerShell; la tabla de Postman permite repetirla manualmente. No acredita una prueba exhaustiva de concurrencia, recuperación ante todas las fallas o infraestructura AWS.
