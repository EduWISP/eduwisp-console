# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Console dei server con l'interfaccia ad albero: per ora sola lettura (ADR-0044, punto 4).

Entra solo l'amministratore di sistema con la verifica in due passaggi attiva (R2). Ogni
apertura e ogni lettura chiesta a mano finiscono nel registro (R9).
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.views import LogoutView, redirect_to_login
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from eduwisp_audit.log import record
from eduwisp_audit.models import Action
from eduwisp_users import due_passaggi
from eduwisp_users.web_due_passaggi import LoginConCodice

from . import raccolta
from .models import Server

SCHEDE_SERVER = [
    ("riepilogo", "Riepilogo"),
    ("dischi", "Dischi"),
    ("servizi", "Servizi"),
    ("backup", "Backup"),
    ("certificati", "Certificati"),
]


class Accedi(LoginConCodice):
    template_name = "eduwisp_console/accedi.html"


class Esci(LogoutView):
    next_page = "eduwisp_console:accedi"


def _amministratore(vista):
    @wraps(vista)
    def controlla(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), reverse("eduwisp_console:accedi"))
        if not request.user.is_superuser:
            record(Action.ACCESS_DENIED, actor=request.user, risorsa="console dei server")
            raise Http404
        if not due_passaggi.attiva(request.user):
            return render(request, "eduwisp_console/verifica.html", status=403)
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
    record(Action.CONSOLE_VIEW, actor=request.user, pagina=request.path)
    return render(request, "eduwisp_console/base.html", contesto | {"modello": modello})


@_amministratore
def riepilogo(request):
    return _pagina(request, "eduwisp_console/_riepilogo.html", {"oggetto": "tutti"})


@_amministratore
def server(request, pk, scheda="riepilogo"):
    if scheda not in dict(SCHEDE_SERVER):
        raise Http404
    s = get_object_or_404(Server, pk=pk, attivo=True)
    u = s.ultima
    return _pagina(
        request,
        "eduwisp_console/_server.html",
        {
            "oggetto": "server",
            "s": s,
            "u": u,
            "d": u.dati if u and u.ok else {},
            "problemi": raccolta.problemi(u),
            "scheda": scheda,
            "schede": SCHEDE_SERVER,
        },
    )


@_amministratore
@require_POST
def leggi_ora(request):
    for s in Server.objects.filter(attivo=True):
        raccolta.leggi(s)
    record(Action.CONSOLE_ACTION, actor=request.user, azione="lettura dello stato")
    messages.success(request, "Stato dei server letto adesso.")
    return redirect("eduwisp_console:riepilogo")
