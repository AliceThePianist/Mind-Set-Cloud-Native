package com.mindset.citas.service;

import com.mindset.citas.event.SolicitudCitaCreada;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;
import org.springframework.transaction.event.TransactionPhase;
import org.springframework.transaction.event.TransactionalEventListener;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.SendMessageRequest;
import tools.jackson.databind.json.JsonMapper;

@Component
@ConditionalOnProperty(name = "mindset.sqs.habilitado", havingValue = "true")
public class SolicitudCitaSqsPublisher {
    private static final Logger log = LoggerFactory.getLogger(SolicitudCitaSqsPublisher.class);
    private final SqsClient sqs;
    private final JsonMapper json;
    private final String colaUrl;

    public SolicitudCitaSqsPublisher(SqsClient sqs, JsonMapper json,
                                    @Value("${mindset.sqs.cola-url}") String colaUrl) {
        this.sqs = sqs;
        this.json = json;
        this.colaUrl = colaUrl;
    }

    @TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)
    public void publicar(SolicitudCitaCreada evento) {
        try {
            var respuesta = sqs.sendMessage(SendMessageRequest.builder()
                    .queueUrl(colaUrl).messageBody(json.writeValueAsString(evento)).build());
            if (respuesta == null || respuesta.messageId() == null || respuesta.messageId().isBlank()) {
                throw new IllegalStateException("SQS no devolvio un identificador de mensaje");
            }
            log.info("SQS_PUBLICADO eventoId={} solicitudId={} mensajeSqsId={}",
                    evento.eventoId(), evento.solicitudId(), respuesta.messageId());
        } catch (RuntimeException fallo) {
            // La transaccion ya se confirmo: conservar HTTP 201 y PENDIENTE, sin provocar un POST duplicado.
            // No hay outbox: el operador debe revisar este registro y recuperar el envio si falla.
            log.error("SQS_PUBLICACION_FALLIDA eventoId={} solicitudId={} tipoError={}",
                    evento.eventoId(), evento.solicitudId(), fallo.getClass().getSimpleName());
        }
    }
}
