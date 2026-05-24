# LaunchAgents templates

Estos archivos son **templates** — los servicios reales viven en `~/Library/LaunchAgents/`.

## Instalación

```bash
# Reemplaza __HOME__ con tu home y copia a LaunchAgents
sed "s|__HOME__|$HOME|g" com.diego.finanzas-dashboard.plist.template \
  > ~/Library/LaunchAgents/com.diego.finanzas-dashboard.plist

sed "s|__HOME__|$HOME|g" ai.hermes.dashboard.plist.template \
  > ~/Library/LaunchAgents/ai.hermes.dashboard.plist

sed "s|__HOME__|$HOME|g" start-finanzas-dashboard.sh.template \
  > ~/.local/bin/start-finanzas-dashboard.sh
chmod +x ~/.local/bin/start-finanzas-dashboard.sh

# Cargar servicios
launchctl load ~/Library/LaunchAgents/com.diego.finanzas-dashboard.plist
launchctl load ~/Library/LaunchAgents/ai.hermes.dashboard.plist
```

## Puertos
- `8787` → finanzas-dashboard (specific finance UI)
- `8788` → hermes-dashboard (integrated: finance + emotional + jobs)

## Logs
- Stdout: `~/.hermes/logs/finanzas-dashboard.log`
- Stderr: `~/.hermes/logs/finanzas-dashboard.err.log`
