"""Persistência da planta e das amostras de energia."""

from datetime import date, datetime, timedelta
from pathlib import Path
import os
import sqlite3
import re
import math
import uuid

PASTA = Path(os.getenv("DADOS", "dados"))
PASTA.mkdir(exist_ok=True)
db = sqlite3.connect(PASTA / "tomadas.db", check_same_thread=False)
db.row_factory = sqlite3.Row
db.execute("PRAGMA journal_mode=WAL")
db.executescript("""
CREATE TABLE IF NOT EXISTS ambientes(
 id TEXT PRIMARY KEY, nome TEXT, tipo TEXT, x INT, y INT, w INT, h INT);
CREATE TABLE IF NOT EXISTS pontos(
 id TEXT PRIMARY KEY, nome TEXT, ambiente TEXT, x REAL, y REAL, watts REAL, ativo INT DEFAULT 1);
CREATE TABLE IF NOT EXISTS leituras(
 seq INTEGER PRIMARY KEY, chave TEXT UNIQUE, device TEXT, ts REAL, w REAL, v REAL, a REAL, wh REAL);
CREATE INDEX IF NOT EXISTS leituras_device_ts ON leituras(device,ts);
CREATE INDEX IF NOT EXISTS leituras_ts ON leituras(ts);
CREATE TABLE IF NOT EXISTS ajustes(id INTEGER PRIMARY KEY, tarifa REAL, casa TEXT);
""")
if not db.execute("SELECT 1 FROM ajustes").fetchone():
    with db:
        db.execute("INSERT INTO ajustes VALUES(1,0.90,'Minha residência')")
        db.executemany(
            "INSERT INTO ambientes VALUES(?,?,?,?,?,?,?)",
            [
                ("sala", "Sala de estar", "sala", 0, 0, 7, 5),
                ("cozinha", "Cozinha", "cozinha", 7, 0, 5, 4),
                ("quarto", "Quarto", "quarto", 0, 5, 7, 3),
                ("estudio", "Escritório", "escritorio", 7, 4, 5, 4),
            ],
        )
        db.executemany(
            "INSERT INTO pontos VALUES(?,?,?,?,?,?,1)",
            [
                ("sala", "Televisor", "sala", 72, 66, 110),
                ("cafeteira", "Cafeteira", "cozinha", 68, 67, 850),
                ("abajur", "Abajur", "quarto", 78, 55, 12),
                ("laboratorio", "Computador", "estudio", 70, 62, 240),
            ],
        )
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tomadas'"
        ).fetchone():
            for i, n in db.execute("SELECT id,nome FROM tomadas").fetchall():
                if db.execute("SELECT 1 FROM pontos WHERE id=?", (i,)).fetchone():
                    db.execute("UPDATE pontos SET nome=? WHERE id=?", (n, i))
                else:
                    db.execute(
                        "INSERT INTO pontos VALUES(?,?,NULL,50,50,100,1)", (i, n)
                    )


def rows(sql, args=()):
    return [dict(r) for r in db.execute(sql, args)]


def texto(v, lim=60):
    if not isinstance(v, str) or not 1 <= len(v.strip()) <= lim:
        raise ValueError("Preencha o nome dentro do limite indicado.")
    return v.strip()


def numero(v, baixo, alto, inteiro=False):
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        or not baixo <= v <= alto
        or (inteiro and v != int(v))
    ):
        raise ValueError(f"Informe um valor entre {baixo} e {alto}.")
    return int(v) if inteiro else v


def ambiente(d):
    i = d.get("id") or uuid.uuid4().hex[:12]
    if not isinstance(i, str) or not re.fullmatch(r"[a-z0-9_-]{1,32}", i):
        raise ValueError("Identificador inválido.")
    nome = texto(d.get("nome"))
    tipo = d.get("tipo")
    if tipo not in ("sala", "quarto", "cozinha", "escritorio", "livre"):
        raise ValueError("Tipo de cômodo inválido.")
    limites = grade()
    x, y, w, h = [
        numero(
            d.get(k),
            0 if k in "xy" else 2,
            limites["colunas"] if k in "xw" else limites["linhas"],
            True,
        )
        for k in ("x", "y", "w", "h")
    ]
    if x + w > limites["colunas"] or y + h > limites["linhas"]:
        raise ValueError("O cômodo ultrapassa as dimensões da grade.")
    if db.execute(
        "SELECT 1 FROM ambientes WHERE id!=? AND x<? AND x+w>? AND y<? AND y+h>?",
        (i, x + w, x, y + h, y),
    ).fetchone():
        raise ValueError(
            "Dois cômodos ocupam o mesmo espaço. Ajuste a posição ou o tamanho."
        )
    db.execute(
        "INSERT OR REPLACE INTO ambientes VALUES(?,?,?,?,?,?,?)",
        (i, nome, tipo, x, y, w, h),
    )


def ponto(d, novo):
    i = d.get("id")
    if not isinstance(i, str) or not re.fullmatch(r"[a-z0-9_-]{1,32}", i):
        raise ValueError("Use letras minúsculas, números, hífen ou sublinhado no ID.")
    nome = texto(d.get("nome"))
    local = d.get("ambiente") or None
    if (
        local is not None
        and not db.execute("SELECT 1 FROM ambientes WHERE id=?", (local,)).fetchone()
    ):
        raise ValueError("Selecione um cômodo existente.")
    x, y = [numero(d.get(k), 5, 95) for k in ("x", "y")]
    watts = numero(d.get("watts"), 1, 5000)
    existe = db.execute("SELECT 1 FROM pontos WHERE id=?", (i,)).fetchone()
    if novo and existe:
        raise ValueError("Esse identificador MQTT já está cadastrado.")
    if not novo and not existe:
        raise ValueError("Tomada desconhecida.")
    if novo:
        db.execute(
            "INSERT INTO pontos VALUES(?,?,?,?,?,?,1)", (i, nome, local, x, y, watts)
        )
    else:
        db.execute(
            "UPDATE pontos SET nome=?,ambiente=?,x=?,y=?,watts=? WHERE id=?",
            (nome, local, x, y, watts, i),
        )


def inicio_dia(d):
    return datetime.combine(d, datetime.min.time()).timestamp()


def energia():
    hoje = date.today()
    inicio = inicio_dia(hoje)
    semana = inicio_dia(hoje - timedelta(days=6))
    por = rows(
        "SELECT device, SUM(wh)/1000 AS kwh FROM leituras WHERE ts>=? GROUP BY device",
        (inicio,),
    )
    dias = rows(
        """SELECT date(ts,'unixepoch','localtime') AS dia, SUM(wh)/1000 AS kwh
                 FROM leituras WHERE ts>=? GROUP BY dia ORDER BY dia""",
        (semana,),
    )
    return dict(por=por, dias=dias, hoje=hoje.isoformat())


# As duas tabelas adicionais preservam plantas e dispositivos das versões anteriores.
db.executescript("""
CREATE TABLE IF NOT EXISTS grade (id INTEGER PRIMARY KEY, colunas INTEGER, linhas INTEGER);
INSERT OR IGNORE INTO grade VALUES(1,12,8);
CREATE TABLE IF NOT EXISTS reais (id TEXT PRIMARY KEY, host TEXT, porta INTEGER, topico TEXT,
 tls INTEGER, usuario TEXT, segredo TEXT, versao INTEGER DEFAULT 1, UNIQUE(host,porta,topico));
""")


def grade():
    return dict(db.execute("SELECT colunas,linhas FROM grade WHERE id=1").fetchone())


def redimensionar(d):
    col, lin = [numero(d.get(k), 2, 64, True) for k in ("colunas", "linhas")]
    if db.execute(
        "SELECT 1 FROM ambientes WHERE x+w>? OR y+h>?", (col, lin)
    ).fetchone():
        raise ValueError(
            "A redução cortaria um cômodo. Mova ou reduza esse cômodo primeiro."
        )
    db.execute("UPDATE grade SET colunas=?,linhas=? WHERE id=1", (col, lin))


def janela(q):
    modo = q.get("periodo", ["dia"])[0]
    dia = date.fromisoformat(q.get("data", [date.today().isoformat()])[0])
    base = datetime.combine(dia, datetime.min.time())
    if modo == "semana":
        base -= timedelta(days=dia.weekday())
        passo, n = timedelta(days=1), 7
    elif modo == "dia":
        passo, n = timedelta(hours=1), 24
    elif modo == "horas":
        de = int(q.get("de", ["0"])[0])
        ate = int(q.get("ate", ["24"])[0])
        if not 0 <= de < ate <= 24:
            raise ValueError("A hora final deve ser posterior à inicial.")
        base += timedelta(hours=de)
        passo, n = timedelta(minutes=15), (ate - de) * 4
    else:
        raise ValueError("Período inválido.")
    return [base + passo * i for i in range(n + 1)]


def serie(q):
    datas = janela(q)
    i = q.get("id", [""])[0]
    modo = q.get("periodo", ["dia"])[0]
    # Both SQL grouping and display use the server's local civil time.
    if modo == "semana":
        agrupamento = "strftime('%d/%m',ts,'unixepoch','localtime')"
    elif modo == "horas":
        agrupamento = "strftime('%H:',ts,'unixepoch','localtime') || printf('%02d', CAST(strftime('%M',ts,'unixepoch','localtime') AS INTEGER)/15*15)"
    else:
        agrupamento = "strftime('%H:00',ts,'unixepoch','localtime')"
    sql = (
        f"SELECT {agrupamento} as faixa,SUM(wh)/1000 FROM leituras WHERE ts>=? AND ts<?"
    )
    params = [datas[0].timestamp(), datas[-1].timestamp()]
    if i:
        sql += " AND device=?"
        params.append(i)
    valores = dict(db.execute(sql + " GROUP BY faixa", params))
    rotulos = [d.strftime("%d/%m" if modo == "semana" else "%H:%M") for d in datas[:-1]]
    return dict(
        baldes=[dict(rotulo=r, kwh=valores.get(r)) for r in rotulos],
        inicio=datas[0].isoformat(),
        fim=datas[-1].isoformat(),
        kwh=sum(valores.values()),
    )
