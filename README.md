# eduwisp-console

Console dei server EduWISP ([ADR-0044](https://eduwisp.org/docs/decisioni/0044-interfaccia-ad-albero.html),
punto 4): vede lo stato di tutti i server di una rete (scuola, famiglia, backup, proxy) con
l'interfaccia ad albero. **Solo rete di amministrazione, mai pubblica.**

Prima di scriverla è stata fatta un'[analisi dei rischi](https://eduwisp.org/docs/sicurezza-privacy/console-analisi-rischi.html):
questo codice ne segue le regole.

## Stato: passi 1 e 2, stato e azioni con conferma

- `agente/eduwisp-stato`: script per i server, solo libreria standard. Gira come **comando
  forzato** della chiave «stato» (`restrict,command="/usr/local/sbin/eduwisp-stato"` in
  `authorized_keys`), non accetta argomenti e non scrive niente: stampa un JSON con dischi,
  servizi fermi, backup, certificati, aggiornamenti, punteggio Lynis, ultimo aggiornamento.
- `agente/eduwisp-azione`: script per le azioni. **Ogni azione ha la sua chiave**, legata nel
  comando forzato a una sola azione (`command="/usr/local/sbin/eduwisp-azione backup"`): quello
  che chiede il client è ignorato. Azioni previste, nessuna cancella dati:

  | Azione | Cosa fa sul server | Server |
  |---|---|---|
  | `aggiorna` | avvia `eduwisp-console-aggiorna.service` (aggiornamenti dei pacchetti) | tutti |
  | `backup` | avvia `eduwisp-backup.service`, la stessa copia della notte | scuola e famiglia |
  | `certificato` | `nginx -t` e, se va bene, ricarica nginx col certificato depositato | scuola, famiglia, proxy |

  Il server di backup si aggiorna e basta: niente backup o certificati da qui, e i suoi
  archivi non si toccano mai dalla console. Il certificato lo rinnova chi lo emette (per
  esempio acme.sh sul DNS): la console fa solo ricaricare quello appena depositato.
- `eduwisp_console`: app Django. Legge lo stato con la chiave «stato» e la chiave host attesa di
  ogni server (niente «accetta la prima volta»), scarta tutto quello che non è previsto e mostra
  l'albero *Tutti i server → server → Riepilogo, Dischi, Servizi, Backup, Certificati, Azioni*.
  Ogni azione ha una pagina di conferma; esito e autore restano nella scheda Azioni.
- Entra solo l'amministratore di sistema con la verifica in due passaggi; aperture, letture e
  azioni finiscono nel registro a catena.
- Chiavi private sulla console: `/etc/eduwisp-console/chiave-stato`, `chiave-aggiorna`,
  `chiave-backup`, `chiave-certificato` (cartella in `EDUWISP_CONSOLE_CHIAVI`).

La reinstallazione arriva nel passo 3, solo dopo che questi due sono provati.

## English

EduWISP server console (ADR-0044): status of all servers on the administration network via a
forced-command SSH key and a size- and schema-limited JSON agent, plus confirmed actions
(update packages, backup now, reload certificate), each with its own forced-command key. Superuser with
two-factor authentication only; every access is logged.

Licenza / License: AGPL-3.0-or-later.
