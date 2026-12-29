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
    assert gestione.disponibili(crea("server", "s")) == ["certificato", "collega"]
    assert gestione.disponibili(crea("backup", "b")) == ["backup"]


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
    assert "<td>demo</td>" in html and "Aggiungi un sito" in html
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
    assert (
        client.post(f"/dashboard/server/{b.pk}/gestione/proxy/", {"comando": "elenco"}).status_code
        == 404
    )
    s = crea("server", "demo.esempio.org")
    html = client.get(f"/dashboard/server/{s.pk}/gestione/").content.decode()
    assert "Let's Encrypt" in html and "Collega al backup" in html
    assert client.post(f"/dashboard/server/{s.pk}/gestione/proxy/", {}).status_code == 404
    assert client.post(f"/dashboard/server/{b.pk}/gestione/collega/", {}).status_code == 404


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


PUB = "ssh-ed25519 " + "A" * 68 + " eduwisp-backup@demo.esempio.org"
IMPRONTA = "SHA256:" + ":".join(["AB"] * 32)


class FintoCollega:
    """Server e backup insieme: ricorda chi ha ricevuto cosa."""

    def __init__(self, applica="fatta"):
        self.chiamate = []
        self.applica = applica
        self.autorizzati = []

    def __call__(self, args, riga):
        d = json.loads(riga)
        chiave = args[args.index("-i") + 1].rsplit("chiave-", 1)[1]
        self.chiamate.append((chiave, d["comando"]))
        f = chiave.split("-", 1)[1]
        r = {"azione": "gestione", "funzione": f, "esito": "fatta", "messaggio": "ok"}
        if f == "backup" and d["comando"] == "elenco":
            r.update(
                esito="elenco",
                server=self.autorizzati,
                impronta_log=IMPRONTA,
                radice="/srv/borg",
                porta_log=6514,
            )
        elif f == "backup" and d["comando"] == "aggiungi":
            self.autorizzati.append(
                {"name": d["name"], "address": d["address"], "dalla_dashboard": True}
            )
        elif f == "backup" and d["comando"] == "rimuovi":
            self.autorizzati = [x for x in self.autorizzati if x["name"] != d["name"]]
        elif d["comando"] == "prepara":
            r.update(esito="pronto", key=PUB, log_fingerprint=IMPRONTA)
        elif d["comando"] == "applica":
            r["esito"] = self.applica
            self.applicata = d
        return json.dumps(r)


@pytest.mark.django_db
def test_collega_al_backup(ambiente, monkeypatch, client):
    from eduwisp_dashboard import views

    finto = FintoCollega()
    monkeypatch.setattr(gestione, "_invia", finto)
    b = crea("backup", "backup.esempio.org")
    s = crea("server", "demo.esempio.org")
    client.force_login(amministratore())
    url = f"/dashboard/server/{s.pk}/gestione/collega/"
    monkeypatch.setattr(views.due_passaggi, "verifica", lambda u, c: True)
    r = client.post(url, {"conferma": "altro", "codice": "1", "quota": "50G"})
    assert "non è quello del server" in r.content.decode() and not finto.chiamate
    r = client.post(url, {"conferma": s.nome, "codice": "1", "quota": "50G"})
    assert r.status_code == 302
    assert [c for c, _ in finto.chiamate] == [
        "gestione-backup",
        "gestione-collega",
        "gestione-backup",
        "gestione-collega",
    ]
    assert (
        finto.applicata["host_key"] == b.chiave_host
        and finto.applicata["log_fingerprint"] == IMPRONTA
    )
    # Già autorizzato: non si rifà.
    with pytest.raises(gestione.Errore):
        gestione.collega_al_backup(s)
    html = client.get(f"/dashboard/server/{b.pk}/gestione/").content.decode()
    assert s.nome in html and "Togli l'accesso" in html


@pytest.mark.django_db
def test_collega_non_riuscito_toglie_accesso(ambiente, monkeypatch):
    finto = FintoCollega(applica="rifiutata")
    monkeypatch.setattr(gestione, "_invia", finto)
    crea("backup", "backup.esempio.org")
    s = crea("server", "demo.esempio.org")
    with pytest.raises(gestione.Errore):
        gestione.collega_al_backup(s)
    assert finto.chiamate[-1] == ("gestione-backup", "rimuovi") and not finto.autorizzati
    with pytest.raises(gestione.Errore):
        gestione.collega_al_backup(s, quota="tanto")


def test_agente_backup(tmp_path, monkeypatch):
    m = agente()
    bk = tmp_path / "bk"
    (bk).mkdir()
    (tmp_path / "srv" / ".ssh").mkdir(parents=True)
    (tmp_path / "srv" / "repos").mkdir()
    ricevi = tmp_path / "ricevi.conf"
    ricevi.write_text('module(x PermittedPeer=["SHA256:AA"])\n')
    (bk / "server.json").write_text(
        json.dumps([{"name": "family.esempio.org", "address": "10.0.0.8"}])
    )
    for nome, val in (
        ("BK", str(bk)),
        ("BK_RADICE", str(tmp_path / "srv")),
        ("BK_RSYSLOG", str(ricevi)),
        ("BK_NFT", str(tmp_path / "nft" / "d.nft")),
    ):
        monkeypatch.setattr(m, nome, val)
    comandi = []
    monkeypatch.setattr(
        m, "_esegui", lambda *a, **k: (comandi.append(a), (0, "Fingerprint=ab:cd"))[1]
    )
    monkeypatch.setattr(m.pwd, "getpwnam", lambda n: type("U", (), {"pw_uid": 0, "pw_gid": 0})())
    monkeypatch.setattr(m.os, "chown", lambda *a: None)

    def chiedi(d):
        return m.esegui(["x", "backup"], io.StringIO(json.dumps(d) + "\n"))

    nuovo = {
        "comando": "aggiungi",
        "name": "demo.esempio.org",
        "address": "10.0.0.5",
        "key": PUB,
        "log_fingerprint": IMPRONTA,
        "quota": "50G",
    }
    for campo, cattivo in (
        ("name", "../x"),
        ("address", "1.2.3.4;rm"),
        ("key", "ssh-rsa x"),
        ("log_fingerprint", "x"),
        ("quota", "50T"),
    ):
        assert chiedi({**nuovo, campo: cattivo})["esito"] == "rifiutata"
    assert chiedi({**nuovo, "name": "family.esempio.org"})["esito"] == "rifiutata"
    assert chiedi(nuovo)["esito"] == "fatta"
    chiavi = (tmp_path / "srv" / ".ssh" / "authorized_keys").read_text()
    assert (
        "--restrict-to-repository" in chiavi
        and 'from="10.0.0.5"' in chiavi
        and "--append-only" in chiavi
    )
    assert IMPRONTA in ricevi.read_text() and "SHA256:AA" in ricevi.read_text()
    assert "10.0.0.5" in (tmp_path / "nft" / "d.nft").read_text()
    assert (tmp_path / "srv" / "repos" / "demo.esempio.org").is_dir()
    e = chiedi({"comando": "elenco"})
    assert [x["dalla_dashboard"] for x in e["server"]] == [False, True] and "key" not in e[
        "server"
    ][1]
    assert chiedi({"comando": "rimuovi", "name": "family.esempio.org"})["esito"] == "rifiutata"
    assert chiedi({"comando": "rimuovi", "name": "demo.esempio.org"})["esito"] == "fatta"
    assert PUB not in (tmp_path / "srv" / ".ssh" / "authorized_keys").read_text()
    assert IMPRONTA not in ricevi.read_text()
    assert (tmp_path / "srv" / "repos" / "demo.esempio.org").is_dir()  # l'archivio resta


def test_agente_collega(tmp_path, monkeypatch):
    m = agente()
    sbin = tmp_path / "sbin"
    sbin.mkdir()
    for n in ("eduwisp-backup", "eduwisp-backup-verify"):
        (sbin / n).write_text(
            "export BORG_REPO=/var/backups/eduwisp/borg\n"
            "ssh -o StrictHostKeyChecking=accept-new\n"
            "    borg compact\n"
        )
    cert = tmp_path / "cert"
    for nome, val in (
        ("SBIN", str(sbin)),
        ("SSH_DIR", str(tmp_path / "ssh")),
        ("LOG_CERT", str(cert)),
        ("RSYSLOG_CONF", str(tmp_path / "rsyslog.conf")),
    ):
        monkeypatch.setattr(m, nome, val)
    comandi = []

    def esegui(*a, **k):
        comandi.append(a)
        if a[0] == "ssh-keygen":
            (tmp_path / "ssh" / "eduwisp_backup.pub").write_text(PUB + "\n")
        if a[0] == "openssl" and a[1] == "req":
            cert.mkdir(exist_ok=True)
            (cert / "certificato.pem").write_text("x")
            (cert / "chiave.pem").write_text("x")
        return 0, "Fingerprint=ab:cd"

    monkeypatch.setattr(m, "_esegui", esegui)

    def chiedi(d):
        return m.esegui(["x", "collega"], io.StringIO(json.dumps(d) + "\n"))

    p = chiedi({"comando": "prepara"})
    assert p["esito"] == "pronto" and p["key"] == PUB and p["log_fingerprint"] == "SHA256:AB:CD"
    host = "ssh-ed25519 " + "B" * 68
    buono = {
        "comando": "applica",
        "name": "demo.esempio.org",
        "address": "10.0.0.9",
        "port": 2400,
        "root": "/srv/borg",
        "host_key": host,
        "log_fingerprint": IMPRONTA,
        "log_port": 6514,
    }
    for campo, cattivo in (
        ("address", "x;y"),
        ("host_key", "ssh-rsa A"),
        ("root", "/srv/../x y"),
        ("port", "a"),
    ):
        assert chiedi({**buono, campo: cattivo})["esito"] == "rifiutata"
    assert chiedi(buono)["esito"] == "fatta"
    testo = (sbin / "eduwisp-backup").read_text()
    assert "export BORG_REPO=ssh://borg@10.0.0.9:2400/srv/borg/repos/demo.esempio.org" in testo
    assert "accept-new" not in testo and "borg compact" not in testo
    assert (tmp_path / "ssh" / "known_hosts").read_text() == f"[10.0.0.9]:2400 {host}\n"
    assert IMPRONTA in (tmp_path / "rsyslog.conf").read_text()
    assert any(a[-1] == "init" for a in comandi)
