# Servicio Demucs

El servicio Demucs usa IA para separar las voces y generar letras sincronizadas. Puedes ejecutarlo en el mismo equipo que la aplicación principal o en otro con una GPU más potente.

Demucs y WhisperX son lentos en CPU. Si solo necesitas separar las voces, prueba [Spleeter en CPU](#spleeter-docker). Para sincronizar las letras con WhisperX, instala el [servicio Demucs completo](#demucs_svc).

La siguiente tabla muestra el tiempo de procesamiento aproximado para una canción típica de 3 minutos.

Probado en Windows 11; CPU: Intel i7-12700K; GPU: Nvidia RTX 4070 Super 12GB.

| Backends | GPU | Solo CPU |
|---|---|---|
| Demucs htdemucs | 10 s | 1 min 20 s |
| SherpaONNX Spleeter | N/D | 20 s |
| WhisperX | 15 s | 1 min 20 s |

## Spleeter en Linux con Docker { #spleeter-docker }

!!! warning "Esta imagen no permite sincronizar letras con WhisperX"
    El contenedor solo separa las voces. Para lograr una sincronización precisa, configura los proveedores de letras para [descargar letras sincronizadas palabra por palabra](../tasks/create-ai-karaoke.md#ttml-lyrics-upgrade). Para usar Spleeter con WhisperX, instala el [servicio completo](#demucs_svc) y el modelo de Spleeter directamente en el servidor.

[`vttc08/demucs-karaoke-spleeter:latest`](https://hub.docker.com/r/vttc08/demucs-karaoke-spleeter) separa voces en amd64 y arm64 sin GPU. Incluye FFmpeg y el modelo fp16. Ejecútalo en un directorio distinto al de la aplicación principal.

```bash
mkdir karaoke-spleeter && cd karaoke-spleeter
curl -fLO https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/main/demucs_svc/compose.yml
mkdir -p data
PUID=$(id -u) PGID=$(id -g) docker compose up -d
```

Cuando arranque el servicio, comprueba su estado

```bash
curl -fsS http://localhost:8001/health
```

En los [ajustes de procesamiento de karaoke](../configuration/karaoke-processing.md) de la aplicación, configura la URL del servicio como `http://<host>:8001` usando la dirección local del servidor. Selecciona **Sherpa+Spleeter** y **fp16** y guarda los cambios. La configuración para CPU ya está lista.

## Servicio completo con Demucs y WhisperX { #demucs_svc }

Los pasos siguientes usan Windows y PowerShell. En Linux, sigue el mismo orden con los comandos de tu intérprete de órdenes.

### 1. Instala [Python 3.10](https://www.python.org/downloads/release/python-3100/).

- Solo se ha probado Python 3.10 con todas las dependencias de ML. Es posible que las versiones más recientes de Python no funcionen.
- También puedes probar a usar `uv` o `conda`, siempre que tengas un entorno virtual funcional que pueda ejecutar `whisperx` y `demucs`.

### 2. Descarga el código y las dependencias.
#### Aplicación
```powershell
git clone https://github.com/vttc08/demucs-karaoke-app
```

- Si Git no está disponible, puedes descargar y extraer el repositorio como archivo ZIP y abrir después la carpeta resultante en PowerShell.


```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

#### Descarga [PyTorch](https://pytorch.org/get-started/locally/):

```powershell
pip install torch==2.8.0+cu126 torchaudio==2.8.0+cu126 torchvision==0.23.0+cu126 --index-url https://download.pytorch.org/whl/cu126
```

- Elige CPU si tu GPU no es compatible con CUDA.

#### Dependencias del proyecto:

```powershell
cd demucs-karaoke-app # the location where you downloaded the code
cd demucs_svc
pip install -r requirements.txt
```

Para instalar únicamente para CPU, usa:

```powershell
uv pip install --index-strategy unsafe-first-match -r requirements-cpu.txt
```

!!! warning "Advertencia"
    Para usar solo la CPU, añade explícitamente `DEMUCS_DEVICE=cpu` al archivo `.env` de `demucs_svc`.

### 3. Prepara un token de Hugging Face.

Algunos modelos de WhisperX requieren autenticación. Acepta el acuerdo de licencia de los siguientes modelos:

- [pyannote/speaker-diarization](https://huggingface.co/pyannote/speaker-diarization)
- [pyannote/segmentation](https://huggingface.co/pyannote/segmentation)

Genera un token de acceso personal en [Hugging Face](https://huggingface.co/settings/tokens) y guárdalo en un archivo.

```powershell
New-Item -ItemType Directory -Force -Path $env:HF_HOME | Out-Null
$env:HF_TOKEN_PATH="$env:HF_HOME\token"
Set-Content -Path $env:HF_TOKEN_PATH -Value "<your_huggingface_token>"
```

Si `HF_HOME` no está configurado, revisa las variables de entorno del sistema o del usuario.

### 4. Ejecuta la aplicación.

   ```powershell
   uvicorn.exe app:app --host 0.0.0.0 --port 8001
   ```

### 5. Verifica el estado de la aplicación. { #5-verify-application-health }

**PyTorch:**

   ```powershell
   python -c "import torch, torchaudio; print(torch.__version__); print(torchaudio.__version__); print(torch.cuda.is_available())"
   ```

**Aplicación web:**

   ```powershell
   (curl.exe -fsSL http://localhost:8001/health | ConvertFrom-Json).status # ok
   (curl.exe -fsSL http://localhost:8001/health | ConvertFrom-Json).supported_backends # demucs sherpa_spleeter
   ```

### Configuración rápida con Conda (opcional)

Si prefieres Conda, crea un entorno e instala las dependencias del servicio Demucs con:

```powershell
conda create --name demucs-karaoke python=3.10
conda activate demucs-karaoke
cd demucs-karaoke-app\demucs_svc
python -m pip install -r requirements.txt
```

Instala la compilación de PyTorch correspondiente mediante el comando anterior, ajustado a tu configuración de CUDA o CPU. A continuación, continúa con los pasos del token de Hugging Face, inicio del servicio y comprobación de estado.

## Próximos pasos

- [Configurar el servicio Demucs](../configuration/karaoke-processing.md#demucs-service)
