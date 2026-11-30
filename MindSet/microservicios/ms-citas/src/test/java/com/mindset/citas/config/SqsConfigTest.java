package com.mindset.citas.config;

import com.mindset.citas.service.SolicitudCitaSqsPublisher;
import org.junit.jupiter.api.Test;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.jackson.autoconfigure.JacksonAutoConfiguration;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import software.amazon.awssdk.services.sqs.SqsClient;

import static org.assertj.core.api.Assertions.assertThat;

class SqsConfigTest {
    private final ApplicationContextRunner contexto = new ApplicationContextRunner()
            .withUserConfiguration(SqsConfig.class, SolicitudCitaSqsPublisher.class)
            .withConfiguration(AutoConfigurations.of(JacksonAutoConfiguration.class));

    @Test void deshabilitadoNoCreaClienteNiNecesitaCredenciales() {
        contexto.run(c -> {
            assertThat(c).hasNotFailed();
            assertThat(c).doesNotHaveBean(SqsClient.class);
            assertThat(c).doesNotHaveBean(SolicitudCitaSqsPublisher.class);
        });
    }

    @Test void habilitadoExigeRegion() {
        contexto.withPropertyValues("mindset.sqs.habilitado=true", "mindset.sqs.region=",
                "mindset.sqs.cola-url=https://sqs.us-east-1.amazonaws.com/000000000000/eventos")
                .run(c -> assertThat(c).hasFailed());
    }

    @Test void habilitadoExigeCola() {
        contexto.withPropertyValues("mindset.sqs.habilitado=true", "mindset.sqs.region=us-east-1",
                "mindset.sqs.cola-url=").run(c -> assertThat(c).hasFailed());
    }

    @Test void rechazaUnaColaFifoPorqueElContratoEsEstandar() {
        contexto.withPropertyValues("mindset.sqs.habilitado=true", "mindset.sqs.region=us-east-1",
                "mindset.sqs.cola-url=https://sqs.us-east-1.amazonaws.com/000000000000/eventos.fifo")
                .run(c -> assertThat(c).hasFailed());
    }

    @Test void habilitadoConstruyeElClienteSinConsultarAws() {
        contexto.withPropertyValues("mindset.sqs.habilitado=true", "mindset.sqs.region=us-east-1",
                "mindset.sqs.cola-url=https://sqs.us-east-1.amazonaws.com/000000000000/eventos")
                .run(c -> {
                    assertThat(c).hasNotFailed();
                    assertThat(c).hasSingleBean(SqsClient.class);
                    assertThat(c).hasSingleBean(SolicitudCitaSqsPublisher.class);
                });
    }
}
