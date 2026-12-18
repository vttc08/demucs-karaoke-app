# Servizio Demucs {#demucs-service}

Il servizio Demucs usa l’IA per separare la voce e sincronizzare i testi. Puoi eseguirlo sullo stesso computer dell’applicazione principale o su un altro con una GPU più potente.

Demucs e WhisperX sono lenti su CPU. Se devi solo separare la voce, prova [Spleeter su CPU](#spleeter-docker). Per sincronizzare i testi con WhisperX, installa il [servizio Demucs completo](#demucs_svc).

La tabella mostra i tempi di elaborazione approssimativi per un brano tipico di tre minuti.

Testato su Windows 11, CPU: Intel i7-12700K, GPU: Nvidia RTX 4070 Super 12GB

| Backend | GPU | Solo CPU |
|---|---|---|
| Demucs htdemucs | 10s | 1m 20s |
| SherpaONNX Spleeter | N/A | 20s |
| WhisperX | 15s | 1m20s |

## Spleeter su Linux con Docker { #spleeter-docker }

!!! warning "Questa immagine non consente di sincronizzare i testi con WhisperX"
    Il container serve solo a separare la voce. Per una sincronizzazione precisa, configura i fornitori di testi per [scaricare testi sincronizzati parola per parola](../tasks/create-ai-karaoke.md#ttml-lyrics-upgrade). Per usare Spleeter con WhisperX, installa il [servizio completo](#demucs_svc) e il modello Spleeter direttamente sul sistema host.

[`vttc08/demucs-karaoke-spleeter:latest`](https://hub.docker.com/r/vttc08/demucs-karaoke-spleeter) separa la voce su amd64 e arm64 senza GPU. Include FFmpeg e il modello fp16. Usa una directory separata da quella dell’applicazione principale.

```bash
mkdir karaoke-spleeter && cd karaoke-spleeter
curl -fLO https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/main/demucs_svc/compose.yml
mkdir -p data
PUID=$(id -u) PGID=$(id -g) docker compose up -d
```

Dopo l’avvio, verifica lo stato del servizio

```bash
curl -fsS http://localhost:8001/health
```

Nelle [impostazioni di elaborazione del karaoke](../configuration/karaoke-processing.md) dell’applicazione, imposta l’URL del servizio su `http://<host>:8001` usando l’indirizzo del server sulla rete locale. Seleziona **Sherpa+Spleeter** e **fp16**, quindi salva. La configurazione per CPU è completa.

## Servizio completo con Demucs e WhisperX { #demucs_svc }

I passaggi seguenti si riferiscono a Windows e PowerShell. Su Linux segui gli stessi passaggi adattando i comandi alla tua shell.

### 1. Installare [Python 3.10](https://www.python.org/downloads/release/python-3100/). {#1-install-python-310httpswwwpythonorgdownloadsreleasepython-3100}

- Solo Python 3.10 è stato testato con tutte le dipendenze ML. Le versioni più recenti di Python potrebbero non funzionare.
- Puoi anche usare `uv` o `conda`, purché l'ambiente virtuale riesca a eseguire `whisperx` e `demucs`.

### 2. Scaricare il codice e le dipendenze {#2-download-the-code-and-dependencies}
#### Applicazione {#application}
```powershell
git clone https://github.com/vttc08/demucs-karaoke-app
```

- Se Git non è disponibile, puoi scaricare il repository come file ZIP, estrarlo e aprire la cartella risultante in PowerShell.


```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

#### Scarica [PyTorch](https://pytorch.org/get-started/locally/): {#download-pytorchhttpspytorchorgget-startedlocally}

```powershell
pip install torch==2.8.0+cu126 torchaudio==2.8.0+cu126 torchvision==0.23.0+cu126 --index-url https://download.pytorch.org/whl/cu126
```

- Se la tua GPU non supporta CUDA, scegli la versione per CPU.

#### Dipendenze del progetto: {#project-dependencies}

```powershell
cd demucs-karaoke-app # the location where you downloaded the code
cd demucs_svc
pip install -r requirements.txt
```

Per installare usando solo la CPU, esegui:

```powershell
uv pip install --index-strategy unsafe-first-match -r requirements-cpu.txt
```

!!! warning "Attenzione"
    Per usare solo la CPU, aggiungi esplicitamente `DEMUCS_DEVICE=cpu` al file `.env` in `demucs_svc`.

### 3. Preparare un token Hugging Face {#3-prepare-a-hugging-face-token}

Alcuni modelli WhisperX richiedono l'autenticazione. Accetta i termini di licenza dei seguenti modelli:

- [pyannote/speaker-diarization](https://huggingface.co/pyannote/speaker-diarization)
- [pyannote/segmentation](https://huggingface.co/pyannote/segmentation)

Genera un token di accesso personale da [Hugging Face](https://huggingface.co/settings/tokens) e salvalo in un file.

```powershell
New-Item -ItemType Directory -Force -Path $env:HF_HOME | Out-Null
$env:HF_TOKEN_PATH="$env:HF_HOME\token"
Set-Content -Path $env:HF_TOKEN_PATH -Value "<your_huggingface_token>"
```

Se `HF_HOME` non è impostata, controlla le variabili d'ambiente di sistema o dell'utente.

### 4. Avviare l'applicazione {#4-run-the-application}

   ```powershell
   uvicorn.exe app:app --host 0.0.0.0 --port 8001
   ```

### 5. Verificare lo stato dell'applicazione {#5-verify-application-health}

**PyTorch:**

   ```powershell
   python -c "import torch, torchaudio; print(torch.__version__); print(torchaudio.__version__); print(torch.cuda.is_available())"
   ```

**Web app:**

   ```powershell
   (curl.exe -fsSL http://localhost:8001/health | ConvertFrom-Json).status # ok
   (curl.exe -fsSL http://localhost:8001/health | ConvertFrom-Json).supported_backends # demucs sherpa_spleeter
   ```

### Configurazione rapida con Conda (facoltativa) {#conda-quick-setup-optional}

Se preferisci Conda, crea un ambiente e installa le dipendenze del servizio Demucs con:

```powershell
conda create --name demucs-karaoke python=3.10
conda activate demucs-karaoke
cd demucs-karaoke-app\demucs_svc
python -m pip install -r requirements.txt
```

Installa la versione di PyTorch corrispondente usando il comando riportato sopra e adattandolo alla configurazione CUDA o CPU. Poi segui i passaggi per configurare il token Hugging Face, avviare il servizio e verificarne lo stato.

## Passaggi successivi {#next-steps}

- [Configurare il servizio Demucs](../configuration/karaoke-processing.md#demucs-service)
