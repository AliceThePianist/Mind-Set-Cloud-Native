package com.mindset.citas.service;

import com.mindset.citas.controller.PreferenciaCita;
import com.mindset.citas.model.EstadoSolicitud;
import com.mindset.citas.model.SolicitudCita;
import com.mindset.citas.repository.SolicitudCitaRepository;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.context.annotation.Bean;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.annotation.EnableTransactionManagement;
import org.springframework.transaction.support.AbstractPlatformTransactionManager;
import org.springframework.transaction.support.DefaultTransactionStatus;
import org.springframework.transaction.support.TransactionTemplate;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.SendMessageRequest;
import software.amazon.awssdk.services.sqs.model.SendMessageResponse;
import software.amazon.awssdk.services.sqs.model.SqsException;
import tools.jackson.databind.json.JsonMapper;

import java.time.Instant;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

// Transacciones Spring reales con repositorio/SDK simulados: no necesita PostgreSQL ni AWS.
class PublicacionTransaccionalTest {
    private final ApplicationContextRunner contexto = new ApplicationContextRunner()
            .withUserConfiguration(Configuracion.class)
            .withPropertyValues("mindset.sqs.habilitado=true");

    @Test void noEnviaAntesDelCommitYEnviaUnaVezDespues() {
        contexto.run(c -> {
            SqsClient sqs = c.getBean(SqsClient.class);
            when(sqs.sendMessage(any(SendMessageRequest.class)))
                    .thenReturn(SendMessageResponse.builder().messageId("mensaje-31").build());
            new TransactionTemplate(c.getBean(TransaccionesSinRecursos.class)).executeWithoutResult(tx -> {
                c.getBean(SolicitudCitaService.class).crear(7L, preferencia());
                verifyNoInteractions(sqs);
            });
            verify(sqs, times(1)).sendMessage(any(SendMessageRequest.class));
        });
    }

    @Test void rollbackNoEnviaNada() {
        contexto.run(c -> {
            new TransactionTemplate(c.getBean(TransaccionesSinRecursos.class)).executeWithoutResult(tx -> {
                c.getBean(SolicitudCitaService.class).crear(7L, preferencia());
                tx.setRollbackOnly();
            });
            verifyNoInteractions(c.getBean(SqsClient.class));
        });
    }

    @Test void falloSqsDespuesDelCommitConservaLaRespuestaPendiente() {
        contexto.run(c -> {
            when(c.getBean(SqsClient.class).sendMessage(any(SendMessageRequest.class)))
                    .thenThrow(SqsException.builder().statusCode(503).build());
            SolicitudCita solicitud = assertDoesNotThrow(() ->
                    c.getBean(SolicitudCitaService.class).crear(7L, preferencia()));
            assertEquals(EstadoSolicitud.PENDIENTE, solicitud.getEstado());
            assertEquals(7L, solicitud.getEstudianteActivo());
            assertNull(solicitud.getHorarioId());
        });
    }

    private PreferenciaCita preferencia() {
        return new PreferenciaCita(null, Instant.now().plusSeconds(3600), Instant.now().plusSeconds(7200));
    }

    @TestConfiguration(proxyBeanMethods = false)
    @EnableTransactionManagement
    static class Configuracion {
        @Bean TransaccionesSinRecursos transacciones() { return new TransaccionesSinRecursos(); }
        @Bean SqsClient sqs() { return mock(SqsClient.class); }
        @Bean SolicitudCitaRepository repositorio() {
            SolicitudCitaRepository repositorio = mock(SolicitudCitaRepository.class);
            when(repositorio.saveAndFlush(any())).thenAnswer(invocacion -> {
                SolicitudCita solicitud = invocacion.getArgument(0);
                ReflectionTestUtils.setField(solicitud, "id", 31L);
                return solicitud;
            });
            return repositorio;
        }
        @Bean SolicitudCitaService solicitudes(SolicitudCitaRepository repositorio, ApplicationEventPublisher eventos) {
            return new SolicitudCitaService(repositorio, eventos);
        }
        @Bean SolicitudCitaSqsPublisher publicador(SqsClient sqs) {
            return new SolicitudCitaSqsPublisher(sqs, JsonMapper.builder().build(),
                    "https://sqs.us-east-1.amazonaws.com/000000000000/eventos");
        }
    }

    static class TransaccionesSinRecursos extends AbstractPlatformTransactionManager {
        private final ThreadLocal<Object> actual = new ThreadLocal<>();
        @Override protected Object doGetTransaction() {
            return actual.get() == null ? new Object() : actual.get();
        }
        @Override protected boolean isExistingTransaction(Object transaction) { return actual.get() == transaction; }
        @Override protected void doBegin(Object transaction, TransactionDefinition definition) { actual.set(transaction); }
        @Override protected void doCommit(DefaultTransactionStatus status) {}
        @Override protected void doRollback(DefaultTransactionStatus status) {}
        @Override protected void doCleanupAfterCompletion(Object transaction) { actual.remove(); }
    }
}
