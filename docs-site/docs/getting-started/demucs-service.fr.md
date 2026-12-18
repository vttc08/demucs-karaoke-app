# Service Demucs { #demucs-service }

Le service Demucs utilise l’IA pour isoler la voix et synchroniser les paroles. Vous pouvez l’exécuter sur la même machine que l’application principale ou sur une autre machine équipée d’un GPU plus puissant.

Demucs et WhisperX sont lents sur CPU. Pour isoler uniquement la voix, essayez [Spleeter sur CPU](#spleeter-docker). Pour synchroniser les paroles avec WhisperX, installez le [service Demucs complet](#demucs_svc).

Temps de traitement indicatifs pour une chanson de trois minutes.

Testé sur Windows 11, CPU: Intel i7-12700K, GPU: Nvidia RTX 4070 Super 12 Go

| Moteur | GPU | CPU seul |
|---|---|---|
| Demucs htdemucs | 10s | 1m 20s |
| SherpaONNX Spleeter | N/A | 20s |
| WhisperX | 15s | 1m20s |

## Spleeter sous Linux avec Docker { #spleeter-docker }

!!! warning "Cette image ne permet pas de synchroniser les paroles avec WhisperX"
    Le conteneur sert uniquement à isoler la voix. Pour un minutage précis, configurez vos fournisseurs de paroles pour [télécharger des paroles synchronisées mot à mot](../tasks/create-ai-karaoke.md#ttml-lyrics-upgrade). Pour utiliser Spleeter avec WhisperX, installez le [service complet](#demucs_svc) et le modèle Spleeter directement sur la machine hôte.

[`vttc08/demucs-karaoke-spleeter:latest`](https://hub.docker.com/r/vttc08/demucs-karaoke-spleeter) isole la voix sur amd64 et arm64 sans GPU. L’image inclut FFmpeg et le modèle fp16. Utilisez un répertoire distinct de celui de l’application principale.

```bash
mkdir karaoke-spleeter && cd karaoke-spleeter
curl -fLO https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/main/demucs_svc/compose.yml
mkdir -p data
PUID=$(id -u) PGID=$(id -g) docker compose up -d
```

Une fois le service démarré, vérifiez son état

```bash
curl -fsS http://localhost:8001/health
```

Dans les [paramètres de traitement du karaoké](../configuration/karaoke-processing.md) de l’application, indiquez l’URL du service `http://<host>:8001` en utilisant l’adresse du serveur sur le réseau local. Sélectionnez **Sherpa+Spleeter** et **fp16**, puis enregistrez. La configuration sur CPU est terminée.

## Service complet avec Demucs et WhisperX { #demucs_svc }

Les étapes ci-dessous utilisent Windows et PowerShell. Sous Linux, suivez les mêmes étapes en adaptant les commandes à votre interpréteur.

### 1. Installer [Python 3.10](https://www.python.org/downloads/release/python-3100/). { #1-install-python-310httpswwwpythonorgdownloadsreleasepython-3100 }

- Seul Python 3.10 a été testé avec toutes les dépendances ML. Les versions plus récentes de Python peuvent ne pas fonctionner.
- Vous pouvez aussi utiliser `uv` ou `conda` dans un environnement virtuel capable d’exécuter `whisperx` et `demucs`.

### 2. Télécharger le code et les dépendances. { #2-download-the-code-and-dependencies }
#### Application { #application }
```powershell
git clone https://github.com/vttc08/demucs-karaoke-app
```

- Si Git n'est pas disponible, vous pouvez télécharger et extraire le dépôt en tant que fichier ZIP, puis ouvrir le dossier résultant dans PowerShell.


```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

#### Télécharger [PyTorch](https://pytorch.org/get-started/locally/): { #download-pytorchhttpspytorchorgget-startedlocally }

```powershell
pip install torch==2.8.0+cu126 torchaudio==2.8.0+cu126 torchvision==0.23.0+cu126 --index-url https://download.pytorch.org/whl/cu126
```

- Choisissez CPU si votre GPU ne supporte pas CUDA.

#### Dépendances du projet : { #project-dependencies }

```powershell
cd demucs-karaoke-app # dossier contenant le code téléchargé
cd demucs_svc
pip install -r requirements.txt
```

Pour une installation utilisant uniquement le CPU, exécutez :

```powershell
uv pip install --index-strategy unsafe-first-match -r requirements-cpu.txt
```

!!! warning "Attention"
    Pour utiliser uniquement le CPU, ajoutez explicitement `DEMUCS_DEVICE=cpu` au fichier `.env` de `demucs_svc`.

### 3. Préparez un jeton Hugging Face. { #3-prepare-a-hugging-face-token }

Certains modèles WhisperX nécessitent une authentification. Acceptez le contrat de licence pour les modèles suivants :

- [pyannote/speaker-diarization](https://huggingface.co/pyannote/speaker-diarization)
- [pyannote/segmentation](https://huggingface.co/pyannote/segmentation)

Créez un jeton d’accès personnel sur [Hugging Face](https://huggingface.co/settings/tokens) et enregistrez-le dans un fichier.

```powershell
New-Item -ItemType Directory -Force -Path $env:HF_HOME | Out-Null
$env:HF_TOKEN_PATH="$env:HF_HOME\token"
Set-Content -Path $env:HF_TOKEN_PATH -Value "<your_huggingface_token>"
```

Si `HF_HOME` n’est pas défini, vérifiez les variables d’environnement du système ou de votre compte.

### 4. Exécutez l'application. { #4-run-the-application }

   ```powershell
   uvicorn.exe app:app --host 0.0.0.0 --port 8001
   ```

### 5. Vérifier la santé de l'application. { #5-verify-application-health }

**PyTorch:**

   ```powershell
   python -c "import torch, torchaudio; print(torch.__version__); print(torchaudio.__version__); print(torch.cuda.is_available())"
   ```

**Application Web:**

   ```powershell
   (curl.exe -fsSL http://localhost:8001/health | ConvertFrom-Json).status # ok
   (curl.exe -fsSL http://localhost:8001/health | ConvertFrom-Json).supported_backends # demucs sherpa_spleeter
   ```

### Configuration rapide de Conda (facultative) { #conda-quick-setup-optional }

Si vous préférez Conda, créez un environnement et installez les dépendances du service Demucs avec :

```powershell
conda create --name demucs-karaoke python=3.10
conda activate demucs-karaoke
cd demucs-karaoke-app\demucs_svc
python -m pip install -r requirements.txt
```

Installez la compilation PyTorch correspondante en utilisant la commande ci-dessus, ajustée pour votre configuration CUDA ou CPU. Continuez ensuite avec le jeton Hugging Face, le démarrage de service et les étapes de contrôle de santé.

## Prochaines étapes { #next-steps }

- [Configurer le service Demucs](../configuration/karaoke-processing.md#demucs-service)
