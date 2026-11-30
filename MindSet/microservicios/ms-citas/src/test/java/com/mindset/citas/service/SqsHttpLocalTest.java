package com.mindset.citas.service;

import com.mindset.citas.event.SolicitudCitaCreada;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.Test;
import software.amazon.awssdk.auth.credentials.AwsBasicCredentials;
import software.amazon.awssdk.auth.credentials.StaticCredentialsProvider;
import software.amazon.awssdk.http.urlconnection.UrlConnectionHttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.SendMessageRequest;
import tools.jackson.databind.json.JsonMapper;

import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.HexFormat;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.*;

// SDK real contra un servidor HTTP efimero en loopback; nunca llama a un recurso AWS.
class SqsHttpLocalTest {
    @Test void sdkEnviaElEventoYLeeElAcusePorHttp() throws Exception {
        JsonMapper json = JsonMapper.builder().build();
        AtomicReference<Map<?, ?>> peticion = new AtomicReference<>();
        AtomicReference<String> destino = new AtomicReference<>();
        HttpServer servidor = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        servidor.createContext("/", intercambio -> {
            try {
                Map<?, ?> cuerpo = json.readValue(intercambio.getRequestBody(), Map.class);
                peticion.set(cuerpo);
                destino.set(intercambio.getRequestHeaders().getFirst("X-Amz-Target"));
                byte[] mensaje = ((String) cuerpo.get("MessageBody")).getBytes(StandardCharsets.UTF_8);
                String md5 = HexFormat.of().formatHex(MessageDigest.getInstance("MD5").digest(mensaje));
                byte[] respuesta = json.writeValueAsBytes(Map.of("MessageId", "mensaje-http-local",
                        "MD5OfMessageBody", md5));
                intercambio.getResponseHeaders().set("Content-Type", "application/x-amz-json-1.0");
                intercambio.sendResponseHeaders(200, respuesta.length);
                intercambio.getResponseBody().write(respuesta);
            } catch (Exception fallo) {
                intercambio.sendResponseHeaders(500, -1);
            } finally {
                intercambio.close();
            }
        });
        servidor.start();
        String cola = "http://127.0.0.1:" + servidor.getAddress().getPort() + "/000000000000/eventos";
        try (SqsClient sqs = SqsClient.builder()
                .endpointOverride(URI.create("http://127.0.0.1:" + servidor.getAddress().getPort()))
                .region(Region.US_EAST_1)
                // Credenciales ficticias exclusivamente para el servidor local de esta prueba.
                .credentialsProvider(StaticCredentialsProvider.create(AwsBasicCredentials.create("local", "local")))
                .httpClientBuilder(UrlConnectionHttpClient.builder())
                .overrideConfiguration(c -> c.apiCallTimeout(Duration.ofSeconds(5)))
                .build()) {
            var evento = new SolicitudCitaCreada(1, "cita-solicitada-31", "SOLICITUD_CITA_CREADA",
                    31L, "2026-11-30T12:00:00Z");
            var respuesta = sqs.sendMessage(SendMessageRequest.builder()
                    .queueUrl(cola).messageBody(json.writeValueAsString(evento)).build());
            assertEquals("mensaje-http-local", respuesta.messageId());
            assertNotNull(peticion.get());
            assertEquals("AmazonSQS.SendMessage", destino.get());
            assertEquals(cola, peticion.get().get("QueueUrl"));
            assertEquals("cita-solicitada-31", json.readValue(
                    (String) peticion.get().get("MessageBody"), Map.class).get("eventoId"));
        } finally {
            servidor.stop(0);
        }
    }
}
