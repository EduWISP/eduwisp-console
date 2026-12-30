# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Reinstallazione di un server dalla dashboard (ADR-0044; analisi dei rischi R5, R6, R7, R8, R9).

- Solo server e proxy: il server di backup mai (R7).
- La chiave «reinstalla» è cifrata con una password che l'amministratore scrive ogni volta;
  la copia in chiaro vive solo in /run (memoria) fino alla partenza o all'annullamento (R5).
- Parte dopo ATTESA, annullabile; email all'amministratore e voce nei log di sicurezza (R6, R9).
- La ISO deve avere la firma dei rilasci di EduWISP, controllata qui e di nuovo dal server (R8).
"""

import json
import os
import subprocess
import syslog
from datetime import timedelta
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext

from . import raccolta
from .models import Reinstallazione, Ruolo, StatoReinstallazione

ATTESA = timedelta(minutes=10)
RUOLI = (Ruolo.SERVER, Ruolo.PROXY)
MASSIMO_RISPOSTE = 200 * 1024


class Errore(Exception):
    pass


def traccia(testo):
    """Voce nei log di sicurezza (authpriv), che il server inoltra subito al backup (R9)."""
    syslog.openlog("eduwisp-dashboard", 0, syslog.LOG_AUTHPRIV)
    syslog.syslog(syslog.LOG_NOTICE, testo)


def _cartella(nome, predefinita):
    return Path(getattr(settings, nome, predefinita))


def cartella_iso():
    return _cartella("EDUWISP_DASHBOARD_ISO", "/var/lib/eduwisp-dashboard/iso")


def temporanei():
    return _cartella("EDUWISP_DASHBOARD_TEMPORANEI", "/run/eduwisp-dashboard")


def iso_disponibili():
    """Le ISO della cartella che hanno accanto la loro firma .asc, dalla più recente."""
    c = cartella_iso()
    if not c.is_dir():
        return []
    iso = [p for p in c.iterdir() if p.suffix == ".iso" and p.with_suffix(".iso.asc").is_file()]
    return sorted((p.name for p in iso), reverse=True)


def _iso(nome):
    """Il percorso solo se il nome è uno di quelli elencati: mai un percorso scritto a mano."""
    scelta = next((n for n in iso_disponibili() if n == nome), None)
    if scelta is None:
        raise Errore(gettext("ISO non disponibile"))
    return cartella_iso() / scelta


def _esegui(*args, timeout=600):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    return r.returncode, (r.stdout + r.stderr).strip()


def verifica_firma(iso):
    portachiavi = getattr(
        settings, "EDUWISP_DASHBOARD_PORTACHIAVI", "/usr/share/eduwisp/chiave-rilasci.gpg"
    )
    rc, testo = _esegui("gpgv", "--keyring", str(portachiavi), f"{iso}.asc", str(iso))
    if rc:
        raise Errore(gettext("la firma della ISO non è quella dei rilasci di EduWISP"))


def leggi_risposte(contenuto: bytes, server):
    if len(contenuto) > MASSIMO_RISPOSTE:
        raise Errore(gettext("file delle risposte troppo grande"))
    try:
        d = json.loads(contenuto.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Errore(gettext("il file delle risposte non è JSON valido")) from None
    if not isinstance(d, dict) or not isinstance(d.get("macchine"), dict) or not d["macchine"]:
        raise Errore(
            gettext("serve il file eduwisp.json della chiavetta, con le macchine e i loro MAC")
        )
    return d


def _file(r, estensione):
    return temporanei() / f"reinstalla-{r.pk}{estensione}"


def _scrivi(percorso, dati: bytes):
    percorso.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(percorso, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(dati)


def _cancella(r):
    for estensione in ("", ".json"):
        p = _file(r, estensione)
        if p.exists():
            subprocess.run(["shred", "-u", str(p)], check=False, capture_output=True)
            if p.exists():
                p.unlink()


def _sblocca_chiave(password, destinazione):
    """Copia in chiaro della chiave «reinstalla» in destinazione (memoria), se la password è giusta.

    La password non passa mai sulla riga di comando di un programma."""
    origine = Path(raccolta.chiave("reinstalla"))
    try:
        serialization.load_ssh_private_key(origine.read_bytes(), None)
    except FileNotFoundError:
        raise Errore(gettext("manca la chiave di reinstallazione sulla dashboard")) from None
    except (ValueError, TypeError):
        pass  # bene: è cifrata
    else:
        raise Errore(gettext("la chiave di reinstallazione deve essere cifrata con una password"))
    try:
        k = serialization.load_ssh_private_key(origine.read_bytes(), password.encode() or None)
    except FileNotFoundError:
        raise Errore(gettext("manca la chiave di reinstallazione sulla dashboard")) from None
    except (ValueError, TypeError):
        raise Errore(gettext("password della chiave di reinstallazione sbagliata")) from None
    _scrivi(
        destinazione,
        k.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.OpenSSH,
            serialization.NoEncryption(),
        ),
    )


def avvisa(utente, oggetto, testo, obbligatoria=False):
    if not getattr(utente, "email", ""):
        if obbligatoria:
            raise Errore(
                gettext("l'amministratore non ha un indirizzo email: l'avviso è obbligatorio")
            )
        return
    try:
        send_mail(f"[EduWISP dashboard] {oggetto}", testo, None, [utente.email])
    except Exception as e:  # noqa: BLE001
        if obbligatoria:
            raise Errore(
                gettext("email di avviso non inviata (%(tipo)s)") % {"tipo": e.__class__.__name__}
            ) from None


def programma(server, utente, iso, risposte: bytes, password):
    """Controlla tutto e programma la partenza fra ATTESA. Solleva Errore se qualcosa non va."""
    if server.ruolo not in RUOLI:
        raise Errore(gettext("il server di backup non si reinstalla dalla dashboard"))
    if server.reinstallazioni.filter(
        stato__in=[StatoReinstallazione.IN_ATTESA, StatoReinstallazione.IN_CORSO]
    ).exists():
        raise Errore(gettext("c'è già una reinstallazione in corso per questo server"))
    percorso = _iso(iso)
    leggi_risposte(risposte, server)
    verifica_firma(percorso)
    with transaction.atomic():
        r = Reinstallazione.objects.create(
            server=server, iso=percorso.name, chiesta_da=utente, parte_il=timezone.now() + ATTESA
        )
        try:
            _sblocca_chiave(password, _file(r, ""))
            _scrivi(_file(r, ".json"), risposte)
            avvisa(
                utente,
                f"reinstallazione di {server.nome} alle {timezone.localtime(r.parte_il):%H:%M}",
                f"{utente} ha chiesto di reinstallare {server.nome} ({server.indirizzo}) con "
                f"{r.iso}.\nParte alle {timezone.localtime(r.parte_il):%H:%M}: fino ad allora si "
                "annulla dalla dashboard, scheda Azioni del server.\n\nSe non sei stato tu, "
                "annullala subito e cambia password e verifica in due passaggi.",
                obbligatoria=True,
            )
        except BaseException:
            _cancella(r)
            raise
    traccia(f"reinstallazione programmata: server={server.nome} iso={r.iso} da={utente} id={r.pk}")
    return r


def annulla(r, utente):
    with transaction.atomic():
        r = Reinstallazione.objects.select_for_update().get(pk=r.pk)
        if r.stato != StatoReinstallazione.IN_ATTESA:
            raise Errore(gettext("la reinstallazione non è più annullabile"))
        r.stato, r.chiusa_da, r.messaggio = StatoReinstallazione.ANNULLATA, utente, "annullata"
        r.save(update_fields=["stato", "chiusa_da", "messaggio"])
    _cancella(r)
    traccia(f"reinstallazione annullata: server={r.server.nome} da={utente} id={r.pk}")
    avvisa(r.chiesta_da, f"reinstallazione di {r.server.nome} annullata", f"Annullata da {utente}.")
    return r


def _invia(args, testata: bytes, iso: Path):
    with subprocess.Popen(
        args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as p:
        try:
            p.stdin.write(testata)
            with open(iso, "rb") as f:
                while pezzo := f.read(1024 * 1024):
                    p.stdin.write(pezzo)
            p.stdin.close()
        except BrokenPipeError:
            pass
        uscita = p.stdout.read(raccolta.MASSIMO_BYTE)
        p.wait(timeout=1800)
    return uscita.decode("utf-8", errors="replace")


def esegui(r, invia=None):
    """Lancia una reinstallazione arrivata all'ora di partenza (dal comando periodico)."""
    with transaction.atomic():
        r = Reinstallazione.objects.select_for_update().get(pk=r.pk)
        if r.stato != StatoReinstallazione.IN_ATTESA or r.parte_il > timezone.now():
            return r
        r.stato = StatoReinstallazione.IN_CORSO
        r.save(update_fields=["stato"])
    s = r.server
    try:
        chiave = _file(r, "")
        if not chiave.exists():
            raise Errore(
                gettext("chiave sbloccata non più disponibile (la dashboard si è riavviata?)")
            )
        iso = _iso(r.iso)
        verifica_firma(iso)
        testata = (
            json.dumps(
                {
                    "dimensione_iso": iso.stat().st_size,
                    "firma": Path(f"{iso}.asc").read_text(),
                    "risposte": json.loads(_file(r, ".json").read_text()),
                }
            )
            + "\n"
        ).encode()
        with raccolta.known_hosts(s) as kh:
            args = raccolta.comando(s, str(chiave), kh)
            d = json.loads((invia or _invia)(args, testata, iso))
        if not isinstance(d, dict) or d.get("azione") != "reinstalla":
            raise Errore(gettext("risposta del server non valida"))
        r.stato = (
            StatoReinstallazione.AVVIATA
            if d.get("esito") == "avviata"
            else StatoReinstallazione.ERRORE
        )
        r.messaggio = str(d.get("messaggio", ""))[:300]
    except Exception as e:  # noqa: BLE001
        r.stato, r.messaggio = StatoReinstallazione.ERRORE, str(e)[:300]
    finally:
        _cancella(r)
    r.save(update_fields=["stato", "messaggio"])
    traccia(f"reinstallazione {r.stato}: server={s.nome} id={r.pk} {r.messaggio}")
    avvisa(r.chiesta_da, f"reinstallazione di {s.nome}: {r.get_stato_display()}", r.messaggio)
    return r


def scadute():
    return Reinstallazione.objects.filter(
        stato=StatoReinstallazione.IN_ATTESA, parte_il__lte=timezone.now()
    ).select_related("server", "chiesta_da")
