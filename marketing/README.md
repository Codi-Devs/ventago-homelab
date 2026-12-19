# Histórico de conversiones de firma de VentaGO

GA4 y Search Console se consultan bajo demanda desde el equipo autorizado. El laboratorio no necesita credenciales de Google ni acceso a la base de producción.

Perfil opcional `marketing` del Compose raíz, aislado del contenedor privilegiado de OCR. Requiere MySQL 8 del laboratorio y la red externa ya utilizada por el orquestador. No publica puertos. El arranque habitual del orquestador no activa el perfil.

## Preparación del operador

1. Desde esta carpeta aplicar `schema.sql` con el administrador **del laboratorio**, incluso si MySQL ya tiene un volumen inicializado. Crear un usuario exclusivo `marketing_sync` con contraseña aleatoria y solo SELECT, INSERT y UPDATE sobre `ventago_marketing.*`. No reutilizar el usuario de OCR. Comprobar la conexión desde la red interna.
2. Crear el directorio externo `MARKETING_ROOT`. Reservar `private/` y `backups/` al UID 10001 con modo 0700. Crear `reports/` con propietario 10001, grupo REPORT_GID y modo 0750. Permitir a quien distribuye los archivos atravesar el directorio padre y leer exclusivamente reports. No guardar datos ni credenciales en el checkout.
3. Dentro de private, con modo 0400 y propietario 10001, instalar `mysql` con la contraseña y `newrelic` con la clave personal de una identidad dedicada de New Relic limitada a lectura de la cuenta necesaria. La clave hereda los permisos del usuario. No usar una clave de administración.
4. Fuera del repo completa los campos de `.env.example`. Usa el número de cuenta de New Relic, NR_REGION (us, eu o jp) y NR_DAYS entre 2 y 90, siempre por debajo de la retención comprobada (29 por defecto). AGE_RECIPIENT es la clave pública age del custodio. Mantén la clave privada fuera del equipo y una copia cifrada fuera del disco.

## Operación posterior a la aprobación

Ejecutar desde la raíz de ventago-homelab con el MySQL existente en marcha. CONFIG apunta al archivo externo de marketing. Limitar los comandos a collector para evitar cambios en los demás servicios.

```sh
docker compose --env-file "$CONFIG" --profile marketing config -q
docker compose --env-file "$CONFIG" --profile marketing build collector
docker compose --env-file "$CONFIG" --profile marketing up -d --no-deps collector
docker compose --env-file "$CONFIG" --profile marketing logs --tail 30 collector
```

Al iniciar y cada hora se comprueba el último día guardado en MySQL. Una sola consulta agregada de New Relic por día exitoso recupera días cerrados hasta ayer en Panamá. Se vuelve a leer el último día guardado para incluir llegadas tardías. El primer arranque cubre NR_DAYS. Si el equipo estuvo apagado más tiempo, el intervalo perdido queda sin datos. Comprobar los avisos de huecos y la fecha publicada. Una respuesta incompleta, el límite de facetas o la pérdida total de un día conocido impiden avanzar el corte. Se reintenta a los 30 minutos. El bloqueo de MySQL evita ejecuciones simultáneas.

Para repetir toda la ventana disponible usar `docker compose --env-file "$CONFIG" --profile marketing run --rm collector refresh`. El día se reemplaza sin sumar de nuevo. Para republicar desde MySQL usar `publish` en lugar de `refresh`. Compartir únicamente `reports/conversions/AAAA-MM-DD.json` en lectura protegida. VENTAGO_MARKETING_DIR apunta a la ruta absoluta de reports o su réplica. Los datos contienen categorías, cantidades y centavos agregados, sin solicitantes ni expedientes.

## Copias y recuperación

En la primera pasada diaria con datos se escribe una copia lógica completa cifrada con age. Se conservan las 30 últimas copias correctas y todo el histórico en MySQL. Comprobar periódicamente el descifrado en un entorno aislado. Para restaurar, verificar primero el descifrado completo con age a un archivo temporal de acceso restringido en memoria. Usar **una base nueva vacía** con el mismo esquema en un laboratorio aislado y el colector detenido. Ejecutar `docker compose --env-file "$CONFIG" --profile marketing run --rm -T collector restore < "$VERIFIED_JSONL"`. Descartar el temporal, verificar las filas restauradas y volver a sincronizar. Los cortes se reconstruyen en la siguiente ejecución. El comando rechaza un destino con datos.

Para revertir ejecutar `docker compose --env-file "$CONFIG" --profile marketing stop collector` en la raíz, retirar el montaje del agente y conservar el esquema, las copias y los reportes. No usar down porque afecta también a MySQL y OCR.

## Pruebas locales

Con Python 3.11+, instalar requirements.txt en un entorno temporal y ejecutar `python -B -m unittest -q`. Para la prueba de integración usar una instancia MySQL 8 desechable en localhost, aplicar schema.sql y crear marketing_test con SELECT, INSERT y UPDATE en el esquema nuevo. Definir TEST_MYSQL_PORT y TEST_MYSQL_PASSWORD e instalar age y age-keygen. No usar un túnel ni la instancia real.
