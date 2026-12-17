# Ears (optional, compose profile "ears"): wake word, speech recognition, voice ID and face ID, all on this machine.
# Build context: the repository root. With an NVIDIA GPU the installer builds it with EARS_GPU=1 (adds CUDA libraries).
FROM python:3.12-slim

ARG EARS_GPU=0
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 curl \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir torch torchaudio --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir "faster-whisper==1.2.1" "speechbrain==1.1.2" opencv-python-headless numpy "cryptography>=44" \
 && if [ "$EARS_GPU" = "1" ]; then pip install --no-cache-dir "nvidia-cublas-cu12" "nvidia-cudnn-cu12==9.*"; fi

RUN useradd -m -u 1000 ears && mkdir -p /data && chown ears:ears /data
COPY ears/ears.py /app/ears.py
ENV EARS_DATA=/data HF_HOME=/data/hf PYTHONUNBUFFERED=1 PYTHONWARNINGS=ignore
# the CUDA libraries from pip (only present in the GPU build)
ENV LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib
USER ears
VOLUME /data
EXPOSE 8771
HEALTHCHECK --interval=60s --timeout=5s --start-period=900s CMD curl -fsS http://127.0.0.1:8771/health || exit 1
CMD ["python3", "/app/ears.py"]
