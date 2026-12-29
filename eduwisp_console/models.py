# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Server gestiti dalla console e letture del loro stato (ADR-0044, punto 4)."""

from django.core.exceptions import ValidationError
from django.db import models


class Ruolo(models.TextChoices):
    SERVER = "server", "server (scuola o famiglia)"
    BACKUP = "backup", "backup"
    PROXY = "proxy", "proxy"


def _impronta_host(valore):
    parti = valore.split()
    if len(parti) != 2 or parti[0] not in ("ssh-ed25519", "ecdsa-sha2-nistp256"):
        raise ValidationError("Serve «tipo chiave» del server, per esempio «ssh-ed25519 AAAA…».")


class Server(models.Model):
    nome = models.CharField("nome", max_length=100, unique=True)
    indirizzo = models.CharField("indirizzo nella rete di amministrazione", max_length=100)
    porta = models.PositiveIntegerField("porta SSH", default=2400)
    ruolo = models.CharField("ruolo", max_length=10, choices=Ruolo.choices)
    chiave_host = models.CharField(
        "chiave SSH del server",
        max_length=200,
        validators=[_impronta_host],
        help_text="La console si collega solo se il server mostra questa chiave (R4).",
    )
    attivo = models.BooleanField("attivo", default=True)

    class Meta:
        verbose_name = "server"
        verbose_name_plural = "server"
        ordering = ["ruolo", "nome"]

    def __str__(self):
        return self.nome

    @property
    def ultima(self):
        return self.letture.order_by("-letta_il").first()


class Lettura(models.Model):
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="letture")
    letta_il = models.DateTimeField(auto_now_add=True)
    ok = models.BooleanField(default=False)
    errore = models.CharField(max_length=300, blank=True)
    dati = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "lettura dello stato"
        verbose_name_plural = "letture dello stato"
        ordering = ["-letta_il"]

    def __str__(self):
        return f"{self.server} · {self.letta_il:%Y-%m-%d %H:%M}"
