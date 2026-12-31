# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Michele Salerno e i contributori di EduWISP
"""Server gestiti dalla dashboard e letture del loro stato (ADR-0044, punto 4)."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _


class Ruolo(models.TextChoices):
    SERVER = "server", _("server (scuola o famiglia)")
    BACKUP = "backup", _("backup")
    PROXY = "proxy", _("proxy")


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
        help_text="La dashboard si collega solo se il server mostra questa chiave (R4).",
    )
    attivo = models.BooleanField("attivo", default=True)

    class Meta:
        verbose_name = _("server")
        verbose_name_plural = _("server")
        ordering = ["ruolo", "nome"]

    def __str__(self):
        return self.nome

    @property
    def ultima(self):
        return self.letture.order_by("-letta_il").first()


class TipoAzione(models.TextChoices):
    AGGIORNA = "aggiorna", _("Aggiorna i pacchetti")
    BACKUP = "backup", _("Backup adesso")
    CERTIFICATO = "certificato", _("Ricarica il certificato")
    RIAVVIA = "riavvia", _("Riavvia il server")


# Quali azioni hanno senso per ogni ruolo. Il server di backup non fa backup di sé dalla
# dashboard e il suo archivio non si tocca mai da qui (R7).
AZIONI_PER_RUOLO = {
    Ruolo.SERVER: [
        TipoAzione.AGGIORNA,
        TipoAzione.BACKUP,
        TipoAzione.CERTIFICATO,
        TipoAzione.RIAVVIA,
    ],
    Ruolo.BACKUP: [TipoAzione.AGGIORNA, TipoAzione.RIAVVIA],
    Ruolo.PROXY: [TipoAzione.AGGIORNA, TipoAzione.CERTIFICATO, TipoAzione.RIAVVIA],
}

SPIEGAZIONE = {
    TipoAzione.AGGIORNA: _(
        "Scarica e installa gli aggiornamenti dei pacchetti, come fanno ogni notte gli "
        "aggiornamenti automatici. Il server resta acceso; se serve un riavvio, lo vedrai nel "
        "riepilogo e potrai riavviarlo da qui quando la scuola è chiusa."
    ),
    TipoAzione.BACKUP: _(
        "Fa subito una copia dei dati sul server di backup, oltre a quella notturna. "
        "Nessun archivio viene cancellato."
    ),
    TipoAzione.CERTIFICATO: _(
        "Ricarica il server web per usare il certificato appena depositato. Se la "
        "configurazione ha un errore, non ricarica niente e lo dice."
    ),
    TipoAzione.RIAVVIA: _(
        "Riavvia il server tra un minuto, per esempio dopo aggiornamenti che lo chiedono. Per "
        "qualche minuto i suoi siti non rispondono: fallo quando la scuola è chiusa. Scrivi il "
        "nome del server e il codice di verifica."
    ),
}


class Azione(models.Model):
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="azioni")
    tipo = models.CharField(max_length=20, choices=TipoAzione.choices)
    chiesta_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    chiesta_il = models.DateTimeField(auto_now_add=True)
    esito = models.CharField(max_length=30, blank=True)
    messaggio = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = _("azione")
        verbose_name_plural = _("azioni")
        ordering = ["-chiesta_il"]

    def __str__(self):
        return f"{self.server} · {self.get_tipo_display()} · {self.chiesta_il:%Y-%m-%d %H:%M}"

    @property
    def riuscita(self):
        return self.esito in ("avviata", "fatta")


class Lettura(models.Model):
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="letture")
    letta_il = models.DateTimeField(auto_now_add=True)
    ok = models.BooleanField(default=False)
    errore = models.CharField(max_length=300, blank=True)
    dati = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = _("lettura dello stato")
        verbose_name_plural = _("letture dello stato")
        ordering = ["-letta_il"]

    def __str__(self):
        return f"{self.server} · {self.letta_il:%Y-%m-%d %H:%M}"


class StatoReinstallazione(models.TextChoices):
    IN_ATTESA = "in_attesa", _("in attesa")
    ANNULLATA = "annullata", _("annullata")
    IN_CORSO = "in_corso", _("in corso")
    AVVIATA = "avviata", _("avviata")
    ERRORE = "errore", _("errore")


class Reinstallazione(models.Model):
    """Reinstallazione chiesta dalla dashboard: parte dopo ATTESA, annullabile fino ad allora."""

    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="reinstallazioni")
    iso = models.CharField("ISO", max_length=200)
    chiesta_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    chiesta_il = models.DateTimeField(auto_now_add=True)
    parte_il = models.DateTimeField()
    stato = models.CharField(
        max_length=20, choices=StatoReinstallazione.choices, default=StatoReinstallazione.IN_ATTESA
    )
    chiusa_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    messaggio = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = _("reinstallazione")
        verbose_name_plural = _("reinstallazioni")
        ordering = ["-chiesta_il"]

    def __str__(self):
        return f"{self.server} · {self.chiesta_il:%Y-%m-%d %H:%M} · {self.get_stato_display()}"


class Ripristino(models.Model):
    """Ripristino da un backup chiesto dalla dashboard: parte dopo ATTESA, annullabile (R6)."""

    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="ripristini")
    backup = models.CharField(max_length=100)
    chiesto_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    chiesto_il = models.DateTimeField(auto_now_add=True)
    parte_il = models.DateTimeField()
    stato = models.CharField(
        max_length=20, choices=StatoReinstallazione.choices, default=StatoReinstallazione.IN_ATTESA
    )
    chiuso_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    messaggio = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = _("ripristino")
        verbose_name_plural = _("ripristini")
        ordering = ["-chiesto_il"]

    def __str__(self):
        return f"{self.server} · {self.backup} · {self.get_stato_display()}"
