# Modifiche / Changes

## Non rilasciato / Unreleased

- Ripristino da un backup scelto dall'elenco dell'archivio del server (agente `eduwisp-ripristina`, stato v3). / *Restore from a chosen backup.*

- Passo 3 della console (ADR-0044): reinstallazione di server e proxy (mai il backup) con nome scritto a mano, nuovo codice di verifica, password della chiave cifrata; partenza dopo 10 minuti annullabile, email obbligatoria, voci nei log di sicurezza; agente `eduwisp-reinstalla` che verifica la firma della ISO e imposta un solo avvio nell'installatore. / *Step 3: guarded reinstall.*
- Passo 2 della console (ADR-0044): azioni con conferma (aggiorna i pacchetti, backup adesso, ricarica il certificato), una chiave per ogni azione con comando forzato, scheda Azioni con storia ed esiti, registro. / *Step 2: confirmed actions, one forced-command key per action.*
- Passo 1 della console (ADR-0044): agente di stato in sola lettura e interfaccia ad albero dei server, solo amministratore con verifica in due passaggi, registro delle aperture. / *Step 1: read-only status agent and tree interface.*
