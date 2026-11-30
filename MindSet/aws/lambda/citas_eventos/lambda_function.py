"""Consumidor SQS de demostracion. Registra eventos; no confirma ni reserva citas."""

import json
import logging

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def lambda_handler(event, context):
    if not isinstance(event, dict) or not isinstance(event.get("Records"), list) or not event["Records"]:
        raise ValueError("Se requiere un evento SQS con Records")

    fallos = []
    for registro in event["Records"]:
        # Sin ID no se puede informar un fallo parcial: fallar la invocacion completa.
        mensaje_id = registro.get("messageId")
        if not isinstance(mensaje_id, str) or not mensaje_id:
            raise ValueError("Falta messageId de SQS")
        try:
            if registro.get("eventSource") != "aws:sqs":
                raise ValueError("Origen no soportado")
            cuerpo = json.loads(registro["body"])
            if not isinstance(cuerpo, dict):
                raise ValueError("El cuerpo debe ser un objeto JSON")
            if cuerpo.get("version") != 1 or type(cuerpo.get("version")) is not int:
                raise ValueError("Version no soportada")
            if cuerpo.get("tipo") != "SOLICITUD_CITA_CREADA":
                raise ValueError("Tipo no soportado")
            if not isinstance(cuerpo.get("eventoId"), str) or not cuerpo["eventoId"].strip():
                raise ValueError("Falta eventoId")
            if type(cuerpo.get("solicitudId")) is not int or cuerpo["solicitudId"] <= 0:
                raise ValueError("solicitudId invalido")
            if not isinstance(cuerpo.get("ocurridoEn"), str) or not cuerpo["ocurridoEn"].strip():
                raise ValueError("Falta ocurridoEn")

            # Lista explicita de campos: no imprimir el body completo ni datos desconocidos.
            logger.info(json.dumps({
                "resultado": "EVENTO_RECIBIDO",
                "eventoId": cuerpo["eventoId"],
                "solicitudId": cuerpo["solicitudId"],
                "tipo": cuerpo["tipo"],
                "mensajeSqsId": mensaje_id,
                "invocacionId": getattr(context, "aws_request_id", "local"),
            }, ensure_ascii=False))
        except (ValueError, KeyError, TypeError) as fallo:
            logger.error(json.dumps({
                "resultado": "EVENTO_INVALIDO",
                "mensajeSqsId": mensaje_id,
                "tipoError": type(fallo).__name__,
            }))
            fallos.append({"itemIdentifier": mensaje_id})

    # Requiere activar ReportBatchItemFailures en el desencadenador SQS.
    return {"batchItemFailures": fallos}
