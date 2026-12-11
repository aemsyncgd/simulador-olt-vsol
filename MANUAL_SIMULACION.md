# Manual de simulación y monitoreo de alertas (OLT VSOL V1600G1)

Este laboratorio levanta:
- `olt-vsol-sim`: simulador de una OLT VSOL V1600G1 con ONUs/ONTs y una API HTTP para disparar eventos.
- `monitor-event-sink`: receptor de alertas (UDP) que captura los eventos enviados por la OLT y los guarda en `logs/alerts.log`.

## 1) Levantar el laboratorio

Desde la carpeta del proyecto:

```powershell
podman compose up -d
```

Ver estado:

```powershell
podman ps
podman compose logs -f
```

Detener:

```powershell
podman compose down
```

> Nota: en este equipo `podman compose` usa el provider `docker-compose.exe` (esto es normal con la instalación actual de Podman).

## 2) Endpoints disponibles (API del simulador)

Base URL: `http://localhost:8080`

- `GET /health` — healthcheck del simulador.
- `GET /status` — estado completo de la OLT (troncal + ONUs).
- `GET /onus` — lista de ONUs.
- `GET /events?limit=50` — últimos eventos generados por el simulador (en memoria).
- `POST /onu/<PORT_ID>` — cambia estado/potencia de una ONU y emite alerta.
- `POST /trunk` — simula caída/restauración del enlace troncal.
- `POST /simulate/los` — simula LOS (pérdida óptica) en una o todas las ONUs.
- `POST /simulate/restore` — restaura una o todas las ONUs a `online`.
- `POST /reset` — reinicia el estado del laboratorio.

### ONUs precargadas
- `GPON0/1:1` (SN `VSOL12340001`, ONT-Cliente-1, VLAN 100)
- `GPON0/1:2` (SN `VSOL12340002`, ONT-Cliente-2, VLAN 101)
- `GPON0/1:3` (SN `VSOL12340003`, ONT-Cliente-3, VLAN 102)

### Estados de ONU soportados
`online`, `offline`, `los`, `dying_gasp`, `power_off`

## 3) Dónde ver las alertas capturadas

### Logs en tiempo real (contenedor sink)
```powershell
podman logs -f monitor-event-sink
```

### Archivo persistente (en el host)
```powershell
Get-Content .\logs\alerts.log -Tail 50
Get-Content .\logs\alerts.log -Wait   # seguir en vivo
```

Cada evento se guarda en dos formas:
- Línea resumen: `[TRAP/ALERT] ... event=... severity=... target=...`
- Línea JSON: `[TRAP/ALERT][json] {...}` (útil para ingesta/parsing)

Además se envía un mensaje tipo syslog (UDP 1514) por cada evento.

## 4) Comandos curl para simular eventos

Los ejemplos abajo están en **bash/curl** (Linux/Git Bash/WSL). Al final hay equivalentes en PowerShell.

> Importante: el `port_id` contiene `/` (ej. `GPON0/1:1`). En curl se puede usar tal cual; si tu cliente da problemas, URL-encodea la barra como `%2F` (`GPON0%2F1:1`).

### 4.1 Consultar estado

```bash
curl -s http://localhost:8080/health
curl -s http://localhost:8080/status
curl -s http://localhost:8080/onus
curl -s "http://localhost:8080/events?limit=20"
```

### 4.2 Cambiar potencia óptica RX (degradación de señal) sin cambiar estado
Simula una ONT con señal débil (ej. -28.5 dBm):

```bash
curl -X POST http://localhost:8080/onu/GPON0/1:2 -H "Content-Type: application/json" -d '{"status": "online", "rx_power_dbm": -28.5}'
```

Solo actualizar potencia (genera evento `onu_signal_change`, severity warning):

```bash
curl -X POST http://localhost:8080/onu/GPON0/1:2 \
  -H "Content-Type: application/json" \
  -d '{"rx_power_dbm": -30.0}'
```

### 4.3 Simular LOS (Loss of Signal) en una ONU
```bash
curl -X POST http://localhost:8080/onu/GPON0/1:1 \
  -H "Content-Type: application/json" \
  -d '{"status":"los","reason":"fiber_cut"}'
```

### 4.4 Simular ONU apagada (power off)
```bash
curl -X POST http://localhost:8080/onu/GPON0/1:1 -H "Content-Type: application/json" -d '{"status":"power_off" "reason":"customer_power_outage"}'
```

### 4.5 Simular dying gasp (ONT se apaga / pierde energía)
```bash
curl -X POST http://localhost:8080/onu/GPON0/1:1 -H "Content-Type: application/json" -d '{"status":"dying_gasp","reason":"power_loss"}'
```

### 4.6 Simular ONU offline
```bash
curl -X POST http://localhost:8080/onu/GPON0/1:3 -H "Content-Type: application/json" -d '{"status":"offline","reason":"manual_admin_down"}'
```

### 4.7 Restaurar una ONU a online
```bash
curl -X POST http://localhost:8080/onu/GPON0/1:1 \
  -H "Content-Type: application/json" \
  -d '{"status":"online","reason":"fiber_restored"}'
```

### 4.8 Caída de enlace troncal (UPLINK) — afecta a todas las ONUs
```bash
curl -X POST http://localhost:8080/trunk \
  -H "Content-Type: application/json" \
  -d '{"up": false}'
```

Efecto: la OLT marca el trunk como caído y pone las ONUs en `offline` (generando un evento por ONU + evento `trunk_down`).

### 4.9 Restauración del enlace troncal
```bash
curl -X POST http://localhost:8080/trunk \
  -H "Content-Type: application/json" \
  -d '{"up": true}'
```

Efecto: restaura el trunk y vuelve a `online` las ONUs que habían quedado offline por la caída del troncal (genera eventos `onu_online` + `trunk_up`).

### 4.10 Simular LOS masivo (todas las ONUs)
```bash
curl -X POST http://localhost:8080/simulate/los \
  -H "Content-Type: application/json" \
  -d '{"reason":"mass_fiber_cut"}'
```

Solo una ONU:
```bash
curl -X POST http://localhost:8080/simulate/los \
  -H "Content-Type: application/json" \
  -d '{"port_id":"GPON0/1:2","reason":"splitter_issue"}'
```

### 4.11 Restaurar todas las ONUs
```bash
curl -X POST http://localhost:8080/simulate/restore \
  -H "Content-Type: application/json" \
  -d '{"reason":"maintenance_complete"}'
```

Solo una ONU:
```bash
curl -X POST http://localhost:8080/simulate/restore \
  -H "Content-Type: application/json" \
  -d '{"port_id":"GPON0/1:2","reason":"port_restored"}'
```

### 4.12 Reiniciar el laboratorio al estado inicial
```bash
curl -X POST http://localhost:8080/reset
```

## 5) Escenarios de prueba recomendados (para capturar alertas)

### Escenario A: corte de fibra en una cliente (LOS + recuperación)
```bash
curl -s http://localhost:8080/status
curl -X POST http://localhost:8080/onu/GPON0/1:1 -H "Content-Type: application/json" -d '{"status":"los","reason":"fiber_cut"}'
sleep 2
curl -X POST http://localhost:8080/onu/GPON0/1:1 -H "Content-Type: application/json" -d '{"status":"online","reason":"fiber_spliced"}'
```

### Escenario B: apagón en casa del cliente (dying_gasp)
```bash
curl -X POST http://localhost:8080/onu/GPON0/1:2 -H "Content-Type: application/json" -d '{"status":"dying_gasp","reason":"power_loss"}'
sleep 2
curl -X POST http://localhost:8080/onu/GPON0/1:2 -H "Content-Type: application/json" -d '{"status":"online","reason":"power_restored"}'
```

### Escenario C: degradación de señal óptica
```bash
curl -X POST http://localhost:8080/onu/GPON0/1:3 -H "Content-Type: application/json" -d '{"rx_power_dbm":-24.0}'
curl -X POST http://localhost:8080/onu/GPON0/1:3 -H "Content-Type: application/json" -d '{"rx_power_dbm":-27.5}'
curl -X POST http://localhost:8080/onu/GPON0/1:3 -H "Content-Type: application/json" -d '{"rx_power_dbm":-30.0}'
```

### Escenario D: caída de troncal (afecta a todas las ONUs)
```bash
curl -X POST http://localhost:8080/trunk -H "Content-Type: application/json" -d '{"up":false}'
sleep 3
curl -X POST http://localhost:8080/trunk -H "Content-Type: application/json" -d '{"up":true}'
```

### Escenario E: evento masivo (LOS en toda la PON)
```bash
curl -X POST http://localhost:8080/simulate/los -H "Content-Type: application/json" -d '{"reason":"pon_splitter_failure"}'
sleep 2
curl -X POST http://localhost:8080/simulate/restore -H "Content-Type: application/json" -d '{"reason":"splitter_replaced"}'
```

## 6) Equivalentes en PowerShell (Windows)

Consultar estado:
```powershell
Invoke-RestMethod http://localhost:8080/status | ConvertTo-Json -Depth 6
Invoke-RestMethod http://localhost:8080/events?limit=20 | ConvertTo-Json -Depth 6
```

Cambiar estado de una ONU (LOS):
```powershell
$body = @{ status = 'los'; reason = 'fiber_cut' } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://localhost:8080/onu/GPON0/1:1" -ContentType 'application/json' -Body $body
```

Restaurar ONU:
```powershell
$body = @{ status = 'online'; reason = 'fiber_restored' } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://localhost:8080/onu/GPON0/1:1" -ContentType 'application/json' -Body $body
```

Cambiar potencia RX:
```powershell
$body = @{ status = 'online'; rx_power_dbm = -28.5 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://localhost:8080/onu/GPON0/1:2" -ContentType 'application/json' -Body $body
```

Caída / subida de troncal:
```powershell
$body = @{ up = $false } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://localhost:8080/trunk" -ContentType 'application/json' -Body $body

$body = @{ up = $true } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://localhost:8080/trunk" -ContentType 'application/json' -Body $body
```

LOS masivo / restauración masiva:
```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:8080/simulate/los" -ContentType 'application/json' -Body '{"reason":"mass_fiber_cut"}'
Invoke-RestMethod -Method Post -Uri "http://localhost:8080/simulate/restore" -ContentType 'application/json' -Body '{"reason":"maintenance_complete"}'
```

Reset:
```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:8080/reset"
```

## 7) Formato de alerta emitida (lo que captura el sink)

Cada evento se envía como JSON por UDP al puerto `1162` (trap/alert) y como syslog por UDP `1514`.

Ejemplo (JSON de trap):
```json
{
  "source": "VSOL-V1600G1-LAB",
  "vendor": "VSOL",
  "model": "V1600G1",
  "event": "onu_los",
  "severity": "critical",
  "target": "GPON0/1:1",
  "detail": "SN=VSOL12340001 status=online->los rx=NonedBm reason=fiber_cut",
  "ts": 1797019300,
  "ts_iso": "2026-12-11T20:01:40+00:00",
  "sn": "VSOL12340001",
  "old_status": "online",
  "new_status": "los"
}
```

Tipos de evento emitidos:
- `olt_boot` (info) — simulador iniciado
- `onu_online` (clear) — ONU en línea / recuperada
- `onu_offline` (major) — ONU fuera de línea
- `onu_los` (critical) — pérdida de señal óptica
- `onu_dying_gasp` (critical) — ONT reportó pérdida de energía
- `onu_power_off` (major) — ONT apagada
- `onu_signal_change` (warning) — cambio de potencia RX
- `trunk_down` (critical) — caída de troncal
- `trunk_up` (clear) — troncal restaurada
- `lab_reset` (info) — reset del laboratorio

## 8) Notas / troubleshooting

- Si los contenedores no levantan, revisa logs: `podman logs olt-vsol-sim` y `podman logs monitor-event-sink`.
- El simulador instala `flask` al iniciar (requiere salida a internet la primera vez). El sink no instala dependencias.
- Si cambias código en `simulator/`, reinicia: `podman compose restart olt-sim` o `podman compose restart monitor-sink`.
- El puerto `8080` (API), `1162/udp` (traps) y `1514/udp` (syslog) quedan expuestos en el host.
- Para ver solo eventos JSON capturados: `Select-String "\[TRAP/ALERT\]\[json\]" .\logs\alerts.log`
## 9) Interfaz web (navegador)

También puedes usar la interfaz web incluida:

- URL: `http://localhost:8080/`

La pantalla tiene:
- **Columna izquierda**: parámetros para simular (selección de ONU, estado, potencia RX, motivo, troncal, acciones masivas/reset).
- **Columna derecha**: resultado JSON de la última acción y tabla de eventos registrados (se refresca automáticamente).

Esto usa la misma API del simulador, por lo que los eventos también se capturan en el sink (`podman logs -f monitor-event-sink` y `logs/alerts.log`).
