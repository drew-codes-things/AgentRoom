FROM python:3.13-slim

ARG AGENT_ROOM_UID=10998
ARG AGENT_ROOM_GID=10998

COPY *.py LICENSE AUTHORS /app/room/
COPY static /app/room/static
COPY deploy/docker/supervisor.py /app/supervisor.py

RUN chmod -R a+rX,go-w /app \
 && printf '#!/bin/sh\nexec python3 /app/supervisor.py hub "$@"\n' > /usr/local/bin/hub \
 && chmod 755 /usr/local/bin/hub \
 && install -d -m 700 -o "$AGENT_ROOM_UID" -g "$AGENT_ROOM_GID" /var/lib/agent-room /var/lib/agent-room-code

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER $AGENT_ROOM_UID:$AGENT_ROOM_GID
WORKDIR /app
EXPOSE 8790
HEALTHCHECK --interval=30s --timeout=6s --start-period=60s --retries=3 CMD ["python3", "/app/supervisor.py", "health"]
ENTRYPOINT ["python3", "/app/supervisor.py"]
