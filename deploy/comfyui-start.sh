#!/usr/bin/env bash
# Start ComfyUI, first fetching the checkpoint TaleWeaver uses when the volume lacks it
# (about 7 GB, once). Another checkpoint can be put in /models/checkpoints by hand and
# chosen with TALEWEAVER_IMAGES_CHECKPOINT.
set -euo pipefail

CHECKPOINT=/models/checkpoints/sd_xl_base_1.0.safetensors
SOURCE=https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors

mkdir -p /models/checkpoints /models/vae /models/loras
if [[ ! -s "$CHECKPOINT" ]]; then
  echo "Downloading SDXL base into the models volume (once)..."
  curl -fL --retry 5 --retry-delay 10 -C - -o "$CHECKPOINT.part" "$SOURCE"
  mv "$CHECKPOINT.part" "$CHECKPOINT"
fi

cd /comfyui
exec python main.py --listen 0.0.0.0 --port 8188 --disable-auto-launch
