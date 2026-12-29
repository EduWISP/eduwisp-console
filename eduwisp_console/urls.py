# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
from django.urls import path

from . import views

app_name = "eduwisp_console"

urlpatterns = [
    path("console/accedi/", views.Accedi.as_view(), name="accedi"),
    path("console/esci/", views.Esci.as_view(), name="esci"),
    path("console/", views.riepilogo, name="riepilogo"),
    path("console/leggi/", views.leggi_ora, name="leggi_ora"),
    path("console/server/<int:pk>/", views.server, name="server"),
    path("console/server/<int:pk>/azione/<slug:tipo>/", views.azione, name="azione"),
    path("console/server/<int:pk>/reinstalla/", views.reinstalla, name="reinstalla"),
    path(
        "console/reinstallazioni/<int:pk>/annulla/",
        views.annulla_reinstallazione,
        name="annulla_reinstallazione",
    ),
    path("console/server/<int:pk>/ripristina/", views.ripristina, name="ripristina"),
    path(
        "console/ripristini/<int:pk>/annulla/",
        views.annulla_ripristino,
        name="annulla_ripristino",
    ),
    path("console/server/<int:pk>/<slug:scheda>/", views.server, name="server_scheda"),
]
