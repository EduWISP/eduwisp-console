# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
from django.apps import AppConfig


class EduwispConsoleConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "eduwisp_console"
    verbose_name = "EduWISP: console dei server"
