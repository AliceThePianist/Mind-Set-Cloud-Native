# Pruebas de carga de Diario — EFT

Evidencia de las mediciones realizadas el **12 de diciembre de 2026** mediante GET autenticados contra `/api/diario/registros`, publicado en Amazon API Gateway. Los archivos originales se conservan sin modificar; no se repitieron las solicitudes durante el cierre documental.

## Archivos y procedimiento

- [Una réplica: CSV original](MindSet_Carga_Diario_r1_20261212-145738-069.csv).
- [Dos réplicas: CSV original](MindSet_Carga_Diario_r2_20261212-041850-063.csv).
- [Herramienta PowerShell 7](MindSet_EFT_Carga.ps1).

El script solo realiza GET y solicita un JWT vigente mediante entrada oculta. No almacena el token en el CSV ni escala servicios. El parámetro `Replicas` identifica cada muestra; el operador comprueba y ajusta Swarm separadamente.

Se utilizaron dos niveles: 200 peticiones con concurrencia 5 y 400 con concurrencia 20. Antes de cada nivel se efectuaron 10 GET de calentamiento, excluidos de las métricas. El promedio y el percentil 95 se calculan sobre las duraciones individuales; p95 usa el rango más cercano. RPS es el total de intentos dividido por el tiempo de la tanda completa; un estado distinto de HTTP 200 o un fallo de conexión cuenta como error.

Ejemplos de uso para una repetición futura autorizada, después de comprobar el número de réplicas:

```powershell
pwsh -NoProfile -File .\MindSet_EFT_Carga.ps1 -Replicas 1
pwsh -NoProfile -File .\MindSet_EFT_Carga.ps1 -Replicas 2
```

El valor predeterminado apunta a la API pública del proyecto. Los comandos no cambian Swarm; deben utilizar una cuenta ficticia y un JWT nuevo. Los CSV publicados contienen solo tiempos, cantidades, concurrencia y errores.

## Resultados

| Réplicas de Diario | Peticiones | Concurrencia | Promedio (ms) | P95 (ms) | RPS | Errores |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 200 | 5 | 442,68 | 473,42 | 10,68 | 0 |
| 2 | 200 | 5 | 448,06 | 499,48 | 10,61 | 0 |
| 1 | 400 | 20 | 448,70 | 526,63 | 38,91 | 0 |
| 2 | 400 | 20 | 453,55 | 548,87 | 37,27 | 0 |

**Total: 1.200 peticiones medidas y cero errores**, más 40 GET de calentamiento fuera de las métricas.

Los CSV incluyen las marcas UTC de finalización de cada tanda:

| Muestra | Finales registrados en UTC | Hora de Santiago (UTC−3) |
| --- | --- | --- |
| Dos réplicas | 12/12/2026 07:18:34 y 07:18:50 | 04:18:34 y 04:18:50 |
| Una réplica | 12/12/2026 17:57:23 y 17:57:38 | 14:57:23 y 14:57:38 |

La medición con dos réplicas se tomó primero, unas diez horas y treinta y nueve minutos antes de la medición con una réplica. La operación de escalamiento reportada fue **2 → 1 → 2**: se redujo Diario para medir una réplica y después se restableció la configuración original. El CSV de dos réplicas corresponde a la medición anterior, no a una nueva tanda después de restaurar el servicio.

No se observó una mejora de rendimiento al aumentar las réplicas bajo estas cargas. Las muestras no fueron simultáneas y no aíslan las variaciones de red, del cliente, del laboratorio o de otros componentes. Son pruebas de peticiones concurrentes con un JWT; no demuestran 50 usuarios concurrentes ni alta disponibilidad.

El [estado final del EFT](../../documentos/Estado_final_EFT.md) describe la distribución en Manager/Worker y las demás verificaciones del proyecto.
