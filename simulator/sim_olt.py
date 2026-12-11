import json
import os
import socket
import time
from datetime import datetime, timezone
from flask import Flask, jsonify, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)
SINK_IP = os.getenv("SINK_IP", "172.29.0.20")
TRAP_PORT = int(os.getenv("TRAP_PORT", "1162"))
SYSLOG_PORT = int(os.getenv("SYSLOG_PORT", "1514"))

state = {
    "olt_name": "VSOL-V1600G1-LAB",
    "model": "V1600G1",
    "vendor": "VSOL",
    "trunk_up": True,
    "onus": {
        "GPON0/1:1": {
            "sn": "VSOL12340001",
            "status": "online",  # online | offline | los | dying_gasp | power_off
            "rx_power_dbm": -18.4,
            "tx_power_dbm": 2.1,
            "vlan": 100,
            "description": "ONT-Cliente-1",
        },
        "GPON0/1:2": {
            "sn": "VSOL12340002",
            "status": "online",
            "rx_power_dbm": -20.1,
            "tx_power_dbm": 2.0,
            "vlan": 101,
            "description": "ONT-Cliente-2",
        },
        "GPON0/1:3": {
            "sn": "VSOL12340003",
            "status": "online",
            "rx_power_dbm": -19.2,
            "tx_power_dbm": 2.2,
            "vlan": 102,
            "description": "ONT-Cliente-3",
        },
    },
}

event_log = []  # recent events (in-memory, capped)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _record(event):
    event["ts_iso"] = _now()
    event_log.append(event)
    if len(event_log) > 200:
        del event_log[: len(event_log) - 200]


def send_syslog(severity: int, message: str):
    # RFC 3164 basico: <PRI>TIMESTAMP HOST TAG: MSG
    pri = 16 * 8 + severity  # facility local0 (16)
    ts = datetime.now().strftime("%b %d %H:%M:%S")
    payload = f"<{pri}>{ts} {state['olt_name']} OLT_ALARM: {message}".encode("utf-8", errors="replace")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.sendto(payload, (SINK_IP, SYSLOG_PORT))


def send_trap_payload(event_type: str, target: str, detail: str, severity: str = "major", extra=None):
    msg = {
        "source": state["olt_name"],
        "vendor": state["vendor"],
        "model": state["model"],
        "event": event_type,
        "severity": severity,
        "target": target,
        "detail": detail,
        "ts": int(time.time()),
        "ts_iso": _now(),
    }
    if extra:
        msg.update(extra)
    data = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.sendto(data, (SINK_IP, TRAP_PORT))

    syslog_sev = {"critical": 2, "major": 3, "minor": 4, "warning": 4, "info": 6, "clear": 5}.get(severity, 5)
    send_syslog(syslog_sev, f"{event_type} severity={severity} target={target} {detail}")
    _record(msg)
    print(f"[EVENT] {event_type} {target} {detail}", flush=True)
    return msg


def _apply_onu_status(port_id, onu, new_status, reason=None):
    old = onu["status"]
    onu["status"] = new_status
    # Simulate optical levels by status
    if new_status == "online":
        if onu.get("rx_power_dbm") is None or onu["rx_power_dbm"] < -35:
            # restore last known power if available, else default
            onu["rx_power_dbm"] = onu.pop("last_rx_power_dbm", None) or -19.0
        onu.pop("last_rx_power_dbm", None)
    elif new_status in ("los", "offline", "power_off", "dying_gasp"):
        if onu.get("rx_power_dbm") is not None:
            onu["last_rx_power_dbm"] = onu.get("rx_power_dbm")
        onu["rx_power_dbm"] = None

    severity_map = {
        "online": "clear",
        "offline": "major",
        "los": "critical",
        "dying_gasp": "critical",
        "power_off": "major",
    }
    event = "onu_online" if new_status == "online" else f"onu_{new_status}"
    rx_display = onu.get("rx_power_dbm")
    detail = f"SN={onu['sn']} status={old}->{new_status} rx={rx_display}dBm"
    if reason:
        detail += f" reason={reason}"
    return send_trap_payload(event, port_id, detail, severity=severity_map.get(new_status, "major"),
                             extra={"sn": onu["sn"], "old_status": old, "new_status": new_status})


@app.get("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "olt-sim", "olt": state["olt_name"]})


@app.get("/status")
def get_status():
    return jsonify(state)


@app.get("/events")
def get_events():
    limit = int(request.args.get("limit", "50"))
    return jsonify({"count": len(event_log), "events": event_log[-limit:]})


@app.get("/onus")
def list_onus():
    return jsonify(state["onus"])


@app.post("/onu/<path:port_id>")
def update_onu(port_id):
    if port_id not in state["onus"]:
        return jsonify({"error": "ONU no encontrada", "known": list(state["onus"].keys())}), 404
    data = request.get_json(force=True, silent=True) or {}
    onu = state["onus"][port_id]

    if "rx_power_dbm" in data and data["rx_power_dbm"] is not None:
        onu["rx_power_dbm"] = float(data["rx_power_dbm"])

    if "status" in data:
        new_status = str(data["status"]).lower()
        allowed = {"online", "offline", "los", "dying_gasp", "power_off"}
        if new_status not in allowed:
            return jsonify({"error": "status invalido", "allowed": sorted(allowed)}), 400
        event = _apply_onu_status(port_id, onu, new_status, reason=data.get("reason"))
        return jsonify({"ok": True, "onu": onu, "event": event})

    # power-only update (e.g. signal degradation) -> warning event
    if "rx_power_dbm" in data:
        event = send_trap_payload(
            "onu_signal_change", port_id,
            f"SN={onu['sn']} RX={onu['rx_power_dbm']}dBm",
            severity="warning",
            extra={"sn": onu["sn"], "rx_power_dbm": onu["rx_power_dbm"]},
        )
        return jsonify({"ok": True, "onu": onu, "event": event})

    return jsonify({"ok": True, "onu": onu, "note": "sin cambios"})


@app.post("/trunk")
def set_trunk():
    data = request.get_json(force=True, silent=True) or {}
    up = bool(data.get("up", True))
    prev = state["trunk_up"]
    state["trunk_up"] = up

    affected = []
    if not up:
        for port_id, onu in state["onus"].items():
            if onu["status"] != "offline":
                onu["previous_status_before_trunk_down"] = onu["status"]
                _apply_onu_status(port_id, onu, "offline", reason="trunk_down")
                affected.append(port_id)
    else:
        # restore ONUs that were taken down by trunk failure
        for port_id, onu in state["onus"].items():
            prev_status = onu.pop("previous_status_before_trunk_down", None)
            if onu["status"] == "offline" and (prev_status is not None or not prev):
                restore_to = prev_status if prev_status and prev_status != "offline" else "online"
                _apply_onu_status(port_id, onu, restore_to, reason="trunk_up_restore")
                affected.append(port_id)

    event = "trunk_up" if up else "trunk_down"
    severity = "clear" if up else "critical"
    if up:
        detail = f"Enlace troncal operativo; ONUs restauradas={len(affected)}"
    else:
        detail = f"Caida de troncal detectada; ONUs afectadas={len(affected)}"
    trunk_event = send_trap_payload(event, "UPLINK-GE0/1", detail, severity=severity,
                                    extra={"previous_trunk_up": prev, "affected_onus": affected})
    return jsonify({"ok": True, "trunk_up": state["trunk_up"], "affected_onus": affected, "event": trunk_event})


@app.post("/simulate/los")
def simulate_los():
    # convenience: simulate LOS on all ONUs (or a specific one)
    data = request.get_json(force=True, silent=True) or {}
    target = data.get("port_id")
    targets = [target] if target else list(state["onus"].keys())
    results = []
    for port_id in targets:
        onu = state["onus"].get(port_id)
        if not onu:
            return jsonify({"error": f"ONU no encontrada: {port_id}"}), 404
        results.append(_apply_onu_status(port_id, onu, "los", reason=data.get("reason", "simulated_los")))
    return jsonify({"ok": True, "events": results})


@app.post("/simulate/restore")
def simulate_restore():
    data = request.get_json(force=True, silent=True) or {}
    target = data.get("port_id")
    targets = [target] if target else list(state["onus"].keys())
    results = []
    for port_id in targets:
        onu = state["onus"].get(port_id)
        if not onu:
            return jsonify({"error": f"ONU no encontrada: {port_id}"}), 404
        results.append(_apply_onu_status(port_id, onu, "online", reason=data.get("reason", "simulated_restore")))
    return jsonify({"ok": True, "events": results})


@app.post("/reset")
def reset():
    state["trunk_up"] = True
    defaults = {
        "GPON0/1:1": (-18.4, "ONT-Cliente-1", "VSOL12340001", 100),
        "GPON0/1:2": (-20.1, "ONT-Cliente-2", "VSOL12340002", 101),
        "GPON0/1:3": (-19.2, "ONT-Cliente-3", "VSOL12340003", 102),
    }
    for port_id, (rx, desc, sn, vlan) in defaults.items():
        state["onus"][port_id] = {
            "sn": sn, "status": "online", "rx_power_dbm": rx, "tx_power_dbm": 2.0,
            "vlan": vlan, "description": desc,
        }
    event = send_trap_payload("lab_reset", "OLT", "Estado del laboratorio reiniciado", severity="info")
    return jsonify({"ok": True, "state": state, "event": event})


if __name__ == "__main__":
    print(f"[OLT-SIM] Iniciando {state['olt_name']} ({state['model']})", flush=True)
    print(f"[OLT-SIM] Sink UDP -> {SINK_IP} trap:{TRAP_PORT} syslog:{SYSLOG_PORT}", flush=True)
    print(f"[OLT-SIM] API en 0.0.0.0:8080", flush=True)
    # Emit startup event
    try:
        send_trap_payload("olt_boot", "OLT", "Simulador OLT iniciado", severity="info")
    except Exception as e:
        print(f"[OLT-SIM] No se pudo enviar evento de arranque: {e}", flush=True)
    app.run(host="0.0.0.0", port=8080)