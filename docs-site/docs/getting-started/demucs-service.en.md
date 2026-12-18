# Demucs Service

The Demucs service uses AI to separate vocals and generate timed lyrics. You can run it on the same computer as the main app or on a separate machine with a more powerful GPU.

Demucs and WhisperX run slowly on a CPU. If you only need vocal separation, try [Spleeter on CPU](#spleeter-docker). To align lyrics with WhisperX, install the [full Demucs service](#demucs_svc).

Approximate processing times for a three-minute song on Windows 11 with an Intel Core i7-12700K and an NVIDIA RTX 4070 Super (12 GB).

| Backend | GPU | CPU only |
|---|---|---|
| Demucs htdemucs | 10s | 1m 20s |
| SherpaONNX Spleeter | N/A | 20s |
| WhisperX | 15s | 1m20s |

## Spleeter on Linux with Docker { #spleeter-docker }

!!! warning "WhisperX lyrics alignment is unavailable in this image"
    The container only separates vocals. For precise karaoke timing, configure your lyrics providers to [download word-synced lyrics](../tasks/create-ai-karaoke.md#ttml-lyrics-upgrade). To use Spleeter with WhisperX, install the [full service](#demucs_svc) and the Spleeter model directly on the host.

[`vttc08/demucs-karaoke-spleeter:latest`](https://hub.docker.com/r/vttc08/demucs-karaoke-spleeter) separates vocals on amd64 and arm64 without a GPU. It includes FFmpeg and the fp16 model. Run it in its own directory alongside the main app.

```bash
mkdir karaoke-spleeter && cd karaoke-spleeter
curl -fLO https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/main/demucs_svc/compose.yml
mkdir -p data
PUID=$(id -u) PGID=$(id -g) docker compose up -d
```

Once the service starts, check its health

```bash
curl -fsS http://localhost:8001/health
```

In the main app’s [karaoke processing settings](../configuration/karaoke-processing.md), set the service URL to `http://<host>:8001` using the server’s LAN address. Select **Sherpa+Spleeter** and **fp16**, then save. This completes the CPU setup.

## Full service with Demucs and WhisperX { #demucs_svc }

The steps below use Windows and PowerShell. On Linux, follow the same sequence using the commands for your shell.

### 1. Install [Python 3.10](https://www.python.org/downloads/release/python-3100/).

- Only Python 3.10 has been tested with all ML dependencies. Newer Python versions may not work.
- You can also try using `uv` or `conda`, as long as you have a working virtual environment that can run `whisperx` and `demucs`.

### 2. Download the code and dependencies.
#### Application
```powershell
git clone https://github.com/vttc08/demucs-karaoke-app
```

- If Git is not available, you can download and extract the repository as a ZIP file, then open the resulting folder in PowerShell.


```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

#### Download [PyTorch](https://pytorch.org/get-started/locally/):

```powershell
pip install torch==2.8.0+cu126 torchaudio==2.8.0+cu126 torchvision==0.23.0+cu126 --index-url https://download.pytorch.org/whl/cu126
```

- Choose CPU if your GPU doesn't support CUDA.

#### Project dependencies:

```powershell
cd demucs-karaoke-app # the location where you downloaded the code
cd demucs_svc
pip install -r requirements.txt
```

For a CPU-only installation, use:

```powershell
uv pip install --index-strategy unsafe-first-match -r requirements-cpu.txt
```

!!! Warning
    For CPU-only use, explicitly add `DEMUCS_DEVICE=cpu` to the `.env` file in `demucs_svc`.

### 3. Prepare a Hugging Face token. 

Some WhisperX models require authentication. Accept the license agreement for the following models:

- [pyannote/speaker-diarization](https://huggingface.co/pyannote/speaker-diarization)
- [pyannote/segmentation](https://huggingface.co/pyannote/segmentation)

Generate a personal access token from [Hugging Face](https://huggingface.co/settings/tokens) and save it to a file.

```powershell
New-Item -ItemType Directory -Force -Path $env:HF_HOME | Out-Null
$env:HF_TOKEN_PATH="$env:HF_HOME\token"
Set-Content -Path $env:HF_TOKEN_PATH -Value "<your_huggingface_token>"
```

If `HF_HOME` is not set, check your system or user environment variables.

### 4. Run the application.

   ```powershell
   uvicorn.exe app:app --host 0.0.0.0 --port 8001
   ```

### 5. Verify application health.

**PyTorch:**

   ```powershell
   python -c "import torch, torchaudio; print(torch.__version__); print(torchaudio.__version__); print(torch.cuda.is_available())"
   ```

**Web app:**

   ```powershell
   (curl.exe -fsSL http://localhost:8001/health | ConvertFrom-Json).status # ok
   (curl.exe -fsSL http://localhost:8001/health | ConvertFrom-Json).supported_backends # demucs sherpa_spleeter
   ```

### Conda quick setup (optional)

If you prefer Conda, create an environment and install the Demucs service dependencies with:

```powershell
conda create --name demucs-karaoke python=3.10
conda activate demucs-karaoke
cd demucs-karaoke-app\demucs_svc
python -m pip install -r requirements.txt
```

Install the matching PyTorch build using the command above, adjusted for your CUDA or CPU setup. Then continue with the Hugging Face token, service startup, and health-check steps.

## Next Steps

- [Configure the Demucs service](../configuration/karaoke-processing.md#demucs-service)
