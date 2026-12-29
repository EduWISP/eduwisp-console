# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Ripristino da un backup dalla dashboard (ADR-0044; analisi dei rischi R3, R5, R6, R9)."""

import importlib.machinery
import importlib.util
import json
from datetime import timedelta
from pathlib import Path

import pytest
from django.core import mail
from django.utils import timezone
from eduwisp_audit.models import Action, AuditEvent

from eduwisp_dashboard import reinstalla, ripristino
from eduwisp_dashboard.models import Ripristino, Server

from .test_dashboard import CHIAVE, amministratore

ELENCO = ["demo-2026-12-29T02:43:09", "demo-2026-12-28T21:39:29"]


class Finto:
    """Il server: risponde all'elenco e al ripristino, e ricorda le richieste."""

    def __init__(self):
        self.richieste = []

    def __call__(self, args, riga):
        d = json.loads(riga)
        self.richieste.append(d)
        if d["comando"] == "elenco":
            return json.dumps({"azione": "ripristina", "esito": "elenco", "backup": ELENCO})
        return json.dumps({"azione": "ripristina", "esito": "avviata", "messaggio": "avviato"})


@pytest.fixture
def ambiente(tmp_path, settings, monkeypatch):
    settings.EDUWISP_DASHBOARD_CHIAVI = str(tmp_path)
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    tracce = []
    monkeypatch.setattr(ripristino, "traccia", tracce.append)
    finto = Finto()
    monkeypatch.setattr(ripristino, "_invia", finto)
    return {"tracce": tracce, "finto": finto}


@pytest.fixture
def server(db):
    return Server.objects.create(
        nome="demo", indirizzo="10.0.0.5", ruolo="server", chiave_host=CHIAVE
    )


def admin():
    u = amministratore()
    u.email = "admin@esempio.invalid"
    u.save()
    return u


def test_elenco_dal_server(ambiente, server):
    assert ripristino.elenco(server) == ELENCO


def test_programma_esegui_una_volta(ambiente, server):
    u = admin()
    r = ripristino.programma(server, u, ELENCO[1])
    assert r.stato == "in_attesa" and r.parte_il > timezone.now()
    assert len(mail.outbox) == 1 and ELENCO[1] in mail.outbox[0].body
    assert ripristino.esegui(r).stato == "in_attesa"  # non ancora l'ora
    with pytest.raises(reinstalla.Errore, match="già un ripristino"):
        ripristino.programma(server, u, ELENCO[0])
    Ripristino.objects.filter(pk=r.pk).update(parte_il=timezone.now() - timedelta(seconds=1))
    assert [x.pk for x in ripristino.scaduti()] == [r.pk]
    assert ripristino.esegui(r).stato == "avviata"
    assert ambiente["finto"].richieste[-1] == {"comando": "ripristina", "backup": ELENCO[1]}
    n = len(ambiente["finto"].richieste)
    assert ripristino.esegui(r).stato == "avviata" and len(ambiente["finto"].richieste) == n


def test_backup_non_in_elenco_e_annulla(ambiente, server):
    u = admin()
    with pytest.raises(reinstalla.Errore, match="non presente"):
        ripristino.programma(server, u, "../../etc/shadow")
    r = ripristino.programma(server, u, ELENCO[0])
    assert ripristino.annulla(r, u).stato == "annullata"
    with pytest.raises(reinstalla.Errore):
        ripristino.annulla(r, u)


def test_senza_email_non_parte(ambiente, server):
    u = admin()
    u.email = ""
    u.save()
    with pytest.raises(reinstalla.Errore, match="email"):
        ripristino.programma(server, u, ELENCO[0])
    assert not Ripristino.objects.exists()


@pytest.mark.parametrize("ruolo", ["proxy", "backup"])
def test_solo_server_con_dati(ambiente, db, client, ruolo):
    s = Server.objects.create(nome="x", indirizzo="10.0.0.6", ruolo=ruolo, chiave_host=CHIAVE)
    u = admin()
    with pytest.raises(reinstalla.Errore):
        ripristino.programma(s, u, ELENCO[0])
    client.force_login(u)
    assert client.get(f"/dashboard/server/{s.pk}/ripristina/").status_code == 404


def test_vista(ambiente, server, client, monkeypatch):
    from eduwisp_dashboard import views

    client.force_login(admin())
    url = f"/dashboard/server/{server.pk}/ripristina/"
    html = client.get(url).content.decode()
    assert ELENCO[0] in html and ELENCO[1] in html

    def manda(nome, ok=True, backup=ELENCO[1]):
        monkeypatch.setattr(views.due_passaggi, "verifica", lambda u, c: ok)
        return client.post(url, {"nome": nome, "codice": "123456", "backup": backup})

    assert "non è quello del server" in manda("demo2").content.decode()
    assert "codice di verifica sbagliato" in manda("demo", ok=False).content.decode()
    assert "non presente" in manda("demo", backup="altro").content.decode()
    assert not Ripristino.objects.exists()
    assert AuditEvent.objects.filter(action=Action.DASHBOARD_ACTION).count() == 3
    assert manda("demo").status_code == 302
    r = Ripristino.objects.get()
    assert (
        "Annulla il ripristino"
        in client.get(f"/dashboard/server/{server.pk}/azioni/").content.decode()
    )
    assert client.post(f"/dashboard/ripristini/{r.pk}/annulla/").status_code == 302
    r.refresh_from_db()
    assert r.stato == "annullata"


def agente():
    p = Path(__file__).resolve().parents[1] / "agente" / "eduwisp-ripristina"
    loader = importlib.machinery.SourceFileLoader("eduwisp_ripristina", str(p))
    spec = importlib.util.spec_from_loader("eduwisp_ripristina", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def test_agente(monkeypatch):
    m = agente()
    monkeypatch.setattr(m.os.path, "exists", lambda p: True)
    monkeypatch.setattr(m, "elenco", lambda: ELENCO)
    monkeypatch.setattr(m, "in_corso", lambda: False)
    lanciati = []
    monkeypatch.setattr(m, "_esegui", lambda *a, **k: (lanciati.append(a), (0, "", ""))[1])
    monkeypatch.setattr(m.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(m.os, "makedirs", lambda *a, **k: None)
    assert m.esegui('{"comando": "elenco"}')["backup"] == ELENCO
    assert m.esegui("non json")["esito"] == "errore"
    assert m.esegui('{"comando": "cancella"}')["esito"] == "errore"
    for cattivo in ("../x", "-rf", "altro", 5, "a;b"):
        assert (
            m.esegui(json.dumps({"comando": "ripristina", "backup": cattivo}))["esito"] == "errore"
        )
    assert not lanciati
    d = m.esegui(json.dumps({"comando": "ripristina", "backup": ELENCO[0]}))
    assert d["esito"] == "avviata"
    # Il nome arriva come argomento separato, mai dentro il testo della shell.
    assert lanciati[-1][-1] == ELENCO[0] and ELENCO[0] not in lanciati[-1][-3]
    monkeypatch.setattr(m, "in_corso", lambda: True)
    assert (
        "già" in m.esegui(json.dumps({"comando": "ripristina", "backup": ELENCO[0]}))["messaggio"]
    )
