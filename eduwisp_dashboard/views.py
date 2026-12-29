# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Dashboard dei server con l'interfaccia ad albero (ADR-0044, punto 4): stato e azioni.

Entra solo l'amministratore di sistema con la verifica in due passaggi attiva (R2). Ogni
apertura e ogni lettura chiesta a mano finiscono nel registro (R9).
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.views import LogoutView, redirect_to_login
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from eduwisp_audit.log import record
from eduwisp_audit.models import Action
from eduwisp_users import due_passaggi
from eduwisp_users.web_due_passaggi import LoginConCodice

from . import raccolta
from . import reinstalla as reinstallazione
from . import ripristino as ripristini
from .models import (
    AZIONI_PER_RUOLO,
    SPIEGAZIONE,
    Reinstallazione,
    Ripristino,
    Server,
    StatoReinstallazione,
    TipoAzione,
)

SCHEDE_SERVER = [
    ("riepilogo", "Riepilogo"),
    ("dischi", "Dischi"),
    ("servizi", "Servizi"),
    ("backup", "Backup"),
    ("certificati", "Certificati"),
    ("azioni", "Azioni"),
]


class Accedi(LoginConCodice):
    template_name = "eduwisp_dashboard/accedi.html"


class Esci(LogoutView):
    next_page = "eduwisp_dashboard:accedi"


def _amministratore(vista):
    @wraps(vista)
    def controlla(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), reverse("eduwisp_dashboard:accedi"))
        if not request.user.is_superuser:
            record(Action.ACCESS_DENIED, actor=request.user, risorsa="dashboard dei server")
            raise Http404
        if not due_passaggi.attiva(request.user):
            return render(request, "eduwisp_dashboard/verifica.html", status=403)
        return vista(request, *args, **kwargs)

    return controlla


def _righe():
    out = []
    for s in Server.objects.filter(attivo=True):
        u = s.ultima
        out.append({"server": s, "ultima": u, "problemi": raccolta.problemi(u)})
    return out


def _pagina(request, modello, contesto):
    righe = _righe()
    contesto = {"righe": righe, **contesto}
    if request.headers.get("X-Frammento") == "1":
        return render(request, modello, contesto)
    record(Action.DASHBOARD_VIEW, actor=request.user, pagina=request.path)
    return render(request, "eduwisp_dashboard/base.html", contesto | {"modello": modello})


@_amministratore
def riepilogo(request):
    return _pagina(request, "eduwisp_dashboard/_riepilogo.html", {"oggetto": "tutti"})


@_amministratore
def server(request, pk, scheda="riepilogo"):
    if scheda not in dict(SCHEDE_SERVER):
        raise Http404
    s = get_object_or_404(Server, pk=pk, attivo=True)
    u = s.ultima
    return _pagina(
        request,
        "eduwisp_dashboard/_server.html",
        {
            "oggetto": "server",
            "s": s,
            "u": u,
            "d": u.dati if u and u.ok else {},
            "problemi": raccolta.problemi(u),
            "scheda": scheda,
            "schede": SCHEDE_SERVER,
            "azioni": [(t, TipoAzione(t).label) for t in AZIONI_PER_RUOLO.get(s.ruolo, [])],
            "storia": s.azioni.select_related("chiesta_da")[:20] if scheda == "azioni" else [],
            "si_reinstalla": s.ruolo in reinstallazione.RUOLI,
            "reinstallazioni": s.reinstallazioni.select_related("chiesta_da", "chiusa_da")[:10]
            if scheda == "azioni"
            else [],
            "si_ripristina": s.ruolo in ripristini.RUOLI,
            "ripristini": s.ripristini.select_related("chiesto_da", "chiuso_da")[:10]
            if scheda == "azioni"
            else [],
        },
    )


@_amministratore
def azione(request, pk, tipo):
    """Conferma (GET) ed esecuzione (POST) di un'azione dall'elenco fisso del ruolo."""
    s = get_object_or_404(Server, pk=pk, attivo=True)
    if tipo not in AZIONI_PER_RUOLO.get(s.ruolo, []):
        raise Http404
    if request.method == "POST":
        a = raccolta.esegui_azione(s, tipo, request.user)
        record(
            Action.DASHBOARD_ACTION,
            actor=request.user,
            azione=tipo,
            server=s.nome,
            esito=a.esito,
        )
        reinstallazione.traccia(f"azione {tipo}: server={s.nome} da={request.user} esito={a.esito}")
        if a.riuscita:
            messages.success(request, f"{a.get_tipo_display()}: {a.messaggio}")
        else:
            messages.error(request, f"{a.get_tipo_display()}: {a.esito}. {a.messaggio}")
        return redirect("eduwisp_dashboard:server_scheda", s.pk, "azioni")
    return _pagina(
        request,
        "eduwisp_dashboard/_conferma.html",
        {
            "oggetto": "server",
            "s": s,
            "tipo": tipo,
            "nome_azione": TipoAzione(tipo).label,
            "spiegazione": SPIEGAZIONE[TipoAzione(tipo)],
        },
    )


@_amministratore
@require_POST
def leggi_ora(request):
    for s in Server.objects.filter(attivo=True):
        raccolta.leggi(s)
    record(Action.DASHBOARD_ACTION, actor=request.user, azione="lettura dello stato")
    messages.success(request, "Stato dei server letto adesso.")
    return redirect("eduwisp_dashboard:riepilogo")


@_amministratore
def reinstalla(request, pk):
    """Reinstallazione: nome scritto a mano, nuovo codice, password della chiave (R6)."""
    s = get_object_or_404(Server, pk=pk, attivo=True)
    if s.ruolo not in reinstallazione.RUOLI:
        raise Http404
    errore = ""
    if request.method == "POST":
        try:
            if request.POST.get("nome", "").strip() != s.nome:
                raise reinstallazione.Errore("il nome scritto non è quello del server")
            try:
                ok = due_passaggi.verifica(request.user, request.POST.get("codice", ""))
            except due_passaggi.Bloccata:
                raise reinstallazione.Errore("verifica bloccata per troppi errori") from None
            if not ok:
                raise reinstallazione.Errore("codice di verifica sbagliato")
            f = request.FILES.get("risposte")
            if f is None:
                raise reinstallazione.Errore("manca il file delle risposte (eduwisp.json)")
            r = reinstallazione.programma(
                s,
                request.user,
                request.POST.get("iso", ""),
                f.read(reinstallazione.MASSIMO_RISPOSTE + 1),
                request.POST.get("password", ""),
            )
        except reinstallazione.Errore as e:
            errore = str(e)
            record(
                Action.DASHBOARD_ACTION,
                actor=request.user,
                azione="reinstalla rifiutata",
                server=s.nome,
                motivo=errore,
            )
            reinstallazione.traccia(
                f"reinstallazione rifiutata: server={s.nome} da={request.user} motivo={errore}"
            )
        else:
            record(
                Action.DASHBOARD_ACTION,
                actor=request.user,
                azione="reinstalla programmata",
                server=s.nome,
                iso=r.iso,
                parte_il=r.parte_il.isoformat(),
            )
            messages.warning(
                request,
                f"Reinstallazione di {s.nome} alle {timezone.localtime(r.parte_il):%H:%M}: "
                "fino ad allora puoi annullarla qui sotto.",
            )
            return redirect("eduwisp_dashboard:server_scheda", s.pk, "azioni")
    return _pagina(
        request,
        "eduwisp_dashboard/_reinstalla.html",
        {
            "oggetto": "server",
            "s": s,
            "iso": reinstallazione.iso_disponibili(),
            "errore": errore,
            "minuti": int(reinstallazione.ATTESA.total_seconds() // 60),
        },
    )


@_amministratore
@require_POST
def annulla_reinstallazione(request, pk):
    r = get_object_or_404(Reinstallazione, pk=pk, stato=StatoReinstallazione.IN_ATTESA)
    try:
        reinstallazione.annulla(r, request.user)
    except reinstallazione.Errore as e:
        messages.error(request, str(e))
    else:
        record(
            Action.DASHBOARD_ACTION,
            actor=request.user,
            azione="reinstalla annullata",
            server=r.server.nome,
        )
        messages.success(request, f"Reinstallazione di {r.server.nome} annullata.")
    return redirect("eduwisp_dashboard:server_scheda", r.server.pk, "azioni")


@_amministratore
def ripristina(request, pk):
    """Ripristino da un backup scelto dall'elenco del server: nome scritto a mano, nuovo codice."""
    s = get_object_or_404(Server, pk=pk, attivo=True)
    if s.ruolo not in ripristini.RUOLI:
        raise Http404
    errore = ""
    if request.method == "POST":
        backup = request.POST.get("backup", "")
        try:
            if request.POST.get("nome", "").strip() != s.nome:
                raise reinstallazione.Errore("il nome scritto non è quello del server")
            try:
                ok = due_passaggi.verifica(request.user, request.POST.get("codice", ""))
            except due_passaggi.Bloccata:
                raise reinstallazione.Errore("verifica bloccata per troppi errori") from None
            if not ok:
                raise reinstallazione.Errore("codice di verifica sbagliato")
            r = ripristini.programma(s, request.user, backup)
        except reinstallazione.Errore as e:
            errore = str(e)
            record(
                Action.DASHBOARD_ACTION,
                actor=request.user,
                azione="ripristino rifiutato",
                server=s.nome,
                motivo=errore,
            )
            reinstallazione.traccia(
                f"ripristino rifiutato: server={s.nome} da={request.user} motivo={errore}"
            )
        else:
            record(
                Action.DASHBOARD_ACTION,
                actor=request.user,
                azione="ripristino programmato",
                server=s.nome,
                backup=r.backup,
                parte_il=r.parte_il.isoformat(),
            )
            messages.warning(
                request,
                f"Ripristino di {s.nome} dal backup {r.backup} alle "
                f"{timezone.localtime(r.parte_il):%H:%M}: fino ad allora puoi annullarlo "
                "qui sotto.",
            )
            return redirect("eduwisp_dashboard:server_scheda", s.pk, "azioni")
    try:
        elenco, errore_elenco = ripristini.elenco(s), ""
    except (reinstallazione.Errore, OSError, ValueError) as e:
        elenco, errore_elenco = [], str(e)
    return _pagina(
        request,
        "eduwisp_dashboard/_ripristina.html",
        {
            "oggetto": "server",
            "s": s,
            "elenco": elenco,
            "errore": errore or errore_elenco,
            "minuti": int(reinstallazione.ATTESA.total_seconds() // 60),
        },
    )


@_amministratore
@require_POST
def annulla_ripristino(request, pk):
    r = get_object_or_404(Ripristino, pk=pk, stato=StatoReinstallazione.IN_ATTESA)
    try:
        ripristini.annulla(r, request.user)
    except reinstallazione.Errore as e:
        messages.error(request, str(e))
    else:
        record(
            Action.DASHBOARD_ACTION,
            actor=request.user,
            azione="ripristino annullato",
            server=r.server.nome,
        )
        messages.success(request, f"Ripristino di {r.server.nome} annullato.")
    return redirect("eduwisp_dashboard:server_scheda", r.server.pk, "azioni")
