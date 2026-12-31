# Modifiche / Changes

## Non rilasciato / Unreleased

- Azione «Riavvia il server» (riavvio tra un minuto, con nome scritto a mano e codice di verifica) e scheda «Registri»: avvisi ed errori delle ultime 24 ore, letti al momento e non salvati (ADR-0044, passo 3). Chiavi nuove `chiave-riavvia` e `chiave-registri`; agente versione 2. / *Reboot action and Logs tab.*
- Pagine e messaggi traducibili e menu della lingua nella testata (ADR-0049). *Translatable pages and language menu.*
- **Collegare un server al backup dalla dashboard** (ADR-0044, passo 2): nella scheda Gestione del server «Collega al backup» crea chiave e certificato dei log sul server, lo autorizza sul backup (archivio in sola aggiunta, quota, impronta dei log, firewall) e punta lì archivio e log, verificando la chiave del backup che la dashboard conosce. Se l'ultimo passo non riesce, l'accesso viene tolto di nuovo. Sul backup la scheda Gestione elenca i server autorizzati e toglie l'accesso a quelli aggiunti dalla dashboard (l'archivio resta). Funzioni nuove dell'agente: `backup` e `collega`, con le loro chiavi. / *Link a new server to the backup from the dashboard.*

- **Scheda «Gestione»** (ADR-0044, «tutto dalla dashboard», primo passo): le funzioni del pannello di gestione dalla dashboard. Sul proxy elenco, aggiunta e rimozione dei siti pubblicati; sui server di scuola e famiglia rinnovo e richiesta del certificato a Let's Encrypt. Nuovo agente `eduwisp-gestione`, una chiave per funzione (`chiave-gestione-proxy`, `chiave-gestione-certificato`), che passa la richiesta agli stessi servizi del pannello. Ogni modifica chiede il codice di verifica e resta nel registro e nei log di sicurezza. / *“Management” tab: panel functions from the dashboard.*

- **La console diventa «Dashboard dei server»**, anche nei nomi tecnici: modulo `eduwisp_dashboard`, pacchetto e repository `eduwisp-dashboard`, impostazioni `EDUWISP_DASHBOARD_*`, indirizzi `/dashboard/`, cartella degli agenti `/var/lib/eduwisp-dashboard`. Voci del registro `dashboard_view` e `dashboard_action`. / *The console becomes the “Server dashboard”, technical names included.*

## Non rilasciato / Unreleased

- Ripristino da un backup scelto dall'elenco dell'archivio del server (agente `eduwisp-ripristina`, stato v3). / *Restore from a chosen backup.*

- Passo 3 della console (ADR-0044): reinstallazione di server e proxy (mai il backup) con nome scritto a mano, nuovo codice di verifica, password della chiave cifrata; partenza dopo 10 minuti annullabile, email obbligatoria, voci nei log di sicurezza; agente `eduwisp-reinstalla` che verifica la firma della ISO e imposta un solo avvio nell'installatore. / *Step 3: guarded reinstall.*
- Passo 2 della console (ADR-0044): azioni con conferma (aggiorna i pacchetti, backup adesso, ricarica il certificato), una chiave per ogni azione con comando forzato, scheda Azioni con storia ed esiti, registro. / *Step 2: confirmed actions, one forced-command key per action.*
- Passo 1 della console (ADR-0044): agente di stato in sola lettura e interfaccia ad albero dei server, solo amministratore con verifica in due passaggi, registro delle aperture. / *Step 1: read-only status agent and tree interface.*
