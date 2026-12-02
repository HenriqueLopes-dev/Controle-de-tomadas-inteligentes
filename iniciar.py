"""Inicia a demonstração local e permite simular uma queda da tomada Sala."""

import os
from pathlib import Path
import sqlite3
from threading import Event, Thread
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser

PASTA = Path(__file__).resolve().parent
PORTA_MQTT = 18884


def localizar_mosquitto():
    caminho = shutil.which("mosquitto")
    if caminho:
        return caminho
    for variavel in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        pasta = os.environ.get(variavel)
        if pasta:
            candidato = Path(pasta) / "mosquitto" / "mosquitto.exe"
            if candidato.is_file():
                return str(candidato)
    raise RuntimeError("Instale o Eclipse Mosquitto para Windows. Veja LEIA-ME.txt.")


def aguardar(processo, verificar):
    for _ in range(80):
        if processo.poll() is not None:
            raise RuntimeError(
                "Um serviço encerrou durante a inicialização. Consulte os arquivos em logs."
            )
        try:
            with verificar():
                return
        except OSError:
            time.sleep(0.15)
    raise RuntimeError("Tempo de inicialização excedido. Consulte os arquivos em logs.")


def main():
    broker = localizar_mosquitto()
    with socket.socket() as teste:
        try:
            teste.bind(("127.0.0.1", PORTA_MQTT))
        except OSError:
            teste.bind(("127.0.0.1", 0))
        porta_mqtt = teste.getsockname()[1]
    logs = PASTA / "logs"
    logs.mkdir(exist_ok=True)
    ambiente = dict(
        os.environ,
        MQTT_HOST="127.0.0.1",
        MQTT_PORT=str(porta_mqtt),
        WEB_HOST="127.0.0.1",
        DADOS=str(PASTA / "dados"),
    )
    pronto = tempfile.TemporaryDirectory()
    porta_http = Path(pronto.name) / "porta.txt"
    ambiente["PAINEL_PORTA_ARQUIVO"] = str(porta_http)
    processos = []

    def iniciar(nome, *argumentos):
        with (logs / (nome + ".log")).open("ab") as log:
            processo = subprocess.Popen(
                argumentos,
                cwd=PASTA,
                env=ambiente,
                stdout=log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
            )
        processos.append(processo)
        return processo

    try:
        conf = Path(pronto.name) / "mosquitto.conf"
        conf.write_text(
            f"listener {porta_mqtt} 127.0.0.1\nallow_anonymous true\npersistence false\n",
            encoding="ascii",
        )
        mosquitto = iniciar("broker", broker, "-c", str(conf))
        aguardar(
            mosquitto, lambda: socket.create_connection(("127.0.0.1", porta_mqtt), 1)
        )
        painel = iniciar("painel", sys.executable, "app.py")
        aguardar(painel, lambda: porta_http.open(encoding="ascii"))
        url = "http://127.0.0.1:" + porta_http.read_text(encoding="ascii")
        aguardar(
            painel, lambda: urllib.request.urlopen(url + "/api/tomadas", timeout=1)
        )
        print(f"Painel: {url}\nPressione Enter nesta janela para encerrar.", flush=True)
        webbrowser.open(url)
        fim = Event()

        def aguardar_saida():
            try:
                input()
            except EOFError:
                pass
            fim.set()

        Thread(target=aguardar_saida, daemon=True).start()
        tomadas = {}
        versoes = {}
        with sqlite3.connect(PASTA / "dados" / "tomadas.db") as cadastro:
            while not fim.is_set():
                if painel.poll() is not None or mosquitto.poll() is not None:
                    raise RuntimeError(
                        "Um serviço encerrou. Consulte os registros em logs."
                    )
                for device, watts, ativo, versao in cadastro.execute(
                    "SELECT p.id,p.watts,p.ativo,r.versao FROM pontos p LEFT JOIN reais r ON p.id=r.id"
                ):
                    anterior = tomadas.get(device)
                    rodando = anterior is not None and anterior.poll() is None
                    if rodando and versoes.get(device) != versao:
                        anterior.kill()
                        anterior.wait()
                        rodando = False
                    if ativo and not rodando:
                        versoes[device] = versao
                        tomadas[device] = iniciar(
                            "tomada-" + device,
                            sys.executable,
                            "tomada_real.py" if versao else "simulador.py",
                            device,
                            str(watts),
                        )
                    elif not ativo and rodando:
                        anterior.kill()
                        anterior.wait()
                fim.wait(0.5)
    finally:
        for processo in reversed(processos):
            if processo.poll() is None:
                processo.terminate()
                try:
                    processo.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    processo.kill()
                    processo.wait()

        pronto.cleanup()


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        pass
    except (OSError, RuntimeError) as erro:
        sys.exit(str(erro))
