# Fournisseurs de lyriques personnalisés { #custom-lyrics-providers }

L'application peut charger vos propres fournisseurs de paroles fallback à l'exécution à partir de fichiers ou répertoires Python locaux.

![alt text](../assets/images/custom.webp)

## Configuration { #configuration }

Définissez `LYRICS_PROVIDER_CUSTOM_PATHS` comme une liste séparée par des virgules de dossiers ou de fichiers Python :

```bash
LYRICS_PROVIDER_CUSTOM_PATHS=/app/custom_lyrics,/mnt/shared/lyrics_provider.py
```

### Coq { #docker }

Avec Docker, montez vos fichiers de fournisseur personnalisé dans le conteneur et définissez `LYRICS_PROVIDER_CUSTOM_PATHS` avec les chemins utilisés dans le conteneur.

```yaml
      LYRICS_PROVIDER_CUSTOM_PATHS: /app/custom_lyrics
    volumes:
      - ./custom_lyrics:/app/custom_lyrics
```

### Jetons d’API

Si votre fournisseur exige un jeton et que vous souhaitez le configurer, enregistrez le jeton dans le fichier privé `.env` du projet, par exemple `MY_LYRICS_TOKEN=votre-jeton`. Lisez sa valeur dans le fournisseur avec

```python
import os

token = os.getenv("MY_LYRICS_TOKEN")
```

- **Local** — Relancez Karaoke avec `uv run --env-file .env python main.py`.
- **Docker** — Le fichier Compose fourni charge `.env`. Avec votre propre fichier Compose, ajoutez `env_file: .env` au service `karaoke`. Appliquez les changements avec `docker compose up -d karaoke`.

## Contrat { #contract }

Utilisez l'IA pour écrire un fournisseur de paroles personnalisé (copiez ce modèle)
```
I want you to help me write a custom lyrics provider plugin based on the specifications. Please fetch this URL https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/refs/heads/main/custom_lyrics_providers.md for which explains the requirements and structure of a custom lyrics provider, including the InferredSong input and the LyricsPayload output. I will include information about the lyrics provider I want to create, and you will generate the code for it. Please ensure that the generated code adheres to the requirements and structure outlined in the provided documentation.
```

Chaque module de fournisseur doit définir une seule classe de fournisseur, généralement nommée `LyricsProvider` ou `CustomLyricsProvider`.

Forme requise:

```python
from services.lyrics_types import InferredSong, LyricsPayload


class LyricsProvider:
    name = "hello-world"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        # Implement your lyrics lookup, proxy rotation, caching, etc. here. { #implement-your-lyrics-lookup-proxy-rotation-caching-etc-here }
        return LyricsPayload()
```

Exigences:

- La classe doit être constructible sans arguments.
- `name` must be a non-empty string.
- `fetch(...)` must be `async` (synchronous functions can be wrapped with `asyncio.to_thread`).
- `fetch(...)` receives the normalized song metadata as `inferred_song`.
- The loader also passes keyword hints such as `title` and `artist`, so custom implementations should accept `**kwargs` even if they do not use them.
- Si un fournisseur ne trouve aucune correspondance, il doit renvoyer `None`.
- Attribut de classe facultatif `timeout_seconds` : durée maximale d’attente de `fetch(...)`. La valeur par défaut est de 5 secondes. Si l’appel dépasse ce délai ou lève une exception, le fournisseur est mis en pause pendant 30 secondes. Cette durée double en cas d’échecs répétés, jusqu’à 5 minutes. Le fournisseur est ignoré pendant la pause.
- Méthode facultative `is_configured()` : renvoyez `False` si le fournisseur doit être ignoré, par exemple lorsqu’une clé API manque.

## Ordre, fournisseur par défaut et rechargement { #order-primary-provider-and-reloading }

- Les fournisseurs personnalisés apparaissent dans **Paramètres > Téléchargements > Fournisseurs de paroles**, à côté des fournisseurs intégrés (`musixmatch`, `netease`, `lrclib`, `betterlyrics`, `binilyrics`, `kugou`, `lyricsplus`). Choisissez le **Fournisseur par défaut** dans la liste déroulante. Sous **Fournisseurs de secours**, activez les autres fournisseurs à utiliser et définissez leur ordre.
- Better Lyrics et BiniLyrics sont désactivés par défaut. Activez-les ici pour obtenir des paroles synchronisées par ligne et, si disponible, du TTML synchronisé par mot.
- KuGou et LyricsPlus sont aussi désactivés par défaut. KuGou couvre bien les chansons chinoises avec une synchronisation par caractère ; LyricsPlus renvoie du JSON synchronisé par syllabe. Les deux ajoutent une alternative Lyricsfile synchronisée par mot.
- L’application interroge d’abord le fournisseur par défaut seul et utilise le résultat qu’il renvoie. S’il ne trouve rien, elle interroge les autres fournisseurs activés de haut en bas, par groupes de trois. Dès que le meilleur résultat obtenu contient des paroles synchronisées et atteint un score d’au moins 100, l’application ignore les fournisseurs restants. Placez vos fournisseurs préférés en haut de la liste.
- Si le `name` d’un fournisseur personnalisé correspond à celui d’un fournisseur intégré (par exemple `name = "musixmatch"`), il **remplace** ce dernier. Vous pouvez ainsi corriger un fournisseur défaillant sans attendre une mise à jour de l’application.
- L’application recharge automatiquement les fichiers des fournisseurs lorsqu’ils changent sur le disque. Les modifications prennent effet à la prochaine recherche de paroles, sans redémarrage.

## Function Input (`InferredSong`) { #function-input-inferredsong }

`InferredSong` is the app's best-effort, cleaned-up song description. For lyrics lookups, the important fields are:

- `title`: the normalized song title
- `artist`: the normalized artist name, when the app could infer one
- `source`: where the metadata came from, such as YouTube or another input path


## Return Type (`LyricsPayload` or `None`) { #return-type-lyricspayload-or-none }


`LyricsPayload` is the structured return type for providers that want to be more explicit.

Il contient:

- `lyrics`: the lyrics text itself (multi-line string)
- `is_synced`: whether the lyrics have timestamps
- `provider`: a short provider name, like `hello-world`
- `inferred_song`: the `InferredSong` that was used for the lookup
- `provider_score`: confidence score used internally when the app compares multiple fallback matches
    - entre 0 et 250, où plus est mieux
- `provider_details`: optional extra metadata for debugging or future use
- `isrc` : identifiant facultatif de l’enregistrement (ISRC). S’il est renseigné, l’application peut proposer une version TTML synchronisée mot à mot (voir ci-dessous).
- `alternatives`: optional tuple of `LyricsAlternative` values when the provider
peut offrir une autre représentation du même résultat.
conserver la sécurité par défaut pour le traitement; l'interface utilisateur peut choisir une alternative TTML
et conserver le LRC de base pour la dégradation.

Exemple de fournisseur avec une mise à niveau TTML optionnelle:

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

Le fournisseur intégré Musixmatch utilise ce contrat pour son TTML optionnel
mise à niveau. Les défaillances de mise à niveau sont traitées comme une alternative manquante, donc la base
Le résultat des paroles reste utilisable.

### Formats pris en charge pour les variantes { #supported-alternative-formats }

| `format` | Contenu | Exigences |
|---|---|---|
| `ttml` | XML TTML brut | Chaque ligne doit comporter des balises `<span begin end>` pour indiquer quand chaque mot commence et se termine |
| `lyricsfile` | YAML brut au format [Lyricsfile 1.0](https://github.com/tranxuanthang/lyricsfile/blob/main/SPECIFICATION.md), tel que fourni par LRCLIB | Chaque ligne et chaque mot de sa liste `words` doivent avoir leur propre champ `start_ms` |
| `auto` | L’un des deux formats ci-dessus | L’application détecte le format à partir du contenu |

Renvoyez le texte brut sans le convertir. L’application vérifie chaque variante lors de la recherche de paroles. Elle ignore les variantes dont le format est inconnu ou qui ne sont pas synchronisées mot à mot, et conserve les paroles d’origine. À l’enregistrement de la chanson, elle convertit les variantes synchronisées mot à mot dans son format JSON de paroles.

Le contenu Lyricsfile est limité à 262 144 caractères et à 32 niveaux d’imbrication. N’utilisez ni alias ni clés de fusion YAML.

Exemple de fournisseur qui renvoie une variante Lyricsfile :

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

### Mise à niveau TTML gratuite par ISRC { #free-ttml-upgrade-by-isrc }

Si vos paroles synchronisées n’ont pas encore de variante synchronisée mot à mot et que votre source connaît l’ISRC de l’enregistrement, renseignez `isrc="USUM72403305"` dans le `LyricsPayload`. Si votre résultat est retenu, l’application utilise cet ISRC pour rechercher une version TTML synchronisée mot à mot auprès de `LYRICS_TTML_STORAGE_URL` et la propose comme mise à niveau. Si vous effectuez vous-même cette recherche, définissez `isrc_ttml_attempted=True` dans le résultat, même si la recherche renvoie `None`. Cela évite une deuxième requête pour le même enregistrement.

```python
from services.lyrics_upgrades import fetch_ttml_by_isrc

ttml = await fetch_ttml_by_isrc("USUM72403305")  # None when unavailable
```

## Notes de mise en œuvre { #implementation-notes }

- Use `httpx` for web requests when your provider talks to an HTTP API.
- Use `subprocess` if your provider shells out to another program.
- Un fournisseur personnalisé peut également proxy vers un serveur web dédié aux paroles.

## Exemple HelloWorld { #helloworld-example }

```python
from services.lyrics_types import InferredSong, LyricsPayload
# import other libraries such as httpx, subprocess, etc. if needed { #import-other-libraries-such-as-httpx-subprocess-etc-if-needed }

class LyricsProvider:
    name = "hello-world"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        # support both inferred_song and kwargs for title/artist hints { #support-both-inferred_song-and-kwargs-for-titleartist-hints }
        title = inferred_song.title or kwargs.get("title")
        artist = inferred_song.artist or kwargs.get("artist")
        
        # Your custom logic goes here { #your-custom-logic-goes-here }
        # lyrics = find_lyrics(title, artist) { #lyrics-find_lyricstitle-artist }
        # is_synced = check_if_synced(lyrics) { #is_synced-check_if_syncedlyrics }
        # score = calculate_provider_score(lyrics) { #score-calculate_provider_scorelyrics }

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

- you must import the types from `services.lyrics_types` otherwise the loader will not recognize your provider
- d'autres variables comme l'authentification, le proxy, etc. peuvent être déclarées dans le constructeur de classe ou les attributs
- `lyrics` must be a multi-line string, not a file/path/URL reference.
- `is_synced` of `False` indicate it's a plain text lyrics, while `True` indicates it has timestamps.
- do not return a `LyricsPayload` with empty lyrics; return `None` instead.
- ne retournez pas un score vide ou zéro si vous voulez que les applications considèrent votre fournisseur comme un retour; utilisez un score de 1 ou plus.
- Le score maximal pour un résultat de secours est de 250. Le fournisseur par défaut reste prioritaire, et les derniers fournisseurs de secours de la liste peuvent ne jamais être interrogés.
