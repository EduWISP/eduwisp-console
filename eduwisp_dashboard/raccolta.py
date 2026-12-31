# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Lettura dello stato dei server con la chiave «stato» (analisi dei rischi R3, R4, R5).

La dashboard si collega ai server, mai il contrario. Sul server la chiave è legata al solo comando
``eduwisp-stato``: qui non si passa nessun comando. Quello che torna è trattato come dato non
fidato: dimensione limitata, solo i campi attesi, solo i tipi attesi.
"""

import json
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import AZIONI_PER_RUOLO, Azione, Lettura

MASSIMO_BYTE = 64 * 1024
CONSERVA_GIORNI = 30


def _testo(v, n=200):
    return str(v)[:n] if isinstance(v, str) else ""


def _intero(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _elenco(v, n=50):
    return v[:n] if isinstance(v, list) else []


def pulisci(d) -> dict:
    """Tiene solo i campi noti, con il tipo atteso. Tutto il resto è scartato."""
    if not isinstance(d, dict):
        raise ValueError("risposta non valida")
    agg = d.get("aggiornamenti") if isinstance(d.get("aggiornamenti"), dict) else {}
    ua = d.get("ultimo_aggiornamento")
    ua = ua if isinstance(ua, dict) else {}
    ur = d.get("ultimo_ripristino")
    ur = ur if isinstance(ur, dict) else {}
    return {
        "agente": _intero(d.get("agente")),
        "nome": _testo(d.get("nome"), 100),
        "ruolo": _testo(d.get("ruolo"), 20),
        "versione_iso": _testo(d.get("versione_iso"), 50),
        "acceso_da_s": _intero(d.get("acceso_da_s")),
        "carico": round(d["carico"], 2) if isinstance(d.get("carico"), (int, float)) else None,
        "dischi": [
            {
                "punto": _testo(x.get("punto"), 100),
                "totale_gb": d2 if isinstance(d2 := x.get("totale_gb"), (int, float)) else None,
                "usato_pct": _intero(x.get("usato_pct")),
            }
            for x in _elenco(d.get("dischi"), 20)
            if isinstance(x, dict)
        ],
        "servizi_falliti": [_testo(x, 100) for x in _elenco(d.get("servizi_falliti"))],
        "backup": [
            {
                "unita": _testo(x.get("unita"), 100),
                "esito": _testo(x.get("esito"), 30),
                "fine": _testo(x.get("fine"), 60),
            }
            for x in _elenco(d.get("backup"), 20)
            if isinstance(x, dict)
        ],
        "certificati": [
            {
                "file": _testo(x.get("file"), 200),
                "scade": _testo(x.get("scade"), 10),
                "giorni": _intero(x.get("giorni")),
            }
            for x in _elenco(d.get("certificati"), 20)
            if isinstance(x, dict)
        ],
        "lynis": _intero(d.get("lynis")),
        "aggiornamenti": {
            "disponibili": _intero(agg.get("disponibili")) or 0,
            "sicurezza": _intero(agg.get("sicurezza")) or 0,
        },
        "riavvio_richiesto": d.get("riavvio_richiesto") is True,
        "ultimo_aggiornamento": {
            "esito": _testo(ua.get("esito"), 30),
            "fine": _testo(ua.get("fine"), 60),
        },
        "ultimo_ripristino": {
            "esito": _testo(ur.get("esito"), 30),
            "fine": _testo(ur.get("fine"), 60),
            "backup": _testo(ur.get("backup"), 100),
        },
    }


def comando(server, chiave, known_hosts):
    """Il comando SSH: nessun comando remoto, solo la chiave «stato» e la chiave host attesa."""
    return [
        "ssh",
        "-T",
        "-i",
        str(chiave),
        "-p",
        str(server.porta),
        "-o",
        "BatchMode=yes",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"UserKnownHostsFile={known_hosts}",
        "-o",
        "ConnectTimeout=10",
        f"root@{server.indirizzo}",
    ]


# Nomi dei file delle chiavi, fissi: il percorso non contiene mai testo arrivato dalla richiesta.
FILE_CHIAVI = {
    "stato": "chiave-stato",
    "aggiorna": "chiave-aggiorna",
    "backup": "chiave-backup",
    "certificato": "chiave-certificato",
    "reinstalla": "chiave-reinstalla",
    "ripristina": "chiave-ripristina",
    "gestione-proxy": "chiave-gestione-proxy",
    "gestione-certificato": "chiave-gestione-certificato",
    "gestione-backup": "chiave-gestione-backup",
    "gestione-collega": "chiave-gestione-collega",
    "riavvia": "chiave-riavvia",
    "registri": "chiave-registri",
}


def chiave(nome):
    """Percorso della chiave privata di un'azione: una chiave diversa per ognuna (R5)."""
    file = next((f for n, f in FILE_CHIAVI.items() if n == nome), None)
    if file is None:
        raise ValueError("chiave non prevista")
    if file == "chiave-stato" and hasattr(settings, "EDUWISP_DASHBOARD_CHIAVE_STATO"):
        return settings.EDUWISP_DASHBOARD_CHIAVE_STATO
    cartella = getattr(settings, "EDUWISP_DASHBOARD_CHIAVI", "/etc/eduwisp-dashboard")
    return f"{cartella}/{file}"


@contextmanager
def known_hosts(server):
    """File temporaneo con la sola chiave host attesa del server (R4)."""
    with tempfile.NamedTemporaryFile("w", suffix=".known_hosts") as kh:
        host = f"[{server.indirizzo}]:{server.porta}" if server.porta != 22 else server.indirizzo
        kh.write(f"{host} {server.chiave_host}\n")
        kh.flush()
        yield kh.name


def _collega(server, nome_chiave, esegui):
    with known_hosts(server) as kh:
        return (esegui or _esegui)(comando(server, chiave(nome_chiave), kh))


def leggi(server, esegui=None) -> Lettura:
    try:
        dati = pulisci(json.loads(_collega(server, "stato", esegui)))
        return Lettura.objects.create(server=server, ok=True, dati=dati)
    except Exception as e:  # noqa: BLE001 - ogni errore diventa una lettura fallita
        return Lettura.objects.create(server=server, ok=False, errore=str(e)[:300])


ESITI = {"avviata", "fatta", "non disponibile", "errore"}
RIGHE_REGISTRI = 80


def leggi_registri(server, esegui=None):
    """Avvisi ed errori delle ultime 24 ore, letti al momento con la chiave «registri».
    Non si salvano: la dashboard gestisce i server ma non tiene copia di quello che vi succede."""
    d = json.loads(_collega(server, "registri", esegui))
    if not isinstance(d, dict) or d.get("azione") != "registri":
        raise ValueError("il server ha risposto per un'altra azione")
    if d.get("esito") != "fatta":
        raise ValueError(_testo(d.get("messaggio"), 300) or "lettura non riuscita")
    righe = d.get("righe") if isinstance(d.get("righe"), list) else []
    return [_testo(r, 300) for r in righe[-RIGHE_REGISTRI:]]


def esegui_azione(server, tipo, utente, esegui=None) -> Azione:
    """Lancia UNA azione dall'elenco fisso, con la sua chiave. Il server sceglie cosa fare dal
    comando forzato legato alla chiave: qui non si manda nessun comando (R3)."""
    # Il tipo usato da qui in poi è quello dell'elenco fisso, non il testo ricevuto.
    tipo = next((t for t in AZIONI_PER_RUOLO.get(server.ruolo, []) if t == tipo), None)
    if tipo is None:
        raise ValueError("azione non prevista per questo server")
    tipo = str(tipo.value)
    azione = Azione(server=server, tipo=tipo, chiesta_da=utente)
    try:
        d = json.loads(_collega(server, tipo, esegui))
        if not isinstance(d, dict) or d.get("azione") != tipo:
            raise ValueError("il server ha risposto per un'altra azione")
        azione.esito = d.get("esito") if d.get("esito") in ESITI else "errore"
        azione.messaggio = _testo(d.get("messaggio"), 300)
    except Exception as e:  # noqa: BLE001 - ogni errore resta scritto nell'azione
        azione.esito, azione.messaggio = "errore", str(e)[:300]
    azione.save()
    return azione


def _esegui(args):
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        try:
            uscita = p.stdout.read(MASSIMO_BYTE + 1)
            p.wait(timeout=90)
        except subprocess.TimeoutExpired:
            p.kill()
            raise TimeoutError("il server non ha risposto in tempo") from None
        if len(uscita) > MASSIMO_BYTE:
            p.kill()
            raise ValueError("risposta troppo grande")
        if p.returncode != 0 and not uscita.strip().startswith(b"{"):
            errore = p.stderr.read(300).decode(errors="replace").strip()
            raise ConnectionError(errore or f"ssh è uscito con {p.returncode}")
    return uscita.decode("utf-8")


def pulisci_vecchie():
    limite = timezone.now() - timedelta(days=CONSERVA_GIORNI)
    return Lettura.objects.filter(letta_il__lt=limite).delete()[0]


def problemi(lettura) -> list[str]:
    """Cosa c'è da guardare, in parole semplici, per il riepilogo."""
    if lettura is None:
        return ["mai letto"]
    if not lettura.ok:
        return ["non raggiungibile"]
    d, out = lettura.dati, []
    if timezone.now() - lettura.letta_il > timedelta(hours=2):
        out.append("lettura vecchia")
    if d.get("servizi_falliti"):
        out.append(f"{len(d['servizi_falliti'])} servizi fermi")
    if any((x.get("usato_pct") or 0) >= 85 for x in d.get("dischi", [])):
        out.append("disco quasi pieno")
    if any(x.get("esito") not in ("success", "") for x in d.get("backup", [])):
        out.append("backup fallito")
    if any((x.get("giorni") or 0) < 15 for x in d.get("certificati", [])):
        out.append("certificato in scadenza")
    if d.get("aggiornamenti", {}).get("sicurezza"):
        out.append("aggiornamenti di sicurezza")
    if d.get("riavvio_richiesto"):
        out.append("riavvio richiesto")
    return out
