# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
from django.urls import path

from . import views

app_name = "eduwisp_dashboard"

urlpatterns = [
    path("dashboard/accedi/", views.Accedi.as_view(), name="accedi"),
    path("dashboard/esci/", views.Esci.as_view(), name="esci"),
    path("dashboard/", views.riepilogo, name="riepilogo"),
    path("dashboard/leggi/", views.leggi_ora, name="leggi_ora"),
    path("dashboard/server/<int:pk>/", views.server, name="server"),
    path("dashboard/server/<int:pk>/azione/<slug:tipo>/", views.azione, name="azione"),
    path("dashboard/server/<int:pk>/reinstalla/", views.reinstalla, name="reinstalla"),
    path(
        "dashboard/reinstallazioni/<int:pk>/annulla/",
        views.annulla_reinstallazione,
        name="annulla_reinstallazione",
    ),
    path("dashboard/server/<int:pk>/ripristina/", views.ripristina, name="ripristina"),
    path(
        "dashboard/ripristini/<int:pk>/annulla/",
        views.annulla_ripristino,
        name="annulla_ripristino",
    ),
    path("dashboard/server/<int:pk>/gestione/proxy/", views.gestione_proxy, name="gestione_proxy"),
    path(
        "dashboard/server/<int:pk>/gestione/certificato/",
        views.gestione_certificato,
        name="gestione_certificato",
    ),
    path(
        "dashboard/server/<int:pk>/gestione/backup/", views.gestione_backup, name="gestione_backup"
    ),
    path(
        "dashboard/server/<int:pk>/gestione/collega/",
        views.gestione_collega,
        name="gestione_collega",
    ),
    path("dashboard/server/<int:pk>/<slug:scheda>/", views.server, name="server_scheda"),
]
