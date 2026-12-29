# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from eduwisp_audit.models import Action, AuditEvent
from eduwisp_users.models import TwoFactor

from eduwisp_console import raccolta
from eduwisp_console.models import Server

CHIAVE = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEsempioEsempioEsempioEsempioEsempio"
BUONO = {
    "agente": 1,
    "nome": "demo.esempio",
    "ruolo": "server",
    "versione_iso": "EduWISP 1.2.8",
    "acceso_da_s": 86400,
    "carico": 0.4,
    "dischi": [{"punto": "/", "totale_gb": 30.0, "usato_pct": 91}],
    "servizi_falliti": [],
    "backup": [{"unita": "eduwisp-backup.service", "esito": "success", "fine": "ieri"}],
    "certificati": [{"file": "/etc/ssl/eduwisp/sito.pem", "scade": "2027-03-01", "giorni": 60}],
    "lynis": 85,
    "aggiornamenti": {"disponibili": 2, "sicurezza": 1},
    "riavvio_richiesto": False,
}


def agente():
    p = Path(__file__).resolve().parents[1] / "agente" / "eduwisp-stato"
    loader = importlib.machinery.SourceFileLoader("eduwisp_stato", str(p))
    spec = importlib.util.spec_from_loader("eduwisp_stato", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


@pytest.fixture
def server(db):
    return Server.objects.create(
        nome="demo", indirizzo="10.0.0.5", ruolo="server", chiave_host=CHIAVE
    )


def amministratore(verifica=True):
    u = get_user_model().objects.create_superuser("admin", "a@esempio.invalid", "x-lunga-1234")
    if verifica:
        TwoFactor.objects.create(user=u, secret_encrypted="x", confirmed_at=timezone.now())
    return u


def test_agente_analisi():
    m = agente()
    assert m.lynis("x=1\nhardening_index=77\n") == 77
    assert m.aggiornamenti(
        "Inst a [1] (2 Debian-Security:13/stable-security [amd64])\nInst b\n"
    ) == {
        "disponibili": 2,
        "sicurezza": 1,
    }
    assert m.servizi_falliti("nginx.service loaded failed failed x\n") == ["nginx.service"]
    assert m.certificati("ssl_certificate /etc/ssl/certs/ssl-cert-snakeoil.pem;\n") == []


def test_pulisci_scarta_campi_e_tipi_inattesi():
    sporco = dict(BUONO, extra="rm -rf /", lynis="85", nome="x" * 500, riavvio_richiesto="sì")
    sporco["dischi"] = [{"punto": "/", "usato_pct": True}, "non un disco"]
    d = raccolta.pulisci(sporco)
    assert "extra" not in d
    assert d["lynis"] is None and len(d["nome"]) == 100 and d["riavvio_richiesto"] is False
    assert d["dischi"] == [{"punto": "/", "totale_gb": None, "usato_pct": None}]
    with pytest.raises(ValueError):
        raccolta.pulisci(["non un dizionario"])


def test_comando_ssh_senza_comando_remoto_e_chiave_host_fissa(server):
    c = raccolta.comando(server, "/chiave", "/kh")
    assert c[-1] == "root@10.0.0.5"
    assert "StrictHostKeyChecking=yes" in c and "UserKnownHostsFile=/kh" in c
    assert "BatchMode=yes" in c and "IdentitiesOnly=yes" in c


def test_lettura_buona_e_problemi(server):
    visto = {}

    def finto(args):
        kh = next(a for a in args if a.startswith("UserKnownHostsFile="))
        visto["kh"] = Path(kh.split("=", 1)[1]).read_text()
        return json.dumps(BUONO)

    r = raccolta.leggi(server, esegui=finto)
    assert r.ok and r.dati["lynis"] == 85
    assert visto["kh"] == f"[10.0.0.5]:2400 {CHIAVE}\n"
    assert raccolta.problemi(r) == ["disco quasi pieno", "aggiornamenti di sicurezza"]


def test_lettura_fallita(server):
    def rotto(args):
        raise ConnectionError("Host key verification failed.")

    r = raccolta.leggi(server, esegui=rotto)
    assert not r.ok and "Host key" in r.errore
    assert raccolta.problemi(r) == ["non raggiungibile"]


def test_accesso_solo_amministratore_con_verifica(client, server):
    assert client.get("/console/").status_code == 302
    utente = get_user_model().objects.create_user("docente", password="x-lunga-1234")
    client.force_login(utente)
    assert client.get("/console/").status_code == 404
    assert AuditEvent.objects.filter(action=Action.ACCESS_DENIED).exists()
    client.force_login(amministratore(verifica=False))
    assert client.get("/console/").status_code == 403


def test_pagine_e_registro(client, server):
    raccolta.leggi(server, esegui=lambda a: json.dumps(BUONO))
    client.force_login(amministratore())
    html = client.get("/console/").content.decode()
    assert "demo" in html and "disco quasi pieno" in html
    for scheda in ("", "dischi/", "servizi/", "backup/", "certificati/"):
        assert client.get(f"/console/server/{server.pk}/{scheda}").status_code == 200
    assert client.get(f"/console/server/{server.pk}/altro/").status_code == 404
    assert AuditEvent.objects.filter(action=Action.CONSOLE_VIEW).count() == 6
    # Le richieste di frammento non riscrivono il registro a ogni clic sulle schede.
    client.get(f"/console/server/{server.pk}/dischi/", HTTP_X_FRAMMENTO="1")
    assert AuditEvent.objects.filter(action=Action.CONSOLE_VIEW).count() == 6


def test_leggi_ora_solo_post(client, server, monkeypatch):
    monkeypatch.setattr(raccolta, "_esegui", lambda a: json.dumps(BUONO))
    client.force_login(amministratore())
    assert client.get("/console/leggi/").status_code == 405
    assert client.post("/console/leggi/").status_code == 302
    assert server.letture.filter(ok=True).count() == 1
    assert AuditEvent.objects.filter(action=Action.CONSOLE_ACTION).exists()
