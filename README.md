# eduwisp-dashboard

Dashboard dei server EduWISP ([ADR-0044](https://eduwisp.org/docs/decisioni/0044-interfaccia-ad-albero.html),
punto 4): vede lo stato di tutti i server di una rete (scuola, famiglia, backup, proxy) con
l'interfaccia ad albero. **Solo rete di amministrazione, mai pubblica.**

Prima di scriverla è stata fatta un'[analisi dei rischi](https://eduwisp.org/docs/sicurezza-privacy/dashboard-analisi-rischi.html):
questo codice ne segue le regole.

## Stato: passi 1, 2 e 3

- `agente/eduwisp-stato`: script per i server, solo libreria standard. Gira come **comando
  forzato** della chiave «stato» (`restrict,command="/usr/local/sbin/eduwisp-stato"` in
  `authorized_keys`), non accetta argomenti e non scrive niente: stampa un JSON con dischi,
  servizi fermi, backup, certificati, aggiornamenti, punteggio Lynis, ultimo aggiornamento.
- `agente/eduwisp-azione`: script per le azioni. **Ogni azione ha la sua chiave**, legata nel
  comando forzato a una sola azione (`command="/usr/local/sbin/eduwisp-azione backup"`): quello
  che chiede il client è ignorato. Azioni previste, nessuna cancella dati:

  | Azione | Cosa fa sul server | Server |
  |---|---|---|
  | `aggiorna` | avvia `eduwisp-dashboard-aggiorna.service` (aggiornamenti dei pacchetti) | tutti |
  | `backup` | avvia `eduwisp-backup.service`, la stessa copia della notte | scuola e famiglia |
  | `certificato` | `nginx -t` e, se va bene, ricarica nginx col certificato depositato | scuola, famiglia, proxy |

  Il server di backup si aggiorna e basta: niente backup o certificati da qui, e i suoi
  archivi non si toccano mai dalla dashboard. Il certificato lo rinnova chi lo emette (per
  esempio acme.sh sul DNS): la dashboard fa solo ricaricare quello appena depositato.
- `eduwisp_dashboard`: app Django. Legge lo stato con la chiave «stato» e la chiave host attesa di
  ogni server (niente «accetta la prima volta»), scarta tutto quello che non è previsto e mostra
  l'albero *Tutti i server → server → Riepilogo, Dischi, Servizi, Backup, Certificati, Azioni*.
  Ogni azione ha una pagina di conferma; esito e autore restano nella scheda Azioni.
- Entra solo l'amministratore di sistema con la verifica in due passaggi; aperture, letture e
  azioni finiscono nel registro a catena.
- Chiavi private sulla dashboard: `/etc/eduwisp-dashboard/chiave-stato`, `chiave-aggiorna`,
  `chiave-backup`, `chiave-certificato` (cartella in `EDUWISP_DASHBOARD_CHIAVI`).

## Ripristino da un backup

Solo server di scuola o famiglia. Dalla scheda Azioni → *Ripristina da un backup…*: si sceglie il
backup dall'elenco che il server legge dal suo archivio, si scrive a mano il nome del server e si
dà un **nuovo codice** di verifica. Parte dopo 10 minuti, annullabile, con email obbligatoria e
voce nei log di sicurezza. Sul server la chiave «ripristina» lancia solo `eduwisp-ripristina`,
che accetta un nome solo se è nell'archivio e passa il lavoro a `eduwisp-backup ripristina`:
copia dello stato attuale, manutenzione, ripristino di database, chiavi dell'istanza, `media` e
`privato`, migrazioni, verifica, e ritorno allo stato di prima se qualcosa va storto.

## Passo 3: reinstallazione

Solo server di scuola o famiglia e proxy; **mai il server di backup** (R7). Dalla scheda Azioni:

1. si sceglie una ISO firmata dalla cartella `EDUWISP_DASHBOARD_ISO` (`*.iso` con il suo `.asc`);
2. si carica `eduwisp.json` della chiavetta delle risposte, si scrive a mano il nome del server, si
   dà un **nuovo codice** di verifica in due passaggi e la **password della chiave «reinstalla»**,
   che è cifrata: la copia in chiaro vive solo in `/run/eduwisp-dashboard` (memoria);
3. la dashboard verifica la firma e programma la partenza **fra 10 minuti**, annullabile; manda
   un'email all'amministratore (senza email non parte) e scrive nei log di sicurezza
   (`authpriv`, inoltrati subito al backup);
4. all'ora giusta `manage.py esegui_reinstallazioni` (timer ogni minuto) manda ISO, firma e
   risposte con la chiave «reinstalla», legata sul server al solo `eduwisp-reinstalla`;
5. il server rifiuta se è il backup, se le risposte non contengono un suo MAC o se la firma non è
   quella dei rilasci; altrimenti mette tutto in `/eduwisp-reinstalla`, aggiunge una voce di GRUB
   e imposta **un solo avvio** (`grub-reboot`) dalla ISO sul disco, caricata in memoria (`toram`);
6. l'installatore, avviato con `eduwisp.reinstalla`, legge le risposte da lì e reinstalla da solo.

Se il server è spento o non si avvia, la dashboard non può fare niente: serve la chiavetta sul posto
(o la «virtual media» della scheda di gestione remota). Sulla dashboard servono `gpgv` e la chiave
dei rilasci (`EDUWISP_DASHBOARD_PORTACHIAVI`).

## English

EduWISP server dashboard (ADR-0044): status of all servers on the administration network via a
forced-command SSH key and a size- and schema-limited JSON agent, plus confirmed actions
(update packages, backup now, reload certificate), each with its own forced-command key, and a
guarded reinstall (fresh 2FA code, typed server name, encrypted key, 10-minute cancellable delay,
email, signed ISO checked twice, one-shot GRUB boot; never the backup server). Superuser with
two-factor authentication only; every access is logged.

Licenza / License: AGPL-3.0-or-later.
