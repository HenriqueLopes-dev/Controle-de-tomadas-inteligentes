"""Configuração do perfil MQTT Tasmota e proteção local da credencial no Windows."""

import base64
import ctypes
from ctypes import wintypes
import os
import re

from modelo import db, numero, texto


class Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def segredo(valor, abrir=False):
    if not valor:
        return ""
    if os.name != "nt":
        raise ValueError("O armazenamento de senha desta edição requer Windows.")
    bruto = base64.b64decode(valor) if abrir else valor.encode()
    buffer = (ctypes.c_ubyte * len(bruto)).from_buffer_copy(bruto)
    entrada = Blob(len(bruto), buffer)
    saida = Blob()
    func = (
        ctypes.windll.crypt32.CryptUnprotectData
        if abrir
        else ctypes.windll.crypt32.CryptProtectData
    )
    if not func(ctypes.byref(entrada), None, None, None, None, 1, ctypes.byref(saida)):
        raise ValueError("O Windows não conseguiu acessar a credencial da conta atual.")
    try:
        dado = ctypes.string_at(saida.pbData, saida.cbData)
        return dado.decode() if abrir else base64.b64encode(dado).decode()
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(saida.pbData, ctypes.c_void_p))


def salvar(d):
    host = texto(d.get("host"), 253).lower()
    if not re.fullmatch(r"[a-z0-9.:_-]+", host):
        raise ValueError("Informe o IP ou nome do broker, sem protocolo nem caminho.")
    topic = texto(d.get("topico"), 128)
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", topic) or topic.lower() in (
        "tasmotas",
        "all",
    ):
        raise ValueError(
            "Informe o Topic individual da tomada, sem barras ou curingas."
        )
    port = numero(d.get("porta"), 1, 65535, True)
    tls = numero(d.get("tls"), 0, 1, True)
    user = d.get("usuario", "").strip()
    anterior = db.execute("SELECT segredo FROM reais WHERE id=?", (d["id"],)).fetchone()
    senha = (
        segredo(d["senha"])
        if d.get("senha")
        else (anterior[0] if anterior and user else "")
    )
    if senha and not user:
        raise ValueError("Informe o usuário do broker.")
    if db.execute(
        "SELECT 1 FROM reais WHERE host=? AND porta=? AND topico=? AND id!=?",
        (host, port, topic, d["id"]),
    ).fetchone():
        raise ValueError("Essa tomada já está vinculada ao painel.")
    db.execute(
        """INSERT INTO reais(id,host,porta,topico,tls,usuario,segredo) VALUES(?,?,?,?,?,?,?)
       ON CONFLICT(id) DO UPDATE SET host=excluded.host,porta=excluded.porta,topico=excluded.topico,
       tls=excluded.tls,usuario=excluded.usuario,segredo=excluded.segredo,versao=versao+1""",
        (d["id"], host, port, topic, tls, user, senha),
    )
