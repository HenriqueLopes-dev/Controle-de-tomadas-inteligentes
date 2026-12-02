import csv
import io
import json
import os
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import RLock, Thread
from urllib.parse import urlparse, parse_qs

import programacao
from conexao_real import salvar
from modelo import grade, redimensionar, serie, janela
from mqtt_base import PREFIXO, cliente, iniciar
from modelo import db, rows, ponto, ambiente, energia, numero, texto

lock = RLock()
vivo = {}
eventos = deque(maxlen=150)
tentativas = {}
broker = False
mqtt = cliente("central-residencial")


def conectado(c, u, flags, reason, props):
    global broker
    with lock:
        broker = not reason.is_failure
        vivo.clear()
        tentativas.clear()
        if broker:
            c.subscribe(PREFIXO + "/+/+", qos=1)
            for d in rows(
                "SELECT id,watts FROM pontos WHERE id NOT IN (SELECT id FROM reais)"
            ):
                configurar(d["id"], d["watts"])


def desconectado(*args):
    global broker
    with lock:
        broker = False
        vivo.clear()
        tentativas.clear()


def configurar(i, w):
    mqtt.publish(f"{PREFIXO}/{i}/config", str(w), qos=1, retain=True)


def recebido(c, u, msg):
    partes = msg.topic.split("/")
    if len(partes) != 4 or len(msg.payload) > 2048:
        return
    i, campo = partes[-2:]
    valor = msg.payload.decode(errors="replace")
    with lock:
        if not db.execute("SELECT 1 FROM pontos WHERE id=?", (i,)).fetchone():
            return
        dado = vivo.setdefault(i, {})
        if campo == "telemetria":
            try:
                obj = json.loads(valor)
                chave = texto(obj["chave"], 64)
                w, v, a, wh = [
                    numero(obj[k], 0, m)
                    for k, m in (("w", 6000), ("v", 300), ("a", 100), ("wh", 100000))
                ]
                ts = numero(obj["ts"], 0, time.time() + 60)
            except (ValueError, KeyError, TypeError):
                return
            with db:
                cursor = db.execute(
                    "INSERT OR IGNORE INTO leituras(chave,device,ts,w,v,a,wh) VALUES(?,?,?,?,?,?,?)",
                    (i + "/" + chave, i, ts, w, v, a, wh),
                )
            if not cursor.rowcount:
                return
            dado.update(w=w, v=v, a=a, ts=ts)
        elif campo == "estado" and valor in ("ON", "OFF"):
            dado["estado"] = valor
            dado["_confirmado"] = time.monotonic()
        elif campo == "status" and valor in ("online", "offline"):
            dado["status"] = valor
            if valor == "offline":
                tentativas.pop(i, None)
        elif campo == "diagnostico":
            dado["diagnostico"] = valor[:180]
        eventos.appendleft(
            dict(
                ts=time.time(),
                topic=msg.topic,
                payload=valor,
                qos=msg.qos,
                retido=msg.retain,
            )
        )


def resumo():
    pontos = rows("SELECT * FROM pontos ORDER BY rowid")
    reais = {
        r["id"]: r for r in rows("SELECT id,host,porta,topico,tls,usuario FROM reais")
    }
    regras = {r["id"]: r for r in rows("SELECT * FROM programacoes")}
    for d in pontos:
        d["programacao"] = regras.get(d["id"])
        d["real"] = reais.get(d["id"])
        d.update(vivo.get(d["id"], {}))
        d.pop("_confirmado", None)
    return dict(
        agora=time.time(),
        broker=broker,
        tomadas=pontos,
        ambientes=rows("SELECT * FROM ambientes ORDER BY rowid"),
        ajustes=rows("SELECT tarifa,casa FROM ajustes")[0],
        energia=energia(),
        grade=grade(),
    )


def escrever(rota, d):
    i = d.get("id")
    if (
        rota in ("comando", "simular", "editar", "programar", "cancelar-programacao")
        and not db.execute("SELECT 1 FROM pontos WHERE id=?", (i,)).fetchone()
    ):
        raise ValueError("Tomada desconhecida.")
    real = db.execute("SELECT 1 FROM reais WHERE id=?", (i,)).fetchone()
    if rota in ("real", "editar-real"):
        if rota == "editar-real" and not real:
            raise ValueError("Tomada real desconhecida.")
        ponto(dict(d, watts=1), rota == "real")
        salvar(d)
    elif rota == "grade":
        redimensionar(d)
    elif rota in ("tomadas", "editar"):
        ponto(d, rota == "tomadas")
        if broker and not real:
            configurar(i, d["watts"])
    elif rota == "ambiente":
        ambiente(d)
    elif rota == "esvaziar":
        db.execute("UPDATE pontos SET ambiente=NULL")
        db.execute("DELETE FROM ambientes")
    elif rota == "remover-ambiente":
        db.execute("UPDATE pontos SET ambiente=NULL WHERE ambiente=?", (i,))
        db.execute("DELETE FROM ambientes WHERE id=?", (i,))
    elif rota == "ajustes":
        db.execute(
            "UPDATE ajustes SET casa=?,tarifa=?",
            (texto(d.get("casa")), numero(d.get("tarifa"), 0, 100)),
        )
    elif rota == "simular":
        if real:
            raise ValueError(
                "O dispositivo físico informa sua disponibilidade via MQTT."
            )
        ativo = numero(d.get("ativo"), 0, 1, True)
        db.execute("UPDATE pontos SET ativo=? WHERE id=?", (ativo, i))
    elif rota == "programar":
        programacao.salvar(d, broker and vivo.get(i, {}).get("status") == "online")
        tentativas.pop(i, None)
    elif rota == "cancelar-programacao":
        remover_programacao(i)
    elif rota == "comando":
        estado = d.get("estado")
        if estado not in ("ON", "OFF"):
            raise ValueError("Comando inválido.")
        if not broker or vivo.get(i, {}).get("status") != "online":
            raise ValueError("A tomada está offline.")
        if mqtt.publish(f"{PREFIXO}/{i}/comando", estado, qos=1).rc:
            raise ValueError("O broker está indisponível.")
        remover_programacao(i)
    else:
        raise ValueError("Operação desconhecida.")


def remover_programacao(i):
    db.execute("DELETE FROM programacoes WHERE id=?", (i,))
    tentativas.pop(i, None)


def executar_programacoes():
    while True:
        with lock, db:
            if broker:
                for regra in rows("SELECT * FROM programacoes"):
                    i = regra["id"]
                    dado = vivo.get(i, {})
                    if dado.get("status") != "online":
                        continue
                    alvo, final = programacao.objetivo(regra, time.time())
                    if alvo is None:
                        continue
                    anterior, envio = tentativas.get(i, (None, 0))
                    confirmado = (
                        dado.get("estado") == alvo
                        and dado.get("_confirmado", 0) >= envio
                    )
                    if anterior == alvo and confirmado:
                        if final:
                            remover_programacao(i)
                        continue
                    instante = time.monotonic()
                    if anterior != alvo or instante - envio >= 5:
                        if (
                            mqtt.publish(
                                f"{PREFIXO}/{i}/comando", alvo, qos=0, retain=False
                            ).rc
                            == 0
                        ):
                            tentativas[i] = (alvo, instante)
        time.sleep(0.25)


class Painel(BaseHTTPRequestHandler):
    def enviar(self, obj, tipo="application/json", status=200):
        body = (
            obj
            if isinstance(obj, bytes)
            else json.dumps(obj, ensure_ascii=False).encode()
        )
        self.send_response(status)
        self.send_header("Content-Type", tipo + "; charset=utf-8")
        if tipo == "text/csv":
            self.send_header(
                "Content-Disposition", 'attachment; filename="leituras.csv"'
            )
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        arquivos = {
            "/": ("painel.html", "text/html"),
            "/ui.js": ("ui.js", "text/javascript"),
            "/estilo.css": ("estilo.css", "text/css"),
        }
        if url.path in arquivos:
            nome, tipo = arquivos[url.path]
            return self.enviar(Path(__file__).with_name(nome).read_bytes(), tipo)
        with lock:
            if url.path == "/api/tomadas":
                dados = resumo()
            elif url.path == "/api/eventos":
                dados = list(eventos)
            elif url.path == "/api/serie":
                try:
                    dados = serie(parse_qs(url.query))
                except (ValueError, OverflowError, OSError):
                    return self.enviar(
                        {"erro": "Confira a data e o intervalo de horas."}, status=400
                    )
            elif url.path in ("/api/historico", "/leituras.csv"):
                i = parse_qs(url.query).get("id", [""])[0]
                if url.path == "/api/historico":
                    dados = rows(
                        "SELECT ts,w,v,a FROM leituras WHERE device=? ORDER BY seq DESC LIMIT 90",
                        (i,),
                    )[::-1]
                else:
                    f = io.StringIO()
                    w = csv.writer(f, delimiter=";")
                    w.writerow(
                        [
                            "Tomada",
                            "Data e hora local",
                            "Potência (W)",
                            "Tensão (V)",
                            "Corrente (A)",
                            "Energia do intervalo (Wh)",
                        ]
                    )
                    sql = "SELECT device,datetime(ts,'unixepoch','localtime'),w,v,a,wh FROM leituras WHERE 1=1"
                    args = []
                    q = parse_qs(url.query)
                    if "periodo" in q:
                        try:
                            limites = janela(q)
                        except (ValueError, OverflowError):
                            return self.enviar(
                                {"erro": "Período inválido."}, status=400
                            )
                        sql += " AND ts>=? AND ts<?"
                        args.extend((limites[0].timestamp(), limites[-1].timestamp()))
                    if i:
                        sql += " AND device=?"
                        args.append(i)
                    for r in db.execute(sql + " ORDER BY ts", args):
                        w.writerow(
                            [r[0], r[1], *[str(n).replace(".", ",") for n in r[2:]]]
                        )
                    return self.enviar(f.getvalue().encode("utf-8-sig"), "text/csv")
            else:
                return self.enviar({"erro": "Página desconhecida."}, status=404)
        self.enviar(dados)

    def do_POST(self):
        try:
            host = self.headers.get("Host", "")
            origem = self.headers.get("Origin")
            if host.split(":")[0].lower() not in ("127.0.0.1", "localhost") or (
                origem and origem != "http://" + host
            ):
                return self.enviar({"erro": "Origem inválida."}, status=403)
            n = int(self.headers.get("Content-Length", 0))
            if (
                self.headers.get_content_type() != "application/json"
                or not 0 < n <= 4096
            ):
                raise ValueError("Requisição inválida.")
            d = json.loads(self.rfile.read(n))
            if not isinstance(d, dict) or not self.path.startswith("/api/"):
                raise ValueError("Operação inválida.")
            with lock, db:
                escrever(self.path[5:], d)
        except (ValueError, TypeError) as e:
            return self.enviar({"erro": str(e)}, status=400)
        self.enviar({"ok": True})


if __name__ == "__main__":
    mqtt.on_connect = conectado
    mqtt.on_disconnect = desconectado
    mqtt.on_message = recebido
    iniciar(mqtt)
    Thread(target=executar_programacoes, daemon=True).start()
    try:
        servidor = ThreadingHTTPServer(("127.0.0.1", 8080), Painel)
    except OSError:
        servidor = ThreadingHTTPServer(("127.0.0.1", 0), Painel)
    if caminho := os.getenv("PAINEL_PORTA_ARQUIVO"):
        porta = Path(caminho)
        tmp = porta.with_suffix(".tmp")
        tmp.write_text(str(servidor.server_port))
        tmp.replace(porta)
    servidor.serve_forever()
