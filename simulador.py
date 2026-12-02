"""Tomada virtual. Integra potência por tempo monotônico e publica via MQTT."""

import json
import math
import sys
import time
import uuid
from threading import Event, RLock
from mqtt_base import PREFIXO, cliente, iniciar

device = sys.argv[1]
base = f"{PREFIXO}/{device}"
client = cliente("tomada-" + device)
client.will_set(base + "/status", "offline", qos=1, retain=True)
lock = RLock()
ligada = False
watts = float(sys.argv[2])
ultimo = time.monotonic()
potencia = 0.0
fase = sum(map(ord, device))
fim = Event()


def enviar(campo, valor, retido=False):
    client.publish(f"{base}/{campo}", valor, qos=1, retain=retido)


def medir():
    global ultimo, potencia
    agora = time.monotonic()
    wh = potencia * (agora - ultimo) / 3600
    ultimo = agora
    potencia = watts * (1 + 0.018 * math.sin(agora / 8 + fase)) if ligada else 0.0
    v = 127 + 0.9 * math.sin(agora / 12 + fase)
    if client.is_connected():
        pacote = dict(
            chave=uuid.uuid4().hex,
            ts=time.time(),
            w=round(potencia, 2),
            v=round(v, 2),
            a=round(potencia / v, 4),
            wh=round(wh, 8),
        )
        enviar("telemetria", json.dumps(pacote, separators=(",", ":")))


def conectado(client, userdata, flags, reason, properties):
    if reason.is_failure:
        return
    with lock:
        client.subscribe([(base + "/comando", 1), (base + "/config", 1)])
        enviar("estado", "ON" if ligada else "OFF", True)
        enviar("status", "online", True)
        medir()


def recebido(client, userdata, msg):
    global ligada, watts
    with lock:
        if msg.topic.endswith("/config"):
            try:
                novo = float(msg.payload)
                if 1 <= novo <= 5000:
                    medir()
                    watts = novo
            except ValueError:
                pass
        elif msg.payload in (b"ON", b"OFF"):
            ligada = msg.payload == b"ON"
            medir()
            enviar("estado", "ON" if ligada else "OFF", True)


client.on_connect = conectado
client.on_message = recebido
iniciar(client)
try:
    while not fim.wait(2):
        with lock:
            medir()
except KeyboardInterrupt:
    pass
finally:
    if client.is_connected():
        enviar("status", "offline", True)
    client.disconnect()
    client.loop_stop()
