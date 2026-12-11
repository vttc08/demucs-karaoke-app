# Provider di testi personalizzati {#custom-lyrics-providers}

L'app può caricare i propri fornitori di testi di fallback in runtime da file o directory Python locali.

![Esempio di provider di testi](../assets/images/custom.webp)

## Configurazione {#configuration}

Impostare `LYRICS_PROVIDER_CUSTOM_PATHS` su un elenco separato da virgole di cartelle o file Python:

```bash
LYRICS_PROVIDER_CUSTOM_PATHS=/app/custom_lyrics,/mnt/shared/lyrics_provider.py
```

### Docker {#docker}

Per Docker, è necessario montare i file del provider personalizzato nel contenitore e impostare `LYRICS_PROVIDER_CUSTOM_PATHS` utilizzando i percorsi del contenitore.

```yaml
      LYRICS_PROVIDER_CUSTOM_PATHS: /app/custom_lyrics
    volumes:
      - ./custom_lyrics:/app/custom_lyrics
```

### Token API

Se il provider richiede un token e vuoi configurarlo, salva il token nel file privato `.env` del progetto, ad esempio `MY_LYRICS_TOKEN=il-tuo-token`. Leggilo nel provider con

```python
import os

token = os.getenv("MY_LYRICS_TOKEN")
```

- **Locale** — Riavvia Karaoke con `uv run --env-file .env python main.py`.
- **Docker** — Il file Compose incluso carica `.env`. Se usi un file Compose personalizzato, aggiungi `env_file: .env` al servizio `karaoke`. Applica le modifiche con `docker compose up -d karaoke`.

## Contratto {#contract}

Usa AI per scrivere un provider di testi personalizzato (copia questo modello)
```
I want you to help me write a custom lyrics provider plugin based on the specifications. Please fetch this URL https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/refs/heads/main/custom_lyrics_providers.md for which explains the requirements and structure of a custom lyrics provider, including the InferredSong input and the LyricsPayload output. I will include information about the lyrics provider I want to create, and you will generate the code for it. Please ensure that the generated code adheres to the requirements and structure outlined in the provided documentation.
```

Ogni modulo provider dovrebbe definire una classe provider, di solito chiamata `LyricsProvider` o `CustomLyricsProvider`.

Forma richiesta:

```python
from services.lyrics_types import InferredSong, LyricsPayload


class LyricsProvider:
    name = "hello-world"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        # Implement your lyrics lookup, proxy rotation, caching, etc. here.
        return LyricsPayload()
```

Requisiti:

- La classe deve essere costruibile senza argomenti.
- `name` deve essere una stringa non vuota.
- `fetch(...)` deve essere `async` (le funzioni sincrone possono essere avvolte con `asyncio.to_thread`).
- `fetch(...)` riceve i metadati delle canzoni normalizzati come `inferred_song`.
- Il loader passa anche suggerimenti per parole chiave come `title` e `artist`, quindi le implementazioni personalizzate dovrebbero accettare `**kwargs` anche se non li usano.
- Se un provider non riesce a trovare una corrispondenza, deve restituire `None`.
- L'attributo di classe facoltativo `timeout_seconds` indica per quanto tempo l'app attende la risposta di `fetch(...)`. Il valore predefinito è di 5 secondi. Se scade il tempo di attesa o il provider genera un'eccezione, l'app lo mette in pausa per 30 secondi e smette di interrogarlo per quel periodo. Dopo ogni ulteriore errore, la pausa raddoppia fino a un massimo di 5 minuti.
- Il metodo facoltativo `is_configured()` può restituire `False` per far sì che l'app salti il provider, ad esempio quando manca una chiave API.

## Ordine, provider predefinito e ricaricamento {#order-primary-provider-and-reloading}

- I provider personalizzati compaiono in **Impostazioni > Download > Provider dei testi** accanto a quelli integrati (`musixmatch`, `netease`, `lrclib`, `betterlyrics`, `binilyrics`, `kugou`, `lyricsplus`). Scegli il **Provider predefinito** dal menu a tendina. Nella sezione **Provider di riserva**, attiva quelli che vuoi usare e impostane l'ordine.
- Better Lyrics e BiniLyrics sono disattivati per impostazione predefinita. Attivali qui per ottenere testi sincronizzati per riga e, quando disponibile, TTML sincronizzato per parola.
- Anche KuGou e LyricsPlus sono disattivati per impostazione predefinita. KuGou copre bene i brani cinesi con sincronizzazione per carattere; LyricsPlus restituisce JSON con sincronizzazione per sillaba. Entrambi aggiungono un'alternativa Lyricsfile sincronizzata per parola.
- L'app interroga per primo il provider predefinito e usa il risultato se ne trova uno. Altrimenti, interroga gli altri provider abilitati dall'alto verso il basso, tre alla volta. Non appena il miglior risultato trovato è sincronizzato e ha un punteggio di almeno 100, l'app salta i provider rimanenti. Metti quindi i tuoi provider preferiti in cima all'elenco.
- Se il `name` di un provider personalizzato coincide con quello di un provider integrato (ad esempio `name = "musixmatch"`), il provider personalizzato **sostituisce** quello integrato. Puoi così correggere un provider che non funziona senza aspettare un aggiornamento dell'app.
- Quando i file dei provider cambiano su disco, l'app li ricarica automaticamente. Le modifiche hanno effetto alla ricerca successiva, senza riavviare l'app.

## Input della funzione (`InferredSong`) {#function-input-inferredsong}

`InferredSong` è la descrizione delle canzoni più ripulita e con i migliori sforzi dell'app. Per le ricerche di testi, i campi importanti sono:

- `title`: il titolo della canzone normalizzata
- `artist`: il nome dell'artista normalizzato, quando l'app potrebbe dedurre uno
- `source`: da dove provengono i metadati, ad esempio YouTube o un altro percorso di input


## Tipo restituito (`LyricsPayload` o `None`) {#return-type-lyricspayload-or-none}


`LyricsPayload` è il tipo di reso strutturato per i provider che vogliono essere più espliciti.

Contiene:

- `lyrics`: il testo stesso (stringa a più righe)
- `is_synced`: se i testi hanno timestamp
- `provider`: un nome di provider breve, come `hello-world`
- `inferred_song`: l'`InferredSong` utilizzato per la ricerca
- `provider_score`: punteggio di confidenza utilizzato internamente quando l'app confronta più partite di fallback
    - gamma compresa tra 0 e 250, dove più alto è meglio
- `provider_details`: metadati aggiuntivi opzionali per il debug o l'uso futuro
- `isrc`: identificativo facoltativo della registrazione (ISRC). Se presente, l'app può offrire una versione TTML con sincronizzazione parola per parola (vedi sotto).
- `alternatives`: tupla opzionale dei valori `LyricsAlternative` quando il provider
  in grado di offrire un'altra rappresentazione dello stesso risultato.
  rimane l'impostazione predefinita per l'elaborazione; UI può scegliere un'alternativa TTML
  e mantenere la base LRC per il downgrade.

Provider di esempio con un aggiornamento TTML opzionale:

```python
from services.lyrics_types import InferredSong, LyricsAlternative, LyricsPayload


class LyricsProvider:
    name = "example"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        lrc = "[00:01.00]Original synced lyrics"
        ttml = "<tt>...valid timed TTML...</tt>"
        return LyricsPayload(
            lyrics=lrc,
            is_synced=True,
            provider=self.name,
            inferred_song=inferred_song,
            alternatives=(
                LyricsAlternative(
                    lyrics=ttml,
                    format="ttml",
                    provider=self.name,
                    is_synced=True,
                ),
            ),
        )
```

Il provider Musixmatch integrato utilizza questo contratto per il suo TTML opzionale
aggiornamento. Gli errori di aggiornamento sono trattati come un'alternativa mancante, quindi la base
Il risultato del testo rimane utilizzabile.

### Formati alternativi supportati {#supported-alternative-formats}

| `format` | Contenuto | Note |
|---|---|---|
| `ttml` | XML TTML originale | Ogni riga del testo deve riportare i tempi di ogni parola tramite `<span begin end>` |
| `lyricsfile` | YAML [Lyricsfile 1.0](https://github.com/tranxuanthang/lyricsfile/blob/main/SPECIFICATION.md) originale, come fornito da LRCLIB | Ogni riga e ogni parola nell'elenco `words` della riga devono avere il proprio `start_ms` |
| `auto` | Uno dei due formati precedenti | L'app riconosce il formato dal contenuto |

Restituisci il testo nel formato originale, senza convertirlo. Durante la ricerca dei testi, l'app controlla ogni alternativa e scarta quelle in un formato sconosciuto o prive di sincronizzazione parola per parola. I testi di base restano disponibili. Quando salvi il brano, l'app converte le alternative con sincronizzazione parola per parola nel proprio formato JSON per i testi.

I file Lyricsfile possono contenere fino a 262.144 caratteri e 32 livelli di annidamento. Ometti gli alias e le chiavi di unione YAML.

Esempio che restituisce un'alternativa Lyricsfile:

```python
from services.lyrics_types import InferredSong, LyricsAlternative, LyricsPayload


class LyricsProvider:
    name = "my-lrclib-mirror"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        row = ...  # your API response
        alternatives = ()
        if row.get("lyricsfile"):
            alternatives = (
                LyricsAlternative(
                    lyrics=row["lyricsfile"],  # raw YAML string
                    format="lyricsfile",
                    provider=self.name,
                    is_synced=True,
                ),
            )
        return LyricsPayload(
            lyrics=row["syncedLyrics"],
            is_synced=True,
            provider=self.name,
            inferred_song=inferred_song,
            provider_score=120,
            alternatives=alternatives,
        )
```

### Aggiornamento gratuito a TTML tramite ISRC {#free-ttml-upgrade-by-isrc}

Se i testi sincronizzati non hanno ancora un'alternativa con sincronizzazione parola per parola e la tua fonte conosce l'ISRC della registrazione, imposta `isrc="USUM72403305"` su `LyricsPayload`. Quando viene selezionato il risultato del tuo provider, l'app prova a recuperare da `LYRICS_TTML_STORAGE_URL` i testi TTML con sincronizzazione parola per parola per quell'ISRC e li propone come aggiornamento. Se li cerchi direttamente dal provider, imposta `isrc_ttml_attempted=True` sul payload anche quando la ricerca restituisce `None`. In questo modo eviti una seconda richiesta per la stessa registrazione.

```python
from services.lyrics_upgrades import fetch_ttml_by_isrc

ttml = await fetch_ttml_by_isrc("USUM72403305")  # None when unavailable
```

## Note di implementazione {#implementation-notes}

- Utilizzare `httpx` per le richieste web quando il provider parla con un HTTP API.
- Utilizzare `subprocess` se il provider si sposta su un altro programma.
- Un provider personalizzato può anche proxy per un server web di testi dedicato.

## Esempio HelloWorld {#helloworld-example}

```python
from services.lyrics_types import InferredSong, LyricsPayload
# import other libraries such as httpx, subprocess, etc. if needed

class LyricsProvider:
    name = "hello-world"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        # support both inferred_song and kwargs for title/artist hints
        title = inferred_song.title or kwargs.get("title")
        artist = inferred_song.artist or kwargs.get("artist")
        
        # Your custom logic goes here
        # lyrics = find_lyrics(title, artist)
        # is_synced = check_if_synced(lyrics)
        # score = calculate_provider_score(lyrics)

        return LyricsPayload(
            lyrics="""[00:00.00]Hello world
[00:02.00]From a custom provider
[00:04.00]This is just an example""",
            is_synced=is_synced,
            provider="hello-world",
            inferred_song=inferred_song,
            provider_score=250
        )
```

- è necessario importare i tipi da `services.lyrics_types` altrimenti il caricatore non riconoscerà il provider
- altre variabili come l'autenticazione, il proxy ecc. possono essere dichiarate nel costruttore della classe o negli attributi
- `lyrics` deve essere una stringa multi-linea, non un riferimento file/path/URL.
- `is_synced` di `False` indica che si tratta di un testo semplice, mentre `True` indica che ha timestamp.
- non restituire un `LyricsPayload` con testi vuoti; restituire invece `None`.
- non restituire un punteggio vuoto o nullo se si desidera che le app considerino il provider come un fallback; utilizzare un punteggio di 1 o superiore.
- Il punteggio massimo per un risultato di riserva è 250. Il provider predefinito ha comunque la precedenza e l'app potrebbe saltare i provider di riserva più in basso nell'elenco.

