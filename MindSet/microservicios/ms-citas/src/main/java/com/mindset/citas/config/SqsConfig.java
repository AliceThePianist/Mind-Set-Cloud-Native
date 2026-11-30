package com.mindset.citas.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.util.Assert;
import software.amazon.awssdk.http.urlconnection.UrlConnectionHttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sqs.SqsClient;

import java.time.Duration;

@Configuration(proxyBeanMethods = false)
@ConditionalOnProperty(name = "mindset.sqs.habilitado", havingValue = "true")
public class SqsConfig {
    @Bean(destroyMethod = "close")
    public SqsClient sqsClient(@Value("${mindset.sqs.region}") String region,
                               @Value("${mindset.sqs.cola-url}") String colaUrl) {
        Assert.hasText(region, "AWS_REGION es obligatoria cuando SQS esta habilitado");
        Assert.hasText(colaUrl, "SQS_QUEUE_URL es obligatoria cuando SQS esta habilitado");
        Assert.isTrue(!colaUrl.endsWith(".fifo"), "Esta integracion utiliza una cola SQS estandar");
        // El SDK resuelve las credenciales por su cadena predeterminada; no hay claves en codigo.
        return SqsClient.builder()
                .region(Region.of(region))
                .httpClientBuilder(UrlConnectionHttpClient.builder()
                        .connectionTimeout(Duration.ofSeconds(2))
                        .socketTimeout(Duration.ofSeconds(3)))
                .overrideConfiguration(c -> c.apiCallTimeout(Duration.ofSeconds(10))
                        .apiCallAttemptTimeout(Duration.ofSeconds(4)))
                .build();
    }
}
