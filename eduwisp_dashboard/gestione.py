# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Funzioni del pannello di gestione portate nella dashboard (ADR-0044, «tutto dalla dashboard»).

- Siti pubblicati dal proxy: elenco, aggiunta, rimozione.
- Certificato HTTPS dei server di scuola e famiglia: rinnovo, richiesta a Let's Encrypt.

Ogni funzione ha la sua chiave (R5), legata sul server al solo comando
``eduwisp-gestione <funzione>``. Il server passa la richiesta agli stessi servizi del pannello,
che la controllano e la applicano: una sola logica per pannello e dashboard.
"""

import json
import re
import subprocess

from . import raccolta
from .models import Ruolo

FUNZIONI = {"proxy": (Ruolo.PROXY,), "certificato": (Ruolo.SERVER,)}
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
        raise Errore("il server non ha risposto in tempo") from None
    uscita = r.stdout[: raccolta.MASSIMO_BYTE].decode("utf-8", errors="replace").strip()
    if not uscita.startswith("{"):
        raise Errore(r.stderr[:300].decode(errors="replace").strip() or "server non raggiungibile")
    return uscita


def chiedi(server, funzione, richiesta, invia=None):
    if funzione not in disponibili(server):
        raise Errore("funzione non prevista su questo server")
    with raccolta.known_hosts(server) as kh:
        args = raccolta.comando(server, raccolta.chiave(f"gestione-{funzione}"), kh)
        try:
            d = json.loads((invia or _invia)(args, json.dumps(richiesta) + "\n"))
        except ValueError:
            raise Errore("risposta del server non valida") from None
    if not isinstance(d, dict) or d.get("azione") != "gestione" or d.get("funzione") != funzione:
        raise Errore("risposta del server non valida")
    if d.get("esito") not in ("elenco", "fatta"):
        raise Errore(str(d.get("messaggio") or d.get("esito") or "operazione non riuscita")[:300])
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
        raise Errore("nome del sito non valido: minuscole, cifre e _")
    if not domini or len(domini) > 20 or not all(DOMINIO.match(d) for d in domini):
        raise Errore("domini non validi")
    if not INDIRIZZO.match(indirizzo):
        raise Errore("indirizzo del server di destinazione non valido")
    try:
        porta = int(porta)
    except (TypeError, ValueError):
        raise Errore("porta non valida") from None
    if not 1 <= porta <= 65535:
        raise Errore("porta fuori intervallo")
    return {"name": nome, "domains": domini, "address": indirizzo, "port": porta}


def aggiungi_sito(server, sito, invia=None):
    d = chiedi(server, "proxy", {"comando": "aggiungi", "sito": sito}, invia)
    return str(d.get("messaggio", "")), _siti(d)


def rimuovi_sito(server, nome, invia=None):
    d = chiedi(server, "proxy", {"comando": "rimuovi", "name": nome}, invia)
    return str(d.get("messaggio", "")), _siti(d)


def certificato(server, comando, email="", invia=None):
    if comando not in ("rinnova", "letsencrypt"):
        raise Errore("comando non previsto")
    richiesta = {"comando": comando}
    if comando == "letsencrypt":
        richiesta["email"] = email.strip()
    return str(chiedi(server, "certificato", richiesta, invia).get("messaggio", ""))
