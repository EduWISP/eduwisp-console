# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
import importlib.machinery
import importlib.util
import json
import tempfile
import types
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from eduwisp_audit.models import Action, AuditEvent
from eduwisp_users.models import TwoFactor

from eduwisp_dashboard import raccolta
from eduwisp_dashboard.models import Server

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


def test_lettura_buona_e_problemi(server, monkeypatch):
    scritto = []
    vero = tempfile.NamedTemporaryFile

    class Registra:
        def __init__(self, *a, **k):
            self.f = vero(*a, **k)
            self.name = self.f.name

        def __enter__(self):
            self.f.__enter__()
            return self

        def __exit__(self, *a):
            return self.f.__exit__(*a)

        def write(self, testo):
            scritto.append(testo)
            return self.f.write(testo)

        def flush(self):
            self.f.flush()

    monkeypatch.setattr(raccolta, "tempfile", types.SimpleNamespace(NamedTemporaryFile=Registra))
    r = raccolta.leggi(server, esegui=lambda args: json.dumps(BUONO))
    assert r.ok and r.dati["lynis"] == 85
    assert scritto == [f"[10.0.0.5]:2400 {CHIAVE}\n"]
    assert raccolta.problemi(r) == ["disco quasi pieno", "aggiornamenti di sicurezza"]


def test_lettura_fallita(server):
    def rotto(args):
        raise ConnectionError("Host key verification failed.")

    r = raccolta.leggi(server, esegui=rotto)
    assert not r.ok and "Host key" in r.errore
    assert raccolta.problemi(r) == ["non raggiungibile"]


def test_accesso_solo_amministratore_con_verifica(client, server):
    assert client.get("/dashboard/").status_code == 302
    utente = get_user_model().objects.create_user("docente", password="x-lunga-1234")
    client.force_login(utente)
    assert client.get("/dashboard/").status_code == 404
    assert AuditEvent.objects.filter(action=Action.ACCESS_DENIED).exists()
    client.force_login(amministratore(verifica=False))
    assert client.get("/dashboard/").status_code == 403


def test_pagine_e_registro(client, server):
    raccolta.leggi(server, esegui=lambda a: json.dumps(BUONO))
    client.force_login(amministratore())
    html = client.get("/dashboard/").content.decode()
    assert "demo" in html and "disco quasi pieno" in html
    for scheda in ("", "dischi/", "servizi/", "backup/", "certificati/"):
        assert client.get(f"/dashboard/server/{server.pk}/{scheda}").status_code == 200
    assert client.get(f"/dashboard/server/{server.pk}/altro/").status_code == 404
    assert AuditEvent.objects.filter(action=Action.DASHBOARD_VIEW).count() == 6
    # Le richieste di frammento non riscrivono il registro a ogni clic sulle schede.
    client.get(f"/dashboard/server/{server.pk}/dischi/", HTTP_X_FRAMMENTO="1")
    assert AuditEvent.objects.filter(action=Action.DASHBOARD_VIEW).count() == 6


def test_leggi_ora_solo_post(client, server, monkeypatch):
    monkeypatch.setattr(raccolta, "_esegui", lambda a: json.dumps(BUONO))
    client.force_login(amministratore())
    assert client.get("/dashboard/leggi/").status_code == 405
    assert client.post("/dashboard/leggi/").status_code == 302
    assert server.letture.filter(ok=True).count() == 1
    assert AuditEvent.objects.filter(action=Action.DASHBOARD_ACTION).exists()


def agente_azione():
    p = Path(__file__).resolve().parents[1] / "agente" / "eduwisp-azione"
    loader = importlib.machinery.SourceFileLoader("eduwisp_azione", str(p))
    spec = importlib.util.spec_from_loader("eduwisp_azione", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def test_agente_azione_solo_dal_comando_forzato(monkeypatch):
    m = agente_azione()
    # Quello che il client chiede non conta: conta solo l'argomento del comando forzato.
    monkeypatch.setenv("SSH_ORIGINAL_COMMAND", "rm -rf /")
    assert m.esegui(["eduwisp-azione"])["messaggio"] == "azione non prevista"
    assert m.esegui(["eduwisp-azione", "cancella"])["esito"] == "errore"
    assert m.esegui(["eduwisp-azione", "backup", "altro"])["esito"] == "errore"
    chiamate = []
    monkeypatch.setattr(m, "_unita_esiste", lambda u: True)
    monkeypatch.setattr(m, "_esegui", lambda *a, **k: chiamate.append(a) or (0, ""))
    r = m.esegui(["eduwisp-azione", "backup"])
    assert r["azione"] == "backup" and r["esito"] == "avviata"
    assert chiamate == [("systemctl", "start", "--no-block", "eduwisp-backup.service")]


def test_agente_azione_unita_mancante(monkeypatch):
    m = agente_azione()
    monkeypatch.setattr(m, "_unita_esiste", lambda u: False)
    assert m.esegui(["x", "aggiorna"])["esito"] == "non disponibile"


def test_azione_usa_la_sua_chiave_e_controlla_la_risposta(server, settings):
    settings.EDUWISP_DASHBOARD_CHIAVI = "/chiavi"
    u = amministratore()
    visto = []

    def finto(args):
        visto.append(args[args.index("-i") + 1])
        return json.dumps({"azione": "backup", "esito": "avviata", "messaggio": "ok"})

    a = raccolta.esegui_azione(server, "backup", u, esegui=finto)
    assert a.riuscita and visto == ["/chiavi/chiave-backup"]
    # Una risposta per un'altra azione, o con un esito inventato, non vale come riuscita.
    a = raccolta.esegui_azione(
        server, "aggiorna", u, esegui=lambda x: json.dumps({"azione": "backup", "esito": "fatta"})
    )
    assert a.esito == "errore"
    a = raccolta.esegui_azione(
        server, "aggiorna", u, esegui=lambda x: json.dumps({"azione": "aggiorna", "esito": "boh"})
    )
    assert a.esito == "errore"


def test_backup_non_si_tocca_dalla_dashboard(db):
    s = Server.objects.create(nome="bk", indirizzo="10.0.0.6", ruolo="backup", chiave_host=CHIAVE)
    with pytest.raises(ValueError):
        raccolta.esegui_azione(s, "backup", None, esegui=lambda a: "{}")


def test_azione_con_conferma_e_registro(client, server, monkeypatch):
    chiamate = []
    monkeypatch.setattr(
        raccolta,
        "_esegui",
        lambda a: (
            chiamate.append(a)
            or json.dumps({"azione": "certificato", "esito": "fatta", "messaggio": "ricaricato"})
        ),
    )
    client.force_login(amministratore())
    url = f"/dashboard/server/{server.pk}/azione/certificato/"
    html = client.get(url).content.decode()
    assert "Conferma" in html and chiamate == []  # la pagina di conferma non fa niente
    assert client.post(url).status_code == 302
    assert len(chiamate) == 1 and server.azioni.get().esito == "fatta"
    ev = AuditEvent.objects.filter(action=Action.DASHBOARD_ACTION).get()
    assert "certificato" in json.dumps(ev.details, default=str)
    assert "ricaricato" in client.get(f"/dashboard/server/{server.pk}/azioni/").content.decode()
    assert client.get(f"/dashboard/server/{server.pk}/azione/formatta/").status_code == 404


def test_azioni_negate_senza_verifica(client, server):
    client.force_login(amministratore(verifica=False))
    assert client.post(f"/dashboard/server/{server.pk}/azione/backup/").status_code == 403
    assert not server.azioni.exists()


def test_chiave_solo_dall_elenco_fisso(settings):
    settings.EDUWISP_DASHBOARD_CHIAVI = "/chiavi"
    assert raccolta.chiave("backup") == "/chiavi/chiave-backup"
    with pytest.raises(ValueError):
        raccolta.chiave("../../root/.ssh/id_ed25519")


def test_menu_della_lingua_senza_script_nella_pagina(client, server):
    """La CSP del sito blocca gli script nella pagina: il menu si invia con il suo pulsante."""
    client.force_login(amministratore())
    html = client.get("/dashboard/").content.decode()
    assert 'name="language"' in html and "onchange" not in html
    assert '<html lang="it">' in html
    r = client.post("/i18n/setlang/", {"language": "en", "next": "/dashboard/"})
    assert r.status_code == 302
    assert '<html lang="en">' in client.get("/dashboard/").content.decode()


def test_agente_riavvio_e_registri(monkeypatch):
    m = agente_azione()
    chiamate = []
    monkeypatch.setattr(
        m, "_esegui", lambda *a, **k: chiamate.append(a) or (0, "riga 1\n" + "x" * 900)
    )
    r = m.esegui(["eduwisp-azione", "riavvia"])
    assert r["esito"] == "avviata" and chiamate[0][:3] == ("shutdown", "-r", "+1")
    r = m.esegui(["eduwisp-azione", "registri"])
    assert r["esito"] == "fatta" and r["righe"][0] == "riga 1" and len(r["righe"][1]) == 300
    assert chiamate[1][:3] == ("journalctl", "-p", "warning")


def test_riavvio_chiede_nome_e_codice(client, server, monkeypatch):
    from eduwisp_dashboard import views

    chiamate = []
    monkeypatch.setattr(
        raccolta,
        "_esegui",
        lambda a: (
            chiamate.append(a)
            or json.dumps({"azione": "riavvia", "esito": "avviata", "messaggio": "tra un minuto"})
        ),
    )
    client.force_login(amministratore())
    url = f"/dashboard/server/{server.pk}/azione/riavvia/"
    assert 'name="codice"' in client.get(url).content.decode()
    monkeypatch.setattr(views.due_passaggi, "verifica", lambda u, c: True)
    html = client.post(url, {"nome": "altro", "codice": "123456"}).content.decode()
    assert "il nome scritto non è quello del server" in html and chiamate == []
    monkeypatch.setattr(views.due_passaggi, "verifica", lambda u, c: False)
    html = client.post(url, {"nome": server.nome, "codice": "000000"}).content.decode()
    assert "codice di verifica sbagliato" in html and chiamate == []
    monkeypatch.setattr(views.due_passaggi, "verifica", lambda u, c: True)
    assert client.post(url, {"nome": server.nome, "codice": "123456"}).status_code == 302
    assert len(chiamate) == 1 and "chiave-riavvia" in " ".join(chiamate[0])
    assert server.azioni.get().esito == "avviata"


def test_registri_letti_e_non_salvati(client, server, monkeypatch):
    monkeypatch.setattr(
        raccolta,
        "_esegui",
        lambda a: json.dumps(
            {
                "azione": "registri",
                "esito": "fatta",
                "messaggio": "1 righe",
                "righe": ["2026-12-31T10:00:00 family sshd[1]: avviso di prova"],
            }
        ),
    )
    client.force_login(amministratore())
    html = client.get(f"/dashboard/server/{server.pk}/registri/").content.decode()
    assert "avviso di prova" in html and not server.azioni.exists()
    monkeypatch.setattr(
        raccolta, "_esegui", lambda a: json.dumps({"azione": "stato", "esito": "fatta"})
    )
    html = client.get(f"/dashboard/server/{server.pk}/registri/").content.decode()
    assert "il server ha risposto per un&#x27;altra azione" in html
