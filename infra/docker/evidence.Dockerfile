# Reuse the already-built offline parser's pinned Poppler/Pillow runtime.
# No package/model download or provider is needed for this image.
FROM menumotion-parser:local
COPY services/agent/src/menumotion_agent/evidence_media.py /app/evidence_media.py
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "180", "python", "-I", "/app/evidence_media.py"]
