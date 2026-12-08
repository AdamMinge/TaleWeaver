# ComfyUI for TaleWeaver's pictures: needs an NVIDIA GPU (8 GB is enough for SDXL at the
# sizes TaleWeaver asks for). SDXL base is downloaded into the models volume on first start.
#   docker compose -f deploy/compose.yml --profile images up -d --build
FROM pytorch/pytorch:2.9.1-cuda12.8-cudnn9-runtime

ARG COMFYUI_VERSION=v0.47.1
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /comfyui
RUN curl -fsSL "https://github.com/Comfy-Org/ComfyUI/archive/refs/tags/${COMFYUI_VERSION}.tar.gz" \
    | tar -xz --strip-components=1 \
    && pip install --no-cache-dir -r requirements.txt \
    && rm -rf models && ln -s /models models \
    && useradd --system --create-home --home-dir /home/comfy comfy \
    && chown -R comfy:comfy /comfyui
COPY deploy/comfyui-start.sh /usr/local/bin/comfyui-start
RUN chmod 755 /usr/local/bin/comfyui-start

VOLUME /models
EXPOSE 8188
ENTRYPOINT ["comfyui-start"]
