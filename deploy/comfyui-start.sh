#!/usr/bin/env bash
# Start ComfyUI, first fetching the checkpoint TaleWeaver uses when the volume lacks it
# (about 7 GB, once, checked against its published SHA-256). Another checkpoint can be put
# in /models/checkpoints by hand and chosen with TALEWEAVER_IMAGES_CHECKPOINT.
# Runs as root only to fetch the model and hand the volume to the `comfy` user; ComfyUI
# itself runs as `comfy`.
set -euo pipefail

CHECKPOINT=/models/checkpoints/sd_xl_base_1.0.safetensors
SOURCE=https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors
SHA256=31e35c80fc4829d14f90153f4c74cd59c90b779f6afe05a74cd6120b893f7e5b

mkdir -p /models/checkpoints /models/vae /models/loras
if [[ ! -s "$CHECKPOINT" ]]; then
  echo "Downloading SDXL base into the models volume (once)..."
  curl -fL --retry 5 --retry-delay 10 -C - -o "$CHECKPOINT.part" "$SOURCE"
  if ! echo "$SHA256  $CHECKPOINT.part" | sha256sum -c --quiet; then
    rm -f "$CHECKPOINT.part"
    echo "The download doesn't match its checksum: removed. Restart to try again." >&2
    exit 1
  fi
  mv "$CHECKPOINT.part" "$CHECKPOINT"
fi
chown -R comfy:comfy /models

cd /comfyui
exec setpriv --reuid=comfy --regid=comfy --init-groups \
  python main.py --listen 0.0.0.0 --port 8188 --disable-auto-launch
