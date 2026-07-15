# Auf den Multi-Arch-Index-Digest gepinnt: reproduzierbare Builds, kein stilles
# Nachladen eines neu getaggten (evtl. kompromittierten) Base-Images. Digest turnusmaessig
# aktualisieren (docker buildx imagetools inspect python:3.12-slim).
FROM python:3.12-slim@sha256:c3d81d25b3154142b0b42eb1e61300024426268edeb5b5a26dd7ddf64d9daf28

# uv (gepinnt) installiert reproduzierbar aus uv.lock — exakt die festgeschriebenen,
# inkl. transitiven Versionen, statt beim Build das jeweils Neueste zu ziehen.
RUN pip install --no-cache-dir uv==0.11.28

WORKDIR /app
COPY . /app
# --frozen: genau der Lock (bricht ab, statt ihn stillschweigend zu aendern). Nur die
# genutzten Format-Backends + Web-UI, keine dev-Tools. Installiert ins .venv.
RUN uv sync --frozen --extra ui --extra yaml --extra po --extra rich
ENV PATH="/app/.venv/bin:$PATH"

# Nicht als root laufen: begrenzt den Schaden, falls die Web-UI (sie parst beliebige
# hochgeladene Locale-Dateien) kompromittiert wird. Auf Docker Desktop (Windows/macOS)
# greift der Bind-Mount unabhaengig von der UID; auf nativem Linux ggf. in
# docker-compose.yml `user: "${UID}:${GID}"` setzen, falls /work-Schreibrechte fehlen.
RUN useradd --create-home --uid 1000 app
USER app

EXPOSE 8765

# Standard: die lokale Web-UI. Im Container an 0.0.0.0 binden — der Host erreicht sie
# ueber das Port-Mapping (siehe docker-compose.yml, dort auf 127.0.0.1 gemappt).
ENTRYPOINT ["deepl-i18n"]
CMD ["serve", "--host", "0.0.0.0", "--no-browser"]
