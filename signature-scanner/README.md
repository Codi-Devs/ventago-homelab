# Documentos de firma pública · #506

Servicio independiente del orquestador, OCR y alta de negocios. Desactivado por defecto. Órdenes mantiene los estados y controla la descarga, el pago y las correcciones. El laboratorio procesa un archivo a la vez mediante HTTPS saliente y un socket privado. No abrir puertos. Solo persisten las definiciones de ClamAV. El volumen del socket se comparte únicamente con el consumidor y los temporales se mantienen en memoria.

## Preparación para una ventana autorizada

1. Verificar arquitectura x86_64, Docker Compose, reloj UTC sincronizado, espacio y memoria disponible para los límites de 4 GiB y 768 MiB. El límite agregado es 1,75 CPU. Reservar un entorno de confianza aislado de dispositivos domésticos y sin copias de seguridad de temporales. Restringir accesos y salida de red a DNS, HTTPS de Órdenes y CDN y actualizaciones oficiales de ClamAV. No enviar muestras a terceros.
2. Sincronizar el código mediante el procedimiento del repositorio. El Compose principal no inicia este servicio. Desde `signature-scanner/` crear `.env` en el host a partir de `.env.example` y limitar su lectura al UID 65532 del consumidor (modo 0400). Usar el origen HTTPS de Órdenes sin ruta, el host exacto de la zona privada sin protocolo y el mismo `SIGNATURE_PURCHASE_SCAN_TOKEN` dedicado de 32 bytes aleatorios en hexadecimal que en Órdenes. No copiar credenciales de Bunny, MySQL, OCR o FirmaTech. Rotar en ambos extremos. Mantener el intervalo entre 30 y 60 segundos.
3. Revisar `docker compose config --quiet`. Durante la ventana, iniciar primero `docker compose up -d clamav`. Comprobar `docker compose exec clamav clamdscan --ping 1`, la fecha de las definiciones y la versión de la imagen oficial. Verificar la política de actualización del host. Habilitar `SIGNATURE_SCAN_ENABLED=true` y ejecutar `docker compose up -d --build worker`. Verificar `docker compose ps` y consumos. El secreto solo se monta en el consumidor.
4. Probar sin datos personales ni cobros reales antes de abrir ventas. Simular pausa, análisis limpio, detección de prueba, eliminación y sustitución. Verificar los eventos de Órdenes y el aviso de espera de dos horas. Nunca registrar enlaces, cabeceras ni documentos. Comprobar que el CDN privado valida tokens y no almacena en caché el prefijo de cuarentena.

## Incidencias y reversión

Si falla la red, el socket, el resumen SHA-256 o la lectura del archivo, se mantiene el bloqueo. Con definiciones de más de 72 horas no se toman trabajos. El arrendamiento de tres minutos vence automáticamente si el proceso muere. El cliente puede pagar mientras espera. Una detección o formato inválido exige reemplazo. Verificar borrado y corrección en Órdenes. Ante alertas revisar reloj, recursos, conexión, token y definiciones sin abrir el documento.

Para detener el análisis usar `docker compose stop worker clamav` en este directorio y desactivar la opción local. Mantener el bloqueo y la conciliación de pagos en Órdenes. Restaurar la versión compatible, verificar definiciones y reanudar la cola. No aprobar archivos manualmente ni borrar expedientes. Las pruebas locales usan `go test -race ./...` con documentos sintéticos.
