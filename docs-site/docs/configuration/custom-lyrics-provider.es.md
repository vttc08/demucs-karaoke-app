# Proveedores de letras personalizados

La aplicación puede cargar en tiempo de ejecución sus propios proveedores alternativos de letras desde archivos o directorios locales de Python.

![alt text](../assets/images/custom.webp)

## Configuración

Establezca `LYRICS_PROVIDER_CUSTOM_PATHS` en una lista de carpetas o archivos Python separados por comas:

```bash
LYRICS_PROVIDER_CUSTOM_PATHS=/app/custom_lyrics,/mnt/shared/lyrics_provider.py
```

### Docker

En Docker, debe montar los archivos de su proveedor personalizado en el contenedor y configurar `LYRICS_PROVIDER_CUSTOM_PATHS` con rutas del contenedor.

```yaml
      LYRICS_PROVIDER_CUSTOM_PATHS: /app/custom_lyrics
    volumes:
      - ./custom_lyrics:/app/custom_lyrics
```

### Tokens de API

Si tu proveedor requiere un token y quieres configurarlo, guarda el token en el archivo privado `.env` del proyecto, por ejemplo `MY_LYRICS_TOKEN=tu-token`. Léelo en el proveedor con

```python
import os

token = os.getenv("MY_LYRICS_TOKEN")
```

- **Local** — Reinicia Karaoke con `uv run --env-file .env python main.py`.
- **Docker** — El archivo Compose incluido carga `.env`. Si usas uno propio, añade `env_file: .env` al servicio `karaoke`. Aplica los cambios con `docker compose up -d karaoke`.

## Contrato

Use IA para escribir un proveedor de letras personalizado (copie esta plantilla)
```
Quiero que me ayudes a escribir un plugin de proveedor de letras personalizado basado en las especificaciones. Obtén esta URL https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/refs/heads/main/custom_lyrics_providers.md, que explica los requisitos y la estructura de un proveedor de letras personalizado, incluidos la entrada InferredSong y la salida LyricsPayload. Incluiré información sobre el proveedor de letras que quiero crear y generarás el código. Asegúrate de que el código generado cumpla los requisitos y la estructura descritos en la documentación proporcionada.
```

Cada módulo de proveedor debe definir una clase de proveedor, normalmente llamada `LyricsProvider` o `CustomLyricsProvider`.

Forma requerida:

```python
from services.lyrics_types import InferredSong, LyricsPayload


class LyricsProvider:
    name = "hello-world"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        # Implement your lyrics lookup, proxy rotation, caching, etc. here.
        return LyricsPayload()
```

Requisitos:

- La clase debe poder construirse sin argumentos.
- `name` debe ser una cadena no vacía.
- `fetch(...)` debe ser `async` (las funciones síncronas se pueden envolver con `asyncio.to_thread`).
- `fetch(...)` recibe los metadatos normalizados de la canción como `inferred_song`.
- El cargador también pasa sugerencias por palabra clave como `title` y `artist`, por lo que las implementaciones personalizadas deben aceptar `**kwargs` aunque no las usen.
- Si un proveedor no puede encontrar una coincidencia, debe devolver `None`.
- Atributo de clase opcional `timeout_seconds`. Define cuánto tiempo espera la aplicación a que termine `fetch(...)`. El valor predeterminado es de 5 segundos. Si el proveedor supera ese límite o genera una excepción, la aplicación lo pone en pausa durante 30 segundos. La duración se duplica con cada fallo consecutivo hasta un máximo de 5 minutos. Durante la pausa no se consulta al proveedor.
- Método opcional `is_configured()`. Devuelva `False` para que se omita el proveedor, por ejemplo, si falta una clave de API.

## Orden, proveedor principal y recarga { #order-primary-provider-and-reloading }

- Los proveedores personalizados aparecen en **Ajustes > Descargas > Letras Proveedores** junto a los integrados (`musixmatch`, `netease`, `lrclib`, `betterlyrics`, `binilyrics`, `kugou`, `lyricsplus`). Elija el **Proveedor predeterminado** en el menú desplegable. En **Proveedores de respaldo**, active los demás proveedores que quiera usar y defina su orden.
- Better Lyrics y BiniLyrics están desactivados por defecto. Actívelos aquí para obtener letras sincronizadas por línea y, cuando esté disponible, TTML sincronizado por palabra.
- KuGou y LyricsPlus también están desactivados por defecto. KuGou cubre bien las canciones chinas con sincronización por carácter; LyricsPlus devuelve JSON con sincronización por sílaba. Ambos añaden una alternativa Lyricsfile sincronizada por palabra.
- Primero se consulta solo al proveedor principal. Si devuelve un resultado, se usa directamente. Si no encuentra nada, se consulta a los demás proveedores activos de arriba abajo, en grupos de tres. En cuanto el mejor resultado esté sincronizado y tenga una puntuación de 100 o más, se omiten los proveedores restantes. Coloque sus proveedores preferidos al principio de la lista.
- Si el `name` de un proveedor personalizado coincide con el de uno integrado (por ejemplo, `name = "musixmatch"`), lo **reemplaza**. Así puede corregir un proveedor que ha dejado de funcionar sin esperar a una actualización de la aplicación.
- Los archivos de proveedores se recargan automáticamente cuando cambian en disco. Los cambios se aplican en la siguiente búsqueda de letras sin reiniciar la aplicación.

## Entrada de función (`InferredSong`)

`InferredSong` es la descripción depurada, según el mejor criterio de la aplicación, de una canción. Para las búsquedas de letras, los campos importantes son:

- `title`: el título normalizado de la canción
- `artist`: el nombre normalizado del artista, cuando la aplicación ha podido inferirlo
- `source`: de dónde proceden los metadatos, como YouTube u otra ruta de entrada


## Tipo de retorno (`LyricsPayload` o `None`)


`LyricsPayload` es el tipo de retorno estructurado para los proveedores que desean ser más explícitos.

Contiene:

- `lyrics`: el texto de las letras (cadena multilínea)
- `is_synced`: si las letras tienen marcas de tiempo
- `provider`: un nombre corto para el proveedor, como `hello-world`
- `inferred_song`: el `InferredSong` usado para la búsqueda
- `provider_score`: puntuación de confianza usada internamente cuando la aplicación compara varias coincidencias alternativas
    - intervalo entre 0 y 250, donde un valor mayor es mejor
- `provider_details`: metadatos adicionales opcionales para depuración o uso futuro
- `isrc`: identificador opcional de la grabación (ISRC). Si se indica, la aplicación puede añadir una mejora TTML sincronizada palabra por palabra (véase más abajo)
- `alternatives`: tupla opcional de valores `LyricsAlternative` cuando el proveedor
  puede ofrecer otra representación del mismo resultado. Las primeras letras o letras base
  siguen siendo la opción predeterminada segura para el procesamiento; la interfaz puede elegir una alternativa TTML
  y conservar el LRC base para una degradación compatible.

Ejemplo de proveedor con una actualización TTML opcional:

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

El proveedor integrado Musixmatch usa este contrato para su actualización TTML opcional. Los fallos de actualización se tratan como una alternativa ausente, por lo que el resultado base de letras sigue siendo utilizable.

### Formatos de alternativas compatibles { #supported-alternative-formats }

| `format` | Contenido | Notas |
|---|---|---|
| `ttml` | XML TTML sin modificar | Cada línea de la letra necesita marcas `<span begin end>` para sincronizar las palabras |
| `lyricsfile` | YAML [Lyricsfile 1.0](https://github.com/tranxuanthang/lyricsfile/blob/main/SPECIFICATION.md) tal como lo entrega LRCLIB | Cada línea y cada palabra de su lista `words` necesita su propio `start_ms` |
| `auto` | Cualquiera de los dos anteriores | La aplicación detecta el formato a partir del contenido |

Devuelva el texto original. La aplicación comprueba todas las alternativas durante la búsqueda de letras. Si el formato es desconocido o faltan las marcas de tiempo por palabra, descarta la alternativa y conserva la letra base. Al guardar la canción, convierte las alternativas sincronizadas palabra por palabra al formato JSON de letras de la aplicación.

La entrada Lyricsfile admite hasta 262 144 caracteres y 32 niveles de anidamiento. Omita los alias y las claves de fusión de YAML.

Ejemplo que devuelve una alternativa Lyricsfile:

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

### Mejora TTML gratuita mediante ISRC { #free-ttml-upgrade-by-isrc }

Si la letra sincronizada aún no tiene una alternativa con marcas de tiempo por palabra y su fuente conoce el ISRC de la grabación, indique `isrc="USUM72403305"` en `LyricsPayload`. Cuando se selecciona el resultado, la aplicación intenta obtener de `LYRICS_TTML_STORAGE_URL` una letra TTML sincronizada palabra por palabra para ese ISRC y la ofrece como mejora. Si consulta el servicio desde su proveedor, establezca `isrc_ttml_attempted=True` en el resultado aunque la búsqueda devuelva `None`. Así se evita una segunda solicitud para la misma grabación.

```python
from services.lyrics_upgrades import fetch_ttml_by_isrc

ttml = await fetch_ttml_by_isrc("USUM72403305")  # None when unavailable
```

## Notas de implementación

- Use `httpx` para solicitudes web cuando su proveedor se comunique con una API HTTP.
- Use `subprocess` si su proveedor llama a otro programa mediante la shell.
- Un proveedor personalizado también puede actuar como proxy hacia un servidor web dedicado de letras.

## Ejemplo HelloWorld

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

- debe importar los tipos desde `services.lyrics_types`; de otro modo, el cargador no reconocerá su proveedor
- otras variables como autenticación, proxy, etc. pueden declararse en el constructor o los atributos de la clase
- `lyrics` debe ser una cadena multilínea, no una referencia a archivo, ruta o URL.
- `is_synced` en `False` indica que son letras de texto sin formato, mientras que `True` indica que tienen marcas de tiempo.
- no devuelva un `LyricsPayload` con letras vacías; devuelva `None` en su lugar.
- no devuelva una puntuación vacía o cero si quiere que las aplicaciones consideren su proveedor como alternativa; use una puntuación de 1 o superior.
- La puntuación máxima de una coincidencia de respaldo es 250. El proveedor predeterminado tiene prioridad y puede que no se llegue a consultar a los proveedores de respaldo que estén más abajo en la lista.
