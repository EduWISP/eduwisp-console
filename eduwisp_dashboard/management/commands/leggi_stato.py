# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
from django.core.management.base import BaseCommand

from eduwisp_dashboard import raccolta
from eduwisp_dashboard.models import Server


class Command(BaseCommand):
    help = "Legge lo stato di tutti i server attivi (sola lettura) e cancella le letture vecchie."

    def handle(self, *args, **options):
        for s in Server.objects.filter(attivo=True):
            r = raccolta.leggi(s)
            self.stdout.write(f"{s.nome}: {'ok' if r.ok else 'errore: ' + r.errore}")
        raccolta.pulisci_vecchie()
