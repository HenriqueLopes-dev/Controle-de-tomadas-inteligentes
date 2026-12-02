"""Ponte entre uma tomada Tasmota de um relé e o broker interno do painel."""

import hashlib
import json
import math
import sys
import time
import threading
import uuid
from mqtt_base import cliente, iniciar, PREFIXO
from conexao_real import segredo, db

device = sys.argv[1]
cfg = dict(db.execute("SELECT * FROM reais WHERE id=?", (device,)).fetchone())
base = f"{PREFIXO}/{device}"
topic = cfg["topico"]
local = cliente("ponte-" + device)
externo = cliente("circuito-" + uuid.uuid4().hex[:16])
local.will_set(base + "/status", "offline", 1, True)
if cfg["usuario"]:
    externo.username_pw_set(cfg["usuario"], segredo(cfg["segredo"], True))
if cfg["tls"]:
    externo.tls_set()
estado = None
presente = False
diagnostico = "Conectando ao broker da tomada"
contador = None
lock = threading.RLock()


def publicar(chave, valor, retido=True):
    local.publish(base + "/" + chave, valor, qos=1, retain=retido)


def status():
    publicar("status", "online" if presente else "offline")
    publicar("diagnostico", diagnostico)
    if presente and estado:
        publicar("estado", estado)


def conexao_local(c, u, f, r, p):
    if not r.is_failure:
        with lock:
            c.subscribe(base + "/comando", qos=1)
            status()


def comando(c, u, m):
    with lock:
        if (
            presente
            and externo.is_connected()
            and not m.retain
            and m.payload in (b"ON", b"OFF")
        ):
            externo.publish(f"cmnd/{topic}/POWER", m.payload, qos=0, retain=False)


def conexao_externa(c, u, f, r, p):
    global diagnostico
    with lock:
        if r.is_failure:
            diagnostico = "Conexão recusada: " + str(r)
        else:
            diagnostico = "Broker conectado. Aguardando resposta da tomada."
            c.subscribe(
                [
                    (f"stat/{topic}/POWER", 1),
                    (f"tele/{topic}/LWT", 1),
                    (f"tele/{topic}/SENSOR", 1),
                    (f"tele/{topic}/STATE", 1),
                ]
            )
            # Payload vazio consulta o estado do relé.
            c.publish(f"cmnd/{topic}/POWER", b"", qos=0)
        status()


def falha(c, u):
    global diagnostico
    with lock:
        diagnostico = "Broker inacessível. Confira endereço, porta e TLS."
        status()


def desconexao(c, u, f, r, p):
    global presente, estado, diagnostico, contador
    with lock:
        presente = False
        estado = None
        contador = None
        diagnostico = "Conexão com o broker da tomada interrompida."
        status()


def mensagem(c, u, m):
    global presente, estado, diagnostico, contador
    if len(m.payload) > 32768:
        return
    valor = m.payload.decode(errors="replace")
    chave = m.topic.split("/")[-1]
    with lock:
        if chave == "LWT":
            if valor.lower() not in ("online", "offline"):
                return
            presente = valor.lower() == "online"
            if not presente:
                estado = None
                contador = None
            else:
                c.publish(f"cmnd/{topic}/POWER", b"")
        elif chave in ("POWER", "STATE"):
            try:
                potencia = valor if chave == "POWER" else json.loads(valor)["POWER"]
            except (TypeError, ValueError, KeyError):
                return
            if potencia not in ("ON", "OFF"):
                return
            if m.retain and not presente:
                return
            estado = potencia
            presente = True
        elif chave == "SENSOR":
            if m.retain:
                return
            try:
                obj = json.loads(valor)
                e = obj["ENERGY"]
                w, v, a, total = [
                    float(e[k]) for k in ("Power", "Voltage", "Current", "Total")
                ]
                if not all(math.isfinite(n) and n >= 0 for n in (w, v, a, total)):
                    return
            except (KeyError, TypeError, ValueError):
                return
            # O primeiro total forma a referência; reinício do contador não gera consumo negativo.
            wh = max(0, total - contador) * 1000 if contador is not None else 0
            contador = total
            presente = True
            ident = (
                hashlib.sha256(m.payload).hexdigest()
                if obj.get("Time")
                else uuid.uuid4().hex
            )
            publicar(
                "telemetria",
                json.dumps(dict(chave=ident, ts=time.time(), w=w, v=v, a=a, wh=wh)),
                False,
            )
        diagnostico = "Tomada conectada" if presente else "Tomada offline"
        status()


local.on_connect = conexao_local
local.on_message = comando
externo.on_connect = conexao_externa
externo.on_connect_fail = falha
externo.on_disconnect = desconexao
externo.on_message = mensagem
iniciar(local)
externo.connect_async(cfg["host"], cfg["porta"], keepalive=30)
externo.loop_start()
threading.Event().wait()
