package com.mindset.citas.service;
import com.mindset.citas.model.*;
import com.mindset.citas.repository.SolicitudCitaRepository;
import com.mindset.citas.controller.PreferenciaCita;
import com.mindset.citas.event.SolicitudCitaCreada;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.test.util.ReflectionTestUtils;
import java.time.Instant;
import java.util.Optional;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class SolicitudCitaServiceTest {
    private final SolicitudCitaRepository repositorio = mock(SolicitudCitaRepository.class);
    private final ApplicationEventPublisher eventos = mock(ApplicationEventPublisher.class);
    private final SolicitudCitaService servicio = new SolicitudCitaService(repositorio, eventos);
    private PreferenciaCita preferencia() {
        return new PreferenciaCita(null, Instant.now().plusSeconds(3600), Instant.now().plusSeconds(7200));
    }
    @Test void crearConservaPendienteYEmiteUnEventoConElIdPersistido() {
        when(repositorio.saveAndFlush(any())).thenAnswer(invocacion -> {
            SolicitudCita solicitud = invocacion.getArgument(0);
            ReflectionTestUtils.setField(solicitud, "id", 31L);
            return solicitud;
        });
        SolicitudCita solicitud = servicio.crear(7L, preferencia());
        assertEquals(EstadoSolicitud.PENDIENTE, solicitud.getEstado());
        assertEquals(7L, solicitud.getEstudianteActivo());
        var captor = ArgumentCaptor.forClass(SolicitudCitaCreada.class);
        var orden = inOrder(repositorio, eventos);
        orden.verify(repositorio).saveAndFlush(solicitud);
        orden.verify(eventos).publishEvent(captor.capture());
        assertEquals("cita-solicitada-31", captor.getValue().eventoId());
        assertEquals(31L, captor.getValue().solicitudId());
        assertEquals("SOLICITUD_CITA_CREADA", captor.getValue().tipo());
        assertEquals(solicitud.getCreadaEn().toString(), captor.getValue().ocurridoEn());
    }
    @Test void solicitudActivaNoCreaNiEmiteOtroEvento() {
        when(repositorio.existsByEstudianteActivo(7L)).thenReturn(true);
        assertThrows(IllegalStateException.class, () -> servicio.crear(7L, preferencia()));
        verify(repositorio, never()).saveAndFlush(any());
        verifyNoInteractions(eventos);
    }
    @Test void falloDePersistenciaNoEmiteEvento() {
        when(repositorio.saveAndFlush(any())).thenThrow(new DataIntegrityViolationException("Conflicto"));
        assertThrows(DataIntegrityViolationException.class, () -> servicio.crear(7L, preferencia()));
        verifyNoInteractions(eventos);
    }
    @Test void datosInvalidosNoEmitenEvento() {
        assertThrows(IllegalArgumentException.class, () -> servicio.crear(7L, null));
        verifyNoInteractions(repositorio, eventos);
    }
    private SolicitudCita cita(EstadoSolicitud estado) {
        SolicitudCita s = new SolicitudCita(); s.setProfesionalId(9L); s.setEstudianteActivo(7L);
        s.setEstado(estado); s.setFin(Instant.now().minusSeconds(60));
        when(repositorio.bloquearPorId(1L)).thenReturn(Optional.of(s));
        return s;
    }
    @Test void completarLiberaLaSolicitudActiva() {
        SolicitudCita s = cita(EstadoSolicitud.CONFIRMADA);
        servicio.completar(9L, 1L);
        assertEquals(EstadoSolicitud.COMPLETADA, s.getEstado());
        assertNull(s.getEstudianteActivo());
    }
    @Test void otroProfesionalNoCompletaLaCita() {
        SolicitudCita s = cita(EstadoSolicitud.CONFIRMADA);
        assertThrows(AccessDeniedException.class, () -> servicio.completar(8L, 1L));
        assertEquals(EstadoSolicitud.CONFIRMADA, s.getEstado());
    }
    @Test void rechazadaNoPuedeCompletarse() {
        cita(EstadoSolicitud.RECHAZADA);
        assertThrows(IllegalStateException.class, () -> servicio.completar(9L, 1L));
    }
    @Test void citaFuturaNoPuedeCompletarse() {
        SolicitudCita s = cita(EstadoSolicitud.CONFIRMADA); s.setFin(Instant.now().plusSeconds(3600));
        assertThrows(IllegalStateException.class, () -> servicio.completar(9L, 1L));
    }
}
