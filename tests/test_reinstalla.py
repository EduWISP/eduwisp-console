# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Reinstallazione dalla dashboard (ADR-0044; analisi dei rischi R5-R9)."""

import importlib.machinery
import importlib.util
import io
import json
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from django.core import mail
from django.utils import timezone
from eduwisp_audit.models import Action, AuditEvent

from eduwisp_dashboard import reinstalla
from eduwisp_dashboard.models import Reinstallazione, Server

from .test_dashboard import CHIAVE, amministratore

RISPOSTE = json.dumps({"eduwisp": 1, "macchine": {"demo": {"mac": ["52:54:00:aa:bb:cc"]}}}).encode()
PASSWORD = "password-della-chiave-1"


@pytest.fixture
def ambiente(tmp_path, settings, monkeypatch):
    chiavi, iso, run = tmp_path / "chiavi", tmp_path / "iso", tmp_path / "run"
    chiavi.mkdir()
    iso.mkdir()
    subprocess.run(
        [
            "ssh-keygen",
            "-q",
            "-t",
            "ed25519",
            "-N",
            PASSWORD,
            "-f",
            str(chiavi / "chiave-reinstalla"),
        ],
        check=True,
    )
    (iso / "eduwisp-1.2.9.iso").write_bytes(b"ISO" * 1000)
    (iso / "eduwisp-1.2.9.iso.asc").write_text("-----BEGIN PGP SIGNATURE-----\nx\n")
    (iso / "senza-firma.iso").write_bytes(b"x")
    settings.EDUWISP_DASHBOARD_CHIAVI = str(chiavi)
    settings.EDUWISP_DASHBOARD_ISO = str(iso)
    settings.EDUWISP_DASHBOARD_TEMPORANEI = str(run)
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    tracce = []
    monkeypatch.setattr(reinstalla, "traccia", tracce.append)
    firma = {"ok": True}
    monkeypatch.setattr(
        reinstalla,
        "verifica_firma",
        lambda p: (
            None if firma["ok"] else (_ for _ in ()).throw(reinstalla.Errore("firma non valida"))
        ),
    )
    return {"run": run, "chiavi": chiavi, "tracce": tracce, "firma": firma}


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


def test_programma_e_annulla(ambiente, server):
    u = admin()
    r = reinstalla.programma(server, u, "eduwisp-1.2.9.iso", RISPOSTE, PASSWORD)
    assert r.stato == "in_attesa"
    assert timedelta(minutes=9) < r.parte_il - timezone.now() <= timedelta(minutes=10)
    chiave = ambiente["run"] / f"reinstalla-{r.pk}"
    assert chiave.stat().st_mode & 0o777 == 0o600
    serialization.load_ssh_private_key(chiave.read_bytes(), None)  # sbloccata, solo in /run
    assert len(mail.outbox) == 1 and "demo" in mail.outbox[0].subject
    assert any("programmata" in t for t in ambiente["tracce"])
    with pytest.raises(reinstalla.Errore, match="già"):
        reinstalla.programma(server, u, "eduwisp-1.2.9.iso", RISPOSTE, PASSWORD)
    reinstalla.annulla(r, u)
    r.refresh_from_db()
    assert r.stato == "annullata" and not chiave.exists()
    assert not (ambiente["run"] / f"reinstalla-{r.pk}.json").exists()


@pytest.mark.parametrize(
    ("iso", "password", "risposte", "errore"),
    [
        ("eduwisp-1.2.9.iso", "sbagliata", RISPOSTE, "password"),
        ("../chiavi/chiave-reinstalla", PASSWORD, RISPOSTE, "ISO non disponibile"),
        ("senza-firma.iso", PASSWORD, RISPOSTE, "ISO non disponibile"),
        ("eduwisp-1.2.9.iso", PASSWORD, b'{"sito": "x"}', "macchine"),
        ("eduwisp-1.2.9.iso", PASSWORD, b"non json", "JSON"),
    ],
)
def test_rifiuti(ambiente, server, iso, password, risposte, errore):
    with pytest.raises(reinstalla.Errore, match=errore):
        reinstalla.programma(server, admin(), iso, risposte, password)
    assert not Reinstallazione.objects.exists()
    assert not ambiente["run"].exists() or not any(ambiente["run"].iterdir())


def test_firma_non_valida_e_chiave_non_cifrata(ambiente, server):
    u = admin()
    ambiente["firma"]["ok"] = False
    with pytest.raises(reinstalla.Errore, match="firma"):
        reinstalla.programma(server, u, "eduwisp-1.2.9.iso", RISPOSTE, PASSWORD)
    ambiente["firma"]["ok"] = True
    k = ambiente["chiavi"] / "chiave-reinstalla"
    k.unlink()
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(k)], check=True)
    with pytest.raises(reinstalla.Errore, match="cifrata"):
        reinstalla.programma(server, u, "eduwisp-1.2.9.iso", RISPOSTE, "")


def test_senza_email_non_parte(ambiente, server):
    u = amministratore()
    u.email = ""
    u.save()
    with pytest.raises(reinstalla.Errore, match="email"):
        reinstalla.programma(server, u, "eduwisp-1.2.9.iso", RISPOSTE, PASSWORD)
    assert not Reinstallazione.objects.exists()


def test_backup_mai(ambiente, db):
    s = Server.objects.create(nome="bk", indirizzo="10.0.0.6", ruolo="backup", chiave_host=CHIAVE)
    with pytest.raises(reinstalla.Errore, match="backup"):
        reinstalla.programma(s, admin(), "eduwisp-1.2.9.iso", RISPOSTE, PASSWORD)


def test_esegui_solo_all_ora_e_poi_pulisce(ambiente, server):
    r = reinstalla.programma(server, admin(), "eduwisp-1.2.9.iso", RISPOSTE, PASSWORD)
    visto = {}

    def invia(args, testata, iso):
        visto["chiave"] = args[args.index("-i") + 1]
        visto["testata"] = json.loads(testata)
        return json.dumps({"azione": "reinstalla", "esito": "avviata", "messaggio": "riavvio"})

    assert reinstalla.esegui(r, invia=invia).stato == "in_attesa" and not visto
    Reinstallazione.objects.filter(pk=r.pk).update(parte_il=timezone.now())
    assert [x.pk for x in reinstalla.scadute()] == [r.pk]
    r = reinstalla.esegui(r, invia=invia)
    assert r.stato == "avviata"
    assert visto["chiave"] == str(ambiente["run"] / f"reinstalla-{r.pk}")
    assert visto["testata"]["dimensione_iso"] == 3000
    assert visto["testata"]["risposte"]["macchine"]["demo"]["mac"] == ["52:54:00:aa:bb:cc"]
    assert not any(ambiente["run"].iterdir())
    assert reinstalla.esegui(r, invia=invia).stato == "avviata"  # una volta sola


def test_vista_controlla_nome_e_codice(ambiente, server, client, monkeypatch):
    from eduwisp_dashboard import views

    client.force_login(admin())
    url = f"/dashboard/server/{server.pk}/reinstalla/"
    assert "Scrivi il nome del server" in client.get(url).content.decode()

    def manda(nome, ok=True):
        monkeypatch.setattr(views.due_passaggi, "verifica", lambda u, c: ok)
        return client.post(
            url,
            {
                "nome": nome,
                "codice": "123456",
                "password": PASSWORD,
                "iso": "eduwisp-1.2.9.iso",
                "risposte": io.BytesIO(RISPOSTE),
            },
        )

    assert "non è quello del server" in manda("demo2").content.decode()
    assert "codice di verifica sbagliato" in manda("demo", ok=False).content.decode()
    assert not Reinstallazione.objects.exists()
    assert AuditEvent.objects.filter(action=Action.DASHBOARD_ACTION).count() == 2
    assert manda("demo").status_code == 302
    r = Reinstallazione.objects.get()
    html = client.get(f"/dashboard/server/{server.pk}/azioni/").content.decode()
    assert "Annulla la reinstallazione" in html
    assert client.post(f"/dashboard/reinstallazioni/{r.pk}/annulla/").status_code == 302
    r.refresh_from_db()
    assert r.stato == "annullata"


def test_vista_backup_404(ambiente, client, db):
    s = Server.objects.create(nome="bk", indirizzo="10.0.0.6", ruolo="backup", chiave_host=CHIAVE)
    client.force_login(admin())
    assert client.get(f"/dashboard/server/{s.pk}/reinstalla/").status_code == 404


def agente():
    p = Path(__file__).resolve().parents[1] / "agente" / "eduwisp-reinstalla"
    loader = importlib.machinery.SourceFileLoader("eduwisp_reinstalla", str(p))
    spec = importlib.util.spec_from_loader("eduwisp_reinstalla", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def test_agente_testata_e_macchina():
    m = agente()
    buona = {"dimensione_iso": 10, "firma": "-----BEGIN PGP SIGNATURE-----", "risposte": {}}
    assert m.leggi_testata(io.BytesIO(json.dumps(buona).encode() + b"\nISO"))[0] == 10
    for cattiva in (
        dict(buona, dimensione_iso=True),
        dict(buona, dimensione_iso=10 * 1024**3),
        dict(buona, firma="niente"),
        dict(buona, risposte=[]),
    ):
        with pytest.raises(m.Rifiuto):
            m.leggi_testata(io.BytesIO(json.dumps(cattiva).encode() + b"\n"))
    with pytest.raises(m.Rifiuto):
        m.leggi_testata(io.BytesIO(b"x" * (m.MASSIMO_TESTATA + 10)))
    risposte = json.loads(RISPOSTE)
    assert m.contiene_questa_macchina(risposte, {"52:54:00:aa:bb:cc"})
    assert not m.contiene_questa_macchina(risposte, {"52:54:00:00:00:01"})
    doppia = {"macchine": {"a": {"mac": "52:54:00:aa:bb:cc"}, "b": {"mac": ["52:54:00:AA:BB:CC"]}}}
    assert not m.contiene_questa_macchina(doppia, {"52:54:00:aa:bb:cc"})


def test_agente_voce_grub_e_backup(monkeypatch):
    m = agente()
    v = m.voce_grub()
    assert "--id eduwisp-reinstalla" in v and "toram" in v and "eduwisp.reinstalla" in v
    assert "findiso=/eduwisp-reinstalla/eduwisp.iso" in v
    monkeypatch.setattr(m.os.path, "isdir", lambda p: p == "/etc/eduwisp-backup")
    with pytest.raises(m.Rifiuto, match="backup"):
        m.controlli_iniziali()
