# eduwisp-console

Console dei server EduWISP ([ADR-0044](https://eduwisp.org/docs/decisioni/0044-interfaccia-ad-albero.html),
punto 4): vede lo stato di tutti i server di una rete (scuola, famiglia, backup, proxy) con
l'interfaccia ad albero. **Solo rete di amministrazione, mai pubblica.**

Prima di scriverla è stata fatta un'[analisi dei rischi](https://eduwisp.org/docs/sicurezza-privacy/console-analisi-rischi.html):
questo codice ne segue le regole.

## Stato: passo 1, sola lettura

- `agente/eduwisp-stato`: script per i server, solo libreria standard. Gira come **comando
  forzato** della chiave della console (`restrict,command="/usr/local/sbin/eduwisp-stato"` in
  `authorized_keys`), non accetta argomenti e non scrive niente: stampa un JSON con dischi,
  servizi fermi, backup, certificati, aggiornamenti, punteggio Lynis.
- `eduwisp_console`: app Django. Legge lo stato via SSH con la chiave «stato» e la chiave host
  attesa di ogni server (niente «accetta la prima volta»), scarta tutto quello che non è previsto
  e mostra l'albero *Tutti i server → server → Riepilogo, Dischi, Servizi, Backup, Certificati*.
- Entra solo l'amministratore di sistema con la verifica in due passaggi; aperture e letture
  finiscono nel registro a catena.

Le azioni (aggiorna, backup ora, rinnova certificato) e la reinstallazione arrivano nei passi 2
e 3, solo dopo che questo è provato.

## English

EduWISP server console (ADR-0044): read-only status of all servers on the administration
network, via a forced-command SSH key and a size- and schema-limited JSON agent. Superuser with
two-factor authentication only; every access is logged.

Licenza / License: AGPL-3.0-or-later.
