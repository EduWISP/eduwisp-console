# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Ripristino di un server da un suo backup, dalla dashboard (ADR-0044; rischi R3, R5, R6, R9).

- Solo server di scuola o famiglia: il proxy non ha dati, il server di backup non si tocca.
- Il backup si sceglie dall'elenco che il server legge dal suo archivio, mai scritto a mano;
  il server lo controlla di nuovo prima di partire.
- Parte dopo ATTESA, annullabile; email obbligatoria all'amministratore e voce nei log di
  sicurezza. Sul server `eduwisp-backup ripristina` salva prima lo stato attuale e ci torna da
  solo se il ripristino non riesce.
"""

import json
import subprocess

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext

from . import raccolta
from .models import Ripristino, Ruolo, StatoReinstallazione
from .reinstalla import ATTESA, Errore, avvisa, traccia

RUOLI = (Ruolo.SERVER,)
APERTI = (StatoReinstallazione.IN_ATTESA, StatoReinstallazione.IN_CORSO)


def _invia(args, riga: str):
    try:
        r = subprocess.run(args, input=riga.encode(), capture_output=True, timeout=120, check=False)
    except subprocess.TimeoutExpired:
        raise Errore(gettext("il server non ha risposto in tempo")) from None
    uscita = r.stdout[: raccolta.MASSIMO_BYTE].decode("utf-8", errors="replace").strip()
    if not uscita.startswith("{"):
        raise Errore(
            r.stderr[:300].decode(errors="replace").strip() or gettext("server non raggiungibile")
        )
    return uscita


def _chiedi(server, richiesta, invia=None):
    with raccolta.known_hosts(server) as kh:
        args = raccolta.comando(server, raccolta.chiave("ripristina"), kh)
        d = json.loads((invia or _invia)(args, json.dumps(richiesta) + "\n"))
    if not isinstance(d, dict) or d.get("azione") != "ripristina":
        raise Errore(gettext("risposta del server non valida"))
    return d


def elenco(server, invia=None):
    """I backup del server, dal più recente, letti dal suo archivio."""
    if server.ruolo not in RUOLI:
        raise Errore(gettext("questo server non ha dati da ripristinare"))
    d = _chiedi(server, {"comando": "elenco"}, invia)
    if d.get("esito") != "elenco":
        raise Errore(str(d.get("messaggio", "elenco dei backup non disponibile"))[:300])
    nomi = d.get("backup")
    if not isinstance(nomi, list):
        raise Errore(gettext("risposta del server non valida"))
    return [n for n in nomi if isinstance(n, str) and 0 < len(n) <= 100][:200]


def programma(server, utente, backup, invia=None):
    if server.ruolo not in RUOLI:
        raise Errore(gettext("questo server non ha dati da ripristinare"))
    if server.ripristini.filter(stato__in=APERTI).exists():
        raise Errore(gettext("c'è già un ripristino in corso per questo server"))
    if server.reinstallazioni.filter(stato__in=APERTI).exists():
        raise Errore(gettext("c'è una reinstallazione in corso per questo server"))
    # Il nome usato da qui in poi è quello dell'elenco del server, non il testo ricevuto.
    scelto = next((n for n in elenco(server, invia) if n == backup), None)
    if scelto is None:
        raise Errore(gettext("backup non presente nell'archivio del server"))
    with transaction.atomic():
        r = Ripristino.objects.create(
            server=server, backup=scelto, chiesto_da=utente, parte_il=timezone.now() + ATTESA
        )
        avvisa(
            utente,
            f"ripristino di {server.nome} alle {timezone.localtime(r.parte_il):%H:%M}",
            f"{utente} ha chiesto di ripristinare {server.nome} ({server.indirizzo}) dal backup "
            f"{scelto}.\nI dati di adesso vengono sostituiti da quelli del backup (il server ne "
            "tiene una copia). Parte alle "
            f"{timezone.localtime(r.parte_il):%H:%M}: fino ad allora si annulla dalla dashboard, "
            "scheda Azioni del server.\n\nSe non sei stato tu, annullalo subito e cambia "
            "password e verifica in due passaggi.",
            obbligatoria=True,
        )
    traccia(f"ripristino programmato: server={server.nome} backup={scelto} da={utente} id={r.pk}")
    return r


def annulla(r, utente):
    with transaction.atomic():
        r = Ripristino.objects.select_for_update().get(pk=r.pk)
        if r.stato != StatoReinstallazione.IN_ATTESA:
            raise Errore(gettext("il ripristino non è più annullabile"))
        r.stato, r.chiuso_da, r.messaggio = StatoReinstallazione.ANNULLATA, utente, "annullato"
        r.save(update_fields=["stato", "chiuso_da", "messaggio"])
    traccia(f"ripristino annullato: server={r.server.nome} da={utente} id={r.pk}")
    avvisa(r.chiesto_da, f"ripristino di {r.server.nome} annullato", f"Annullato da {utente}.")
    return r


def esegui(r, invia=None):
    """Lancia un ripristino arrivato all'ora di partenza (dal comando periodico)."""
    with transaction.atomic():
        r = Ripristino.objects.select_for_update().get(pk=r.pk)
        if r.stato != StatoReinstallazione.IN_ATTESA or r.parte_il > timezone.now():
            return r
        r.stato = StatoReinstallazione.IN_CORSO
        r.save(update_fields=["stato"])
    s = r.server
    try:
        d = _chiedi(s, {"comando": "ripristina", "backup": r.backup}, invia)
        r.stato = (
            StatoReinstallazione.AVVIATA
            if d.get("esito") == "avviata"
            else StatoReinstallazione.ERRORE
        )
        r.messaggio = str(d.get("messaggio", ""))[:300]
    except Exception as e:  # noqa: BLE001
        r.stato, r.messaggio = StatoReinstallazione.ERRORE, str(e)[:300]
    r.save(update_fields=["stato", "messaggio"])
    traccia(f"ripristino {r.stato}: server={s.nome} id={r.pk} {r.messaggio}")
    avvisa(r.chiesto_da, f"ripristino di {s.nome}: {r.get_stato_display()}", r.messaggio)
    return r


def scaduti():
    return Ripristino.objects.filter(
        stato=StatoReinstallazione.IN_ATTESA, parte_il__lte=timezone.now()
    ).select_related("server", "chiesto_da")
