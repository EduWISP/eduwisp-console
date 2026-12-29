# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Lancia le reinstallazioni arrivate all'ora di partenza.

Gira ogni minuto con un timer di systemd sulla console."""

from django.core.management.base import BaseCommand

from eduwisp_console import reinstalla


class Command(BaseCommand):
    help = "Lancia le reinstallazioni programmate arrivate all'ora di partenza."

    def handle(self, *args, **opzioni):
        for r in reinstalla.scadute():
            r = reinstalla.esegui(r)
            self.stdout.write(f"{r.server}: {r.get_stato_display()} {r.messaggio}")
