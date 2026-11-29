# syntax=docker/dockerfile:1
FROM eclipse-temurin:21-jdk-jammy AS build
WORKDIR /build

COPY .mvn/ .mvn/
COPY mvnw pom.xml ./
RUN chmod +x mvnw
RUN --mount=type=cache,target=/root/.m2,sharing=locked ./mvnw -B -ntp dependency:go-offline

COPY src/ src/
RUN --mount=type=cache,target=/root/.m2,sharing=locked ./mvnw -B -ntp -DskipTests package

FROM eclipse-temurin:21-jre-jammy AS runtime
RUN groupadd --gid 10001 mindset \
    && useradd --uid 10001 --gid mindset --no-create-home --shell /usr/sbin/nologin mindset
WORKDIR /app
COPY --from=build --chown=10001:10001 /build/target/ms-profesionales-0.0.1-SNAPSHOT.jar app.jar

USER 10001:10001
EXPOSE 8083
HEALTHCHECK --interval=10s --timeout=5s --start-period=45s --retries=12 \
    CMD curl --fail --silent --show-error http://localhost:8083/actuator/health || exit 1
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
