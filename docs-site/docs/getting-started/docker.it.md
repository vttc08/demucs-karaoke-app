# Docker {#docker}

### 1. Scaricare il file Compose e `.env.example` {#1-download-the-compose-file-and-envexample}

```bash
wget https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/refs/heads/main/compose.yml
wget https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/refs/heads/main/.env.example
```

### 2. Preparare l'ambiente e le cartelle {#2-prepare-the-environment-and-folders}

```bash
mkdir -p data
mv .env.example .env
```

- L'applicazione viene eseguita come utente non root per impostazione predefinita, quindi la cartella `data` deve essere creata in anticipo.
- È possibile modificare `user: uid:gid` in base alle autorizzazioni dell'host.

### 3. Configurare l'ambiente {#3-configure-the-environment}

- Utilizzare un editor di testo come `vim` o `nano` per esaminare sia la sezione `environment` in `compose.yml` che `.env`. La configurazione predefinita dovrebbe essere sufficiente per la maggior parte dei casi d'uso.

Immagini dell’applicazione principale:

- `vttc08/demucs-karaoke-app` è l'immagine predefinita utilizzata da `compose.yml`.
- `vttc08/demucs-karaoke-app:vocal-sync` è un'immagine più grande che include `numpy` e `scipy`, necessari per il flusso di lavoro di sincronizzazione vocale.

Per separare la voce con la sola CPU, avvia [Spleeter](demucs-service.md#spleeter-docker) come servizio separato.

!!! note "Nota"

    Per ottenere i migliori risultati nella ricerca dei testi è consigliabile configurare un token Musixmatch. Senza, i risultati potrebbero essere limitati.

- token Musixmatch (è richiesta l'app desktop): [segui questa guida](https://spicetify.app/docs/faq#sometimes-popup-lyrics-andor-lyrics-plus-seem-to-not-work)
- ~~[Token Last.fm](https://www.last.fm/api/authentication)~~ Dal 1 dicembre 2026, le chiavi API Last.fm funzionano solo con un abbonamento Last.fm Pro. L'app non ne ha più bisogno per trovare titoli e artisti.
- Chiave API [LRCLIB](https://lrclib.net) (facoltativa): aumenta notevolmente il limite di richieste a LRCLIB.
    - [Registra un'applicazione](https://lrclib.net/developers)
    - Seleziona "Server-side"
    - Inserisci l'ID app e la chiave API in `.env` come `LRCLIB_APP_ID` e `LRCLIB_API_KEY`

### 4. Avviare l'applicazione {#4-start-the-application}

```bash
docker compose up -d
docker compose logs -f
```

### 5. Configurare l'amministratore e i preset predefiniti {#5-configure-the-admin-user-and-default-presets}

```bash
docker compose exec -it karaoke python scripts/admin_user.py create --username admin
docker compose exec -it karaoke python scripts/default_presets.py
```

Una volta che l'applicazione è in esecuzione, apri `http://<your-server-ip>:8000/login` e accedi con l'utente amministratore appena creato.

## Passaggi successivi {#next-steps}

- [Backup, ripristino e aggiornamento](backup-and-restore.md)
- [Distribuire il servizio Demucs (opzionale)](demucs-service.md)
- [Connetti i clienti](clients.md)
- [Pagina in coda](../features/queue-page.md)
- [Creare karaoke con l'IA](../tasks/create-ai-karaoke.md)
