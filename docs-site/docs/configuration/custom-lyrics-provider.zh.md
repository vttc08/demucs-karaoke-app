# 自定义歌词提供商 { #custom-lyrics-providers }

应用可以在运行时从本地 Python 文件或目录加载你自己的备用歌词提供商。

![自定义歌词提供商](../assets/images/custom.webp)

## 配置 { #configuration }

将 `LYRICS_PROVIDER_CUSTOM_PATHS` 设置为以逗号分隔的目录或 Python 文件列表：

```bash
LYRICS_PROVIDER_CUSTOM_PATHS=/app/custom_lyrics,/mnt/shared/lyrics_provider.py
```

### Docker { #docker }

使用 Docker 时，必须将自定义提供商文件挂载到容器中，并使用容器内的路径设置 `LYRICS_PROVIDER_CUSTOM_PATHS`。

```yaml
      LYRICS_PROVIDER_CUSTOM_PATHS: /app/custom_lyrics
    volumes:
      - ./custom_lyrics:/app/custom_lyrics
```

### API 令牌

如果歌词来源需要令牌，而且你想配置它，可以在项目的私有 `.env` 文件中设置令牌，例如 `MY_LYRICS_TOKEN=你的令牌`。在歌词来源中读取令牌

```python
import os

token = os.getenv("MY_LYRICS_TOKEN")
```

- **本地** — 使用以下命令重启 Karaoke `uv run --env-file .env python main.py`。
- **Docker** — 自带的 Compose 文件会加载 `.env`。如使用自定义 Compose 文件，请在 `karaoke` 服务中添加 `env_file: .env`。使用以下命令应用更改 `docker compose up -d karaoke`。

## 接口约定 { #contract }

使用 AI 编写自定义歌词提供商时，可以复制下面的提示词模板：
```
I want you to help me write a custom lyrics provider plugin based on the specifications. Please fetch this URL https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/refs/heads/main/custom_lyrics_providers.md for which explains the requirements and structure of a custom lyrics provider, including the InferredSong input and the LyricsPayload output. I will include information about the lyrics provider I want to create, and you will generate the code for it. Please ensure that the generated code adheres to the requirements and structure outlined in the provided documentation.
```

每个提供商模块应定义一个提供商类，通常命名为 `LyricsProvider` 或 `CustomLyricsProvider`。

基本结构如下：

```python
from services.lyrics_types import InferredSong, LyricsPayload


class LyricsProvider:
    name = "hello-world"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        # Implement your lyrics lookup, proxy rotation, caching, etc. here.
        return LyricsPayload()
```

必须满足以下要求：

- 类必须可以无参数实例化。
- `name` 必须是非空字符串。
- `fetch(...)` 必须是 `async` 函数（同步函数可以通过 `asyncio.to_thread` 包装）。
- `fetch(...)` 会接收规范化的歌曲元数据 `inferred_song`。
- 加载器还会传入 `title`、`artist` 等关键字提示，因此自定义实现应接受 `**kwargs`，即使不使用这些参数。
- 如果提供商找不到匹配结果，必须返回 `None`。
- 可选类属性 `timeout_seconds` 指定应用等待 `fetch(...)` 返回的最长时间，默认是 5 秒。如果超时或抛出异常，该提供商会暂停 30 秒。连续失败时暂停时间逐次翻倍，最长为 5 分钟。暂停期间不会调用该提供商。
- 可选方法 `is_configured()` 可以在缺少 API 密钥等情况下返回 `False`，让应用跳过该提供商。

## 查询顺序、默认来源和重新加载 { #order-primary-provider-and-reloading }

- 在**设置 > 下载 > 歌词来源**中，自定义提供商与内置的 `musixmatch`、`netease`、`lrclib`、`betterlyrics`、`binilyrics`、`kugou` 和 `lyricsplus` 一起列出。在下拉菜单中选择**默认来源**，然后在**备用来源**中勾选其他需要的来源并调整顺序。
- Better Lyrics 和 BiniLyrics 默认关闭。可在此启用，获取逐行同步歌词，以及可用的逐字同步 TTML 歌词。
- KuGou 和 LyricsPlus 同样默认关闭。KuGou 对中文歌曲覆盖较好，提供逐字时间；LyricsPlus 返回带音节时间的 JSON。两者都会生成逐字同步的 Lyricsfile 备选歌词。
- 应用首先单独查询默认来源，只要找到歌词就会使用。若无结果，应用会按列表顺序查询其余已启用的来源，每次最多三个。如果目前得分最高的结果是同步歌词且得分达到 100，就会停止查询。把你最信任的备用来源排在前面。
- 如果自定义提供商的 `name` 与内置提供商相同（例如 `name = "musixmatch"`），它会**替换**该内置提供商。内置提供商失效时，你可以用这种方式修复，无需等待应用更新。
- 修改磁盘上的提供商文件后，应用会在下一次查询歌词时自动重新加载，无需重启。

## 函数输入：`InferredSong` { #function-input-inferredsong }

`InferredSong` 是应用根据现有信息整理出的最佳歌曲描述。歌词查询最重要的字段包括：

- `title`：规范化后的歌曲标题。
- `artist`：规范化后的艺人名称（应用能够推断时才有值）。
- `source`：元数据来源，例如 YouTube 或其他输入路径。


## 返回类型：`LyricsPayload` 或 `None` { #return-type-lyricspayload-or-none }


对于需要返回更多结构化信息的提供商，`LyricsPayload` 是其标准返回类型。

它包含以下字段：

- `lyrics`：歌词文本本身（多行字符串）。
- `is_synced`：歌词是否包含时间戳。
- `provider`：简短的提供商名称，例如 `hello-world`。
- `inferred_song`：本次查询使用的 `InferredSong`。
- `provider_score`：应用比较多个备用匹配结果时使用的内部置信度分数。
    - 取值范围为 0 到 250，分数越高越优先。
- `provider_details`：用于调试或未来扩展的可选额外元数据。
- `isrc`：可选的录音标识码（ISRC）。应用可以用它查找带逐词时间戳的 TTML 歌词（见下文）。
- `alternatives`：可选的 `LyricsAlternative` 元组。当提供商可以提供同一结果的其他格式时，可以使用此字段。基础歌词仍然是处理时的安全默认值；界面可以选择 TTML 替代版本，同时保留基础 LRC，以便需要时降级。

带有可选 TTML 升级的提供商示例：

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

内置的 Musixmatch 提供商使用此接口实现可选的 TTML 升级。如果升级失败，应用会将其视为缺少替代版本，因此基础歌词结果仍然可用。

### 支持的替代格式 { #supported-alternative-formats }

| `format` | 内容 | 要求 |
|---|---|---|
| `ttml` | 原始 TTML XML | 每行歌词都需要带有 `begin` 和 `end` 的逐词 `<span>` |
| `lyricsfile` | LRCLIB 提供的原始 [Lyricsfile 1.0](https://github.com/tranxuanthang/lyricsfile/blob/main/SPECIFICATION.md) YAML | 每行歌词和该行 `words` 列表中的每个词都要有各自的 `start_ms` |
| `auto` | 上述任一格式 | 应用会根据内容识别格式 |

直接返回原始文本即可。查询歌词时，应用会检查替代版本，跳过格式未知或缺少逐词时间戳的版本，基础歌词仍然可用。保存歌曲时，应用会将选中的逐词同步版本转换为自己的 JSON 歌词格式。

Lyricsfile 最多可包含 262,144 个字符，嵌套深度最多为 32 层。请勿使用 YAML 别名或合并键。

返回 Lyricsfile 替代版本的示例：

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

### 通过 ISRC 免费获取 TTML 歌词 { #free-ttml-upgrade-by-isrc }

如果已有同步歌词、尚无逐词同步版本，且你的来源知道录音的 ISRC，可以在 `LyricsPayload` 上设置 `isrc="USUM72403305"`。当这个结果被选中时，应用会用该 ISRC 从 `LYRICS_TTML_STORAGE_URL` 获取逐词同步的 TTML，并在找到时提供升级选项。如果由提供商自行查询，即使返回 `None`，也应在结果上设置 `isrc_ttml_attempted=True`，以免重复请求同一录音。

```python
from services.lyrics_upgrades import fetch_ttml_by_isrc

ttml = await fetch_ttml_by_isrc("USUM72403305")  # None when unavailable
```

## 实现说明 { #implementation-notes }

- 如果提供商调用 HTTP API，请使用 `httpx` 发起网络请求。
- 如果提供商需要调用其他程序，请使用 `subprocess`。
- 自定义提供商也可以代理到专用的歌词 Web 服务器。

## Hello World 示例 { #helloworld-example }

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

- 必须从 `services.lyrics_types` 导入相关类型，否则加载器无法识别你的提供商。
- 认证信息、代理设置等其他变量，可以在类构造函数或类属性中声明。
- `lyrics` 必须是多行字符串，不能是文件、路径或 URL 引用。
- `is_synced` 为 `False` 时表示纯文本歌词，为 `True` 时表示歌词包含时间戳。
- 不要返回歌词为空的 `LyricsPayload`；这种情况下应返回 `None`。
- 如果希望应用将你的提供商作为备用来源考虑，请不要返回空分数或 0 分，使用 1 分或更高分数。
- 备用匹配结果的最高分为 250。如果默认来源已找到歌词，应用会直接使用它；排在后面的备用提供商也可能不会被查询。
