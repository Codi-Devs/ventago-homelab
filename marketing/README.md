# Histórico de marketing de VentaGO

Servicio independiente de OCR. Requiere MySQL 8 del laboratorio y la red externa ya utilizada por el orquestador. No publica puertos. El arranque habitual del orquestador no activa este proyecto Compose.

## Preparación del operador

1. Desde esta carpeta aplicar `schema.sql` con el administrador **del laboratorio**, incluso si MySQL ya tiene un volumen inicializado. Crear un usuario exclusivo `marketing_sync` con contraseña aleatoria y solo SELECT, INSERT y UPDATE sobre `ventago_marketing.*`. No reutilizar el usuario de OCR. Comprobar la conexión desde la red interna.
2. Crear el directorio externo `MARKETING_ROOT`. Reservar `private/` y `backups/` al UID 10001 con modo 0700. Crear `reports/` con propietario 10001, grupo REPORT_GID y modo 0750. Permitir a quien distribuye los archivos atravesar el directorio padre y leer exclusivamente reports. No guardar datos ni credenciales en el checkout.
3. Dentro de private, con modo 0400 y propietario 10001, instalar `mysql` con la contraseña y `newrelic` con la clave de lectura. Configurar `adc.json` como identidad de origen administrada que pueda obtener tokens solo para GOOGLE_READER. Usar federación o ADC autorizado por el operador. Si el proveedor de identidad requiere un archivo auxiliar, montarlo dentro de private y verificar su renovación. El lector requiere Viewer en la propiedad web de GA4 y Restricted en la propiedad de dominio de Search Console. Habilitar las API de datos, búsqueda e IAM Credentials. El recolector solicita un token de lectura distinto de cinco minutos para cada fuente. No copiar credenciales de Firebase, claves de firma, cuentas de administración ni el secreto de Measurement Protocol.
4. Preparar la configuración fuera del repo a partir de `.env.example`. GA4_PROPERTY_ID es numérico y la propiedad debe reportar en America/Panama. NR_REGION admite us, eu o jp. Configurar NR_DAYS por debajo de la retención real de logs (29 por defecto). AGE_RECIPIENT es la clave pública age del custodio. Conservar la clave de descifrado separada del equipo. Asegurar renovación de credenciales y respaldo externo de los archivos cifrados.

## Operación posterior a la aprobación

Ejecutar con la configuración del operador desde esta carpeta.

```sh
docker compose --env-file "$CONFIG" config -q
docker compose --env-file "$CONFIG" build collector
docker compose --env-file "$CONFIG" up -d collector
docker compose --env-file "$CONFIG" logs --tail 30 collector
docker compose --env-file "$CONFIG" run --rm collector refresh --report conversions
```

La comprobación al iniciar y cada 15 minutos solo consulta proveedores cuando corresponde. La primera carga abarca 31 días de Google y la ventana configurada de conversiones. GA4 llega hasta ayer en Panamá y revisa tres días. Search Console llega hasta hace tres días del Pacífico, usa datos finales y revisa siete días. Conversiones consulta cada seis horas y revisa el día anterior y el actual. Todos los informes se recuperan de interrupciones a partir de su propio último día exitoso. Google avanza en lotes de hasta 31 días. Conversiones registra huecos si el desfase supera la ventana de logs. El histórico ya importado se conserva. No se deben interpretar días fuera de cobertura ni pérdidas de telemetría como ausencia de ventas.

El operador puede ejecutar `refresh` para forzar la ventana reciente de todos los informes o seleccionar uno con `--report`. Un bloqueo MySQL evita dos sincronizaciones simultáneas. Las respuestas parciales por errores de transporte o límites de facetas no adelantan el corte. Google puede limitar las filas. Los archivos indican esta condición. Verificar en logs que los nueve informes se actualizan y que los cortes y las copias avanzan. Ante un error solo se registra el nombre del informe y la clase de excepción. Una falla se reintenta después de 30 minutos.

Compartir exclusivamente `reports/` en lectura o una réplica local protegida. Los agentes usan `VENTAGO_MARKETING_DIR` con la ruta absoluta a dicha carpeta. Cada documento `<report>/AAAA-MM-DD.json` contiene fecha, hora de extracción UTC, límite y filas agregadas. El nombre del informe y las categorías se validan otra vez al leer. No publicar esta carpeta en Internet. Para regenerarla desde la base usar `run --rm collector publish`.

## Copias y recuperación

En la primera pasada diaria con datos se escribe una copia lógica completa cifrada con age. Se conservan las 30 últimas copias correctas y todo el histórico en MySQL. Comprobar periódicamente el descifrado en un entorno aislado. Para restaurar, verificar primero el descifrado completo con age a un archivo temporal de acceso restringido en memoria. Usar **una base nueva vacía** con el mismo esquema en un laboratorio aislado y el colector detenido. Ejecutar `docker compose --env-file "$CONFIG" run --rm -T collector restore < "$VERIFIED_JSONL"`. Descartar el temporal, verificar las filas restauradas y volver a sincronizar. Los cortes se reconstruyen en la siguiente ejecución. El comando rechaza un destino con datos.

Para revertir ejecutar `docker compose --env-file "$CONFIG" down` en esta carpeta, retirar el montaje del agente y conservar el esquema, las copias y los reportes. No detener MySQL ni el servicio OCR.

## Pruebas locales

Con Python 3.11+, instalar requirements.txt en un entorno temporal y ejecutar `python -B -m unittest -q`. Para la prueba de integración usar una instancia MySQL 8 desechable en localhost, aplicar schema.sql y crear marketing_test con SELECT, INSERT y UPDATE en el esquema nuevo. Definir TEST_MYSQL_PORT y TEST_MYSQL_PASSWORD e instalar age y age-keygen. No usar un túnel ni la instancia real.
