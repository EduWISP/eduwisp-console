# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Funzioni del pannello di gestione nella dashboard (ADR-0044, «tutto dalla dashboard»)."""

import importlib.machinery
import importlib.util
import io
import json
from pathlib import Path

import pytest
from eduwisp_audit.models import Action, AuditEvent

from eduwisp_dashboard import gestione, reinstalla
from eduwisp_dashboard.models import Server

from .test_dashboard import CHIAVE, amministratore

SITI = [{"name": "demo", "domains": ["demo.esempio.org"], "address": "10.0.0.5", "port": 8443}]


class Finto:
    """Il server: risponde come l'agente eduwisp-gestione e ricorda le richieste."""

    def __init__(self, esito="fatta"):
        self.richieste = []
        self.esito = esito
        self.siti = list(SITI)

    def __call__(self, args, riga):
        d = json.loads(riga)
        self.richieste.append((args, d))
        funzione = (
            "proxy"
            if "comando" in d and d["comando"] in ("elenco", "aggiungi", "rimuovi")
            else "certificato"
        )
        if d["comando"] == "elenco":
            return json.dumps(
                {"azione": "gestione", "funzione": "proxy", "esito": "elenco", "siti": self.siti}
            )
        if d["comando"] == "aggiungi" and self.esito == "fatta":
            self.siti.append(d["sito"])
        if d["comando"] == "rimuovi" and self.esito == "fatta":
            self.siti = [s for s in self.siti if s["name"] != d["name"]]
        return json.dumps(
            {
                "azione": "gestione",
                "funzione": funzione,
                "esito": self.esito,
                "messaggio": "ok",
                "siti": self.siti,
            }
        )


@pytest.fixture
def ambiente(tmp_path, settings, monkeypatch):
    settings.EDUWISP_DASHBOARD_CHIAVI = str(tmp_path)
    monkeypatch.setattr(reinstalla, "traccia", lambda t: None)
    finto = Finto()
    monkeypatch.setattr(gestione, "_invia", finto)
    return finto


def crea(ruolo, nome="x"):
    return Server.objects.create(nome=nome, indirizzo="10.0.0.6", ruolo=ruolo, chiave_host=CHIAVE)


@pytest.mark.django_db
def test_funzioni_per_ruolo():
    assert gestione.disponibili(crea("proxy", "p")) == ["proxy"]
    assert gestione.disponibili(crea("server", "s")) == ["certificato"]
    assert gestione.disponibili(crea("backup", "b")) == []


@pytest.mark.django_db
def test_chiave_per_funzione(ambiente):
    p = crea("proxy")
    assert gestione.siti_proxy(p) == SITI
    args = ambiente.richieste[-1][0]
    assert args[args.index("-i") + 1].endswith("chiave-gestione-proxy")
    with pytest.raises(gestione.Errore):
        gestione.certificato(p, "rinnova")  # il proxy non ha la funzione certificato


@pytest.mark.parametrize(
    "campi",
    [
        ("Demo", "a.org", "10.0.0.1", "8443"),
        ("demo", "", "10.0.0.1", "8443"),
        ("demo", "non dominio", "10.0.0.1", "8443"),
        ("demo", "a.org", "10.0.0.1;rm", "8443"),
        ("demo", "a.org", "10.0.0.1", "0"),
        ("demo", "a.org", "10.0.0.1", "x"),
    ],
)
def test_nuovo_sito_rifiutato(campi):
    with pytest.raises(gestione.Errore):
        gestione.nuovo_sito(*campi)


def test_nuovo_sito():
    assert gestione.nuovo_sito(" scuola ", "A.esempio.org, b.esempio.org.", "10.0.0.7", "8443") == {
        "name": "scuola",
        "domains": ["a.esempio.org", "b.esempio.org"],
        "address": "10.0.0.7",
        "port": 8443,
    }


@pytest.mark.django_db
def test_risposta_estranea(ambiente, monkeypatch):
    p = crea("proxy")
    monkeypatch.setattr(gestione, "_invia", lambda a, r: json.dumps({"azione": "stato"}))
    with pytest.raises(gestione.Errore):
        gestione.siti_proxy(p)
    monkeypatch.setattr(gestione, "_invia", lambda a, r: "non json")
    with pytest.raises(gestione.Errore):
        gestione.siti_proxy(p)


@pytest.mark.django_db
def test_viste_proxy(ambiente, client, monkeypatch):
    from eduwisp_dashboard import views

    p = crea("proxy", "proxy.esempio.org")
    client.force_login(amministratore())
    html = client.get(f"/dashboard/server/{p.pk}/gestione/").content.decode()
    assert "demo.esempio.org" in html and "Aggiungi un sito" in html
    url = f"/dashboard/server/{p.pk}/gestione/proxy/"
    monkeypatch.setattr(views.due_passaggi, "verifica", lambda u, c: False)
    r = client.post(
        url, {"comando": "aggiungi", "name": "nuovo", "domains": "n.org", "address": "10.0.0.8"}
    )
    assert "codice di verifica sbagliato" in r.content.decode()
    monkeypatch.setattr(views.due_passaggi, "verifica", lambda u, c: True)
    r = client.post(
        url,
        {
            "comando": "aggiungi",
            "name": "nuovo",
            "domains": "n.org",
            "address": "10.0.0.8",
            "codice": "1",
        },
    )
    assert r.status_code == 302 and any(s["name"] == "nuovo" for s in ambiente.siti)
    r = client.post(
        url, {"comando": "rimuovi", "name": "nuovo", "conferma": "altro", "codice": "1"}
    )
    assert "non è quello del sito" in r.content.decode()
    r = client.post(
        url, {"comando": "rimuovi", "name": "nuovo", "conferma": "nuovo", "codice": "1"}
    )
    assert r.status_code == 302 and not any(s["name"] == "nuovo" for s in ambiente.siti)
    assert AuditEvent.objects.filter(action=Action.DASHBOARD_ACTION).count() == 4


@pytest.mark.django_db
def test_scheda_solo_dove_serve(ambiente, client):
    client.force_login(amministratore())
    b = crea("backup", "backup.esempio.org")
    assert client.get(f"/dashboard/server/{b.pk}/gestione/").status_code == 404
    assert (
        client.post(f"/dashboard/server/{b.pk}/gestione/proxy/", {"comando": "elenco"}).status_code
        == 404
    )
    s = crea("server", "demo.esempio.org")
    assert "Let's Encrypt" in client.get(f"/dashboard/server/{s.pk}/gestione/").content.decode()
    assert client.post(f"/dashboard/server/{s.pk}/gestione/proxy/", {}).status_code == 404


def agente():
    p = Path(__file__).resolve().parents[1] / "agente" / "eduwisp-gestione"
    loader = importlib.machinery.SourceFileLoader("eduwisp_gestione", str(p))
    spec = importlib.util.spec_from_loader("eduwisp_gestione", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def test_agente(tmp_path, monkeypatch):
    m = agente()
    siti = tmp_path / "sites.json"
    siti.write_text(json.dumps(SITI))
    monkeypatch.setattr(m, "SITI", str(siti))
    monkeypatch.setattr(m, "CARTELLA", str(tmp_path))
    inviate = []

    def attendi(nome, req, attesa):
        inviate.append((nome, req))
        return True, "Fatto."

    monkeypatch.setattr(m, "_attendi", attendi)

    def chiedi(funzione, d):
        return m.esegui(["eduwisp-gestione", funzione], io.StringIO(json.dumps(d) + "\n"))

    assert chiedi("proxy", {"comando": "elenco"})["siti"] == SITI
    assert chiedi("altro", {"comando": "elenco"})["esito"] == "errore"
    assert m.esegui(["x", "proxy"], io.StringIO("non json\n"))["esito"] == "errore"
    assert chiedi("proxy", {"comando": "rimuovi", "name": "nessuno"})["esito"] == "rifiutata"
    assert (
        chiedi("proxy", {"comando": "aggiungi", "sito": {"name": "demo"}})["esito"] == "rifiutata"
    )
    assert (
        chiedi("proxy", {"comando": "aggiungi", "sito": {"name": "../x"}})["esito"] == "rifiutata"
    )
    assert not inviate
    nuovo = {
        "name": "scuola",
        "domains": ["s.org"],
        "address": "10.0.0.7",
        "port": 8443,
        "extra": 1,
    }
    assert chiedi("proxy", {"comando": "aggiungi", "sito": nuovo})["esito"] == "fatta"
    nome, req = inviate[-1]
    assert nome == "proxy" and req["siti"][-1] == {
        k: nuovo[k] for k in ("name", "domains", "address", "port")
    }
    assert chiedi("certificato", {"comando": "letsencrypt", "email": "non"})["esito"] == "rifiutata"
    assert chiedi("certificato", {"comando": "carica"})["esito"] == "rifiutata"
    assert (
        chiedi("certificato", {"comando": "letsencrypt", "email": "it@esempio.org"})["esito"]
        == "fatta"
    )
    assert inviate[-1][0] == "cert" and inviate[-1][1]["metodo"] == "http01"
