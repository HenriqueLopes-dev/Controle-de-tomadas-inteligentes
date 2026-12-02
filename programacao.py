"""Regras de tempo avaliadas pelo backend no horário local do computador."""

from datetime import datetime, timedelta
import re
import time

from modelo import db, numero

db.execute("""CREATE TABLE IF NOT EXISTS programacoes(
    id TEXT PRIMARY KEY, modo TEXT NOT NULL, inicio REAL, fim REAL,
    ligar TEXT, desligar TEXT, data TEXT)""")


def horario(valor):
    if not isinstance(valor, str) or not re.fullmatch(
        r"(?:[01]\d|2[0-3]):[0-5]\d", valor
    ):
        raise ValueError("Informe um horário entre 00:00 e 23:59.")
    return valor


def salvar(d, online, agora=None):
    agora = time.time() if agora is None else agora
    modo = d.get("modo")
    inicio = fim = ligar = desligar = data = None
    if modo == "timer":
        if not online:
            raise ValueError("Conecte a tomada antes de iniciar o timer.")
        duracao = numero(d.get("segundos"), 1, 365 * 86400, True)
        inicio, fim = agora, agora + duracao
    elif modo in ("diario", "unico"):
        ligar = horario(d.get("ligar"))
        desligar = horario(d.get("desligar"))
        if ligar == desligar:
            raise ValueError("Escolha horários diferentes para ligar e desligar.")
        if modo == "unico":
            data = d.get("data")
            try:
                a = datetime.fromisoformat(data + "T" + ligar)
                b = datetime.fromisoformat(data + "T" + desligar)
                if b < a:
                    b += timedelta(days=1)
                inicio, fim = a.timestamp(), b.timestamp()
            except (TypeError, ValueError, OSError, OverflowError):
                raise ValueError("Selecione uma data válida.") from None
            if fim <= agora:
                raise ValueError("Esse intervalo já terminou. Confira a data.")
    else:
        raise ValueError("Escolha o tipo de programação.")
    db.execute(
        "INSERT OR REPLACE INTO programacoes VALUES(?,?,?,?,?,?,?)",
        (d["id"], modo, inicio, fim, ligar, desligar, data),
    )


def objetivo(regra, agora):
    """Devolve o estado esperado e se é o desligamento final."""
    if regra["modo"] == "diario":
        hora = datetime.fromtimestamp(agora).strftime("%H:%M")
        a, b = regra["ligar"], regra["desligar"]
        dentro = a <= hora < b if a < b else hora >= a or hora < b
        return ("ON" if dentro else "OFF"), False
    if agora >= regra["fim"]:
        return "OFF", True
    if agora >= regra["inicio"]:
        return "ON", False
    return None, False
