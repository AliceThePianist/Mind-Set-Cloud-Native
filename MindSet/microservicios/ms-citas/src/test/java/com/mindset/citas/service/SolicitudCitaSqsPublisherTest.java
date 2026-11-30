package com.mindset.citas.service;

import com.mindset.citas.event.SolicitudCitaCreada;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.SendMessageRequest;
import software.amazon.awssdk.services.sqs.model.SendMessageResponse;
import software.amazon.awssdk.services.sqs.model.SqsException;
import tools.jackson.databind.json.JsonMapper;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class SolicitudCitaSqsPublisherTest {
    private static final String COLA = "https://sqs.us-east-1.amazonaws.com/000000000000/mindset-citas-eventos";
    private final SqsClient sqs = mock(SqsClient.class);
    private final JsonMapper json = JsonMapper.builder().build();
    private final SolicitudCitaSqsPublisher publicador = new SolicitudCitaSqsPublisher(sqs, json, COLA);
    private final SolicitudCitaCreada evento = new SolicitudCitaCreada(1, "cita-solicitada-31",
            "SOLICITUD_CITA_CREADA", 31L, "2026-11-30T12:00:00Z");

    @Test void enviaElContratoVersionadoSinDatosPersonales() {
        when(sqs.sendMessage(any(SendMessageRequest.class)))
                .thenReturn(SendMessageResponse.builder().messageId("mensaje-31").build());
        publicador.publicar(evento);
        var captor = ArgumentCaptor.forClass(SendMessageRequest.class);
        verify(sqs).sendMessage(captor.capture());
        assertEquals(COLA, captor.getValue().queueUrl());
        Map<?, ?> cuerpo = json.readValue(captor.getValue().messageBody(), Map.class);
        assertEquals(Map.of("version", 1, "eventoId", "cita-solicitada-31",
                "tipo", "SOLICITUD_CITA_CREADA", "solicitudId", 31,
                "ocurridoEn", "2026-11-30T12:00:00Z"), cuerpo);
        assertNull(captor.getValue().messageDeduplicationId());
    }

    @Test void unFalloAwsNoPropagaUnErrorDespuesDelCommit() {
        when(sqs.sendMessage(any(SendMessageRequest.class)))
                .thenThrow(SqsException.builder().statusCode(403).message("Acceso denegado").build());
        assertDoesNotThrow(() -> publicador.publicar(evento));
        verify(sqs).sendMessage(any(SendMessageRequest.class));
    }

    @Test void unaRespuestaSinIdentificadorSeTrataComoFalloSinAfectarLaSolicitud() {
        when(sqs.sendMessage(any(SendMessageRequest.class)))
                .thenReturn(SendMessageResponse.builder().build());
        assertDoesNotThrow(() -> publicador.publicar(evento));
    }
}
