# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Funzioni del pannello di gestione portate nella dashboard (ADR-0044, «tutto dalla dashboard»).

- Siti pubblicati dal proxy: elenco, aggiunta, rimozione.
- Certificato HTTPS dei server di scuola e famiglia: rinnovo, richiesta a Let's Encrypt.
- Server autorizzati sul backup, e collegamento di un server nuovo al backup (archivio e log).

Ogni funzione ha la sua chiave (R5), legata sul server al solo comando
``eduwisp-gestione <funzione>``. Il server passa la richiesta agli stessi servizi del pannello,
che la controllano e la applicano: una sola logica per pannello e dashboard.
"""

import json
import re
import subprocess

from django.utils.translation import gettext

from . import raccolta
from .models import Ruolo, Server

FUNZIONI = {
    "proxy": (Ruolo.PROXY,),
    "certificato": (Ruolo.SERVER,),
    "backup": (Ruolo.BACKUP,),
    "collega": (Ruolo.SERVER,),
}
QUOTA = re.compile(r"\A[1-9][0-9]{0,4}G\Z")
NOME_SITO = re.compile(r"\A[a-z0-9][a-z0-9_]{0,62}\Z")
DOMINIO = re.compile(
    r"\A[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+\Z"
)
INDIRIZZO = re.compile(r"\A[A-Za-z0-9.:_-]{1,253}\Z")
ATTESA = 200  # il servizio dei certificati può metterci fino a 3 minuti


class Errore(Exception):
    pass


def disponibili(server):
    return [f for f, ruoli in FUNZIONI.items() if server.ruolo in ruoli]


def _invia(args, riga: str):
    try:
        r = subprocess.run(
            args, input=riga.encode(), capture_output=True, timeout=ATTESA, check=False
        )
    except subprocess.TimeoutExpired:
        raise Errore(gettext("il server non ha risposto in tempo")) from None
    uscita = r.stdout[: raccolta.MASSIMO_BYTE].decode("utf-8", errors="replace").strip()
    if not uscita.startswith("{"):
        raise Errore(r.stderr[:300].decode(errors="replace").strip() or "server non raggiungibile")
    return uscita


def chiedi(server, funzione, richiesta, invia=None):
    if funzione not in disponibili(server):
        raise Errore(gettext("funzione non prevista su questo server"))
    with raccolta.known_hosts(server) as kh:
        args = raccolta.comando(server, raccolta.chiave(f"gestione-{funzione}"), kh)
        try:
            d = json.loads((invia or _invia)(args, json.dumps(richiesta) + "\n"))
        except ValueError:
            raise Errore(gettext("risposta del server non valida")) from None
    if not isinstance(d, dict) or d.get("azione") != "gestione" or d.get("funzione") != funzione:
        raise Errore(gettext("risposta del server non valida"))
    if d.get("esito") not in ("elenco", "fatta", "pronto"):
        raise Errore(
            str(d.get("messaggio") or d.get("esito") or gettext("operazione non riuscita"))[:300]
        )
    return d


def _siti(d):
    siti = d.get("siti")
    if not isinstance(siti, list):
        return []
    return [s for s in siti if isinstance(s, dict) and isinstance(s.get("name"), str)][:200]


def siti_proxy(server, invia=None):
    return _siti(chiedi(server, "proxy", {"comando": "elenco"}, invia))


def nuovo_sito(nome, domini, indirizzo, porta):
    """Primo controllo, per dare subito un errore chiaro; il server controlla di nuovo."""
    nome = nome.strip()
    domini = [d.strip().lower().rstrip(".") for d in re.split(r"[\s,]+", domini) if d.strip()]
    indirizzo = indirizzo.strip()
    if not NOME_SITO.match(nome):
        raise Errore(gettext("nome del sito non valido: minuscole, cifre e _"))
    if not domini or len(domini) > 20 or not all(DOMINIO.match(d) for d in domini):
        raise Errore(gettext("domini non validi"))
    if not INDIRIZZO.match(indirizzo):
        raise Errore(gettext("indirizzo del server di destinazione non valido"))
    try:
        porta = int(porta)
    except (TypeError, ValueError):
        raise Errore(gettext("porta non valida")) from None
    if not 1 <= porta <= 65535:
        raise Errore(gettext("porta fuori intervallo"))
    return {"name": nome, "domains": domini, "address": indirizzo, "port": porta}


def aggiungi_sito(server, sito, invia=None):
    d = chiedi(server, "proxy", {"comando": "aggiungi", "sito": sito}, invia)
    return str(d.get("messaggio", "")), _siti(d)


def rimuovi_sito(server, nome, invia=None):
    d = chiedi(server, "proxy", {"comando": "rimuovi", "name": nome}, invia)
    return str(d.get("messaggio", "")), _siti(d)


def certificato(server, comando, email="", invia=None):
    if comando not in ("rinnova", "letsencrypt"):
        raise Errore(gettext("comando non previsto"))
    richiesta = {"comando": comando}
    if comando == "letsencrypt":
        richiesta["email"] = email.strip()
    return str(chiedi(server, "certificato", richiesta, invia).get("messaggio", ""))


def il_backup():
    """Il server di backup della dashboard: ce n'è uno solo."""
    return Server.objects.filter(ruolo=Ruolo.BACKUP, attivo=True).first()


def server_backup(backup, invia=None):
    """Elenco dei server autorizzati sul backup, e i dati per collegarne uno nuovo."""
    d = chiedi(backup, "backup", {"comando": "elenco"}, invia)
    elenco = [
        x for x in d.get("server") or [] if isinstance(x, dict) and isinstance(x.get("name"), str)
    ]
    return elenco[:200], d


def togli_dal_backup(backup, nome, invia=None):
    return str(
        chiedi(backup, "backup", {"comando": "rimuovi", "name": nome}, invia).get("messaggio", "")
    )


def collega_al_backup(server, quota="50G", invia=None):
    """Prepara chiave e certificato sul server, li autorizza sul backup, poi punta archivio e log
    al backup. Se l'ultimo passo non riesce, toglie di nuovo l'accesso dal backup."""
    if not QUOTA.match(quota):
        raise Errore(gettext("quota non valida (per esempio 50G)"))
    backup = il_backup()
    if backup is None:
        raise Errore(gettext("nella dashboard non c'è un server di backup"))
    elenco, info = server_backup(backup, invia)
    if any(x.get("name") == server.nome for x in elenco):
        raise Errore(
            gettext("il server è già autorizzato sul backup: togli prima il vecchio accesso")
        )
    p = chiedi(server, "collega", {"comando": "prepara"}, invia)
    chiedi(
        backup,
        "backup",
        {
            "comando": "aggiungi",
            "name": server.nome,
            "address": server.indirizzo,
            "key": p.get("key", ""),
            "log_fingerprint": p.get("log_fingerprint", ""),
            "quota": quota,
        },
        invia,
    )
    try:
        d = chiedi(
            server,
            "collega",
            {
                "comando": "applica",
                "name": server.nome,
                "address": backup.indirizzo,
                "port": backup.porta,
                "root": info.get("radice", ""),
                "host_key": backup.chiave_host,
                "log_fingerprint": info.get("impronta_log", ""),
                "log_port": info.get("porta_log", 6514),
            },
            invia,
        )
    except Errore:
        try:
            togli_dal_backup(backup, server.nome, invia)
        except Errore:
            pass
        raise
    return str(d.get("messaggio", ""))
