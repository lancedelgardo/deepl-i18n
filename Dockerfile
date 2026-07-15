FROM python:3.12-slim

WORKDIR /app
COPY . /app
# Installiert das Tool mit Web-UI + allen Format-Backends
RUN pip install --no-cache-dir ".[ui,yaml,po,rich]"

EXPOSE 8765

# Standard: die lokale Web-UI. Im Container an 0.0.0.0 binden — der Host erreicht sie
# ueber das Port-Mapping (siehe docker-compose.yml, dort auf 127.0.0.1 gemappt).
ENTRYPOINT ["deepl-i18n"]
CMD ["serve", "--host", "0.0.0.0", "--no-browser"]
