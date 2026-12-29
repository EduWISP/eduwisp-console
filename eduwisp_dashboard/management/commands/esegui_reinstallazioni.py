# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Lancia reinstallazioni e ripristini arrivati all'ora di partenza.

Gira ogni minuto con un timer di systemd sulla dashboard."""

from django.core.management.base import BaseCommand

from eduwisp_dashboard import reinstalla, ripristino


class Command(BaseCommand):
    help = "Lancia reinstallazioni e ripristini programmati arrivati all'ora di partenza."

    def handle(self, *args, **opzioni):
        for r in reinstalla.scadute():
            r = reinstalla.esegui(r)
            self.stdout.write(f"{r.server}: {r.get_stato_display()} {r.messaggio}")
        for r in ripristino.scaduti():
            r = ripristino.esegui(r)
            self.stdout.write(f"{r.server}: ripristino {r.get_stato_display()} {r.messaggio}")
