package com.mindset.citas.event;

import com.mindset.citas.model.SolicitudCita;

// Contrato de mensajeria: solo identificadores, sin datos del diario, credenciales ni preferencias.
public record SolicitudCitaCreada(int version, String eventoId, String tipo,
                                 Long solicitudId, String ocurridoEn) {
    public static SolicitudCitaCreada de(SolicitudCita solicitud) {
        return new SolicitudCitaCreada(1, "cita-solicitada-" + solicitud.getId(),
                "SOLICITUD_CITA_CREADA", solicitud.getId(), solicitud.getCreadaEn().toString());
    }
}
