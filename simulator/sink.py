import json
import os
import socket
import threading
from datetime import datetime, timezone

LOG_FILE = os.getenv("LOG_FILE", "/logs/alerts.log")


def log_line(line: str):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    full = f"{ts} {line}"
    print(full, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(full + "\n")
    except Exception as e:
        print(f"[SINK] No se pudo escribir log: {e}", flush=True)


def handle_trap(data: bytes, addr):
    raw = data.decode(errors="replace")
    parsed = None
    try:
        parsed = json.loads(raw)
    except Exception:
        parsed = None
    if isinstance(parsed, dict):
        summary = (
            f"[TRAP/ALERT] from={addr[0]}:{addr[1]} event={parsed.get('event')} "
            f"severity={parsed.get('severity')} target={parsed.get('target')} "
            f"detail={parsed.get('detail')}"
        )
        log_line(summary)
        log_line("[TRAP/ALERT][json] " + json.dumps(parsed, ensure_ascii=False))
    else:
        log_line(f"[TRAP/ALERT] from={addr[0]}:{addr[1]} raw={raw}")


def handle_syslog(data: bytes, addr):
    raw = data.decode(errors="replace")
    log_line(f"[SYSLOG] from={addr[0]}:{addr[1]} msg={raw}")


def listen_udp(port, label, handler):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", port))
    log_line(f"[{label}] Escuchando en UDP :{port} ...")
    while True:
        data, addr = sock.recvfrom(8192)
        try:
            handler(data, addr)
        except Exception as e:
            log_line(f"[{label}] Error procesando mensaje de {addr}: {e}")


if __name__ == "__main__":
    log_line("[SINK] Iniciando monitor de eventos OLT/ONU")
    log_line(f"[SINK] Archivo de log: {LOG_FILE}")
    threading.Thread(target=listen_udp, args=(1162, "TRAP/ALERT", handle_trap), daemon=True).start()
    threading.Thread(target=listen_udp, args=(1514, "SYSLOG", handle_syslog), daemon=True).start()
    threading.Event().wait()