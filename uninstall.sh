#!/usr/bin/env bash
# Remove somente o RTSP Studio. Uso: sudo bash uninstall.sh [--purge]
#   (sem opção)  remove serviços e imagens, MANTÉM câmeras, vídeos e configurações
#   --purge      remove também todos os dados em /opt/simulador-cctv
set -uo pipefail
[ "$EUID" -eq 0 ] || { echo "Execute com: sudo bash uninstall.sh [--purge]" >&2; exit 1; }
DIR=/opt/simulador-cctv
if command -v docker >/dev/null 2>&1; then
  [ -f "$DIR/docker-compose.yml" ] && (cd "$DIR" && docker compose -p simcctv down --remove-orphans >/dev/null 2>&1)
  for c in simcctv-web-1 simcctv-streamer-1 simcctv-onvif-1 simcctv-mediamtx-1; do docker rm -f "$c" >/dev/null 2>&1; done
  docker rmi simcctv-app >/dev/null 2>&1          # imagens em uso por outros containers não são removidas
  docker rmi bluenviron/mediamtx:1.12.3 >/dev/null 2>&1
fi
if [ "${1:-}" = "--purge" ]; then rm -rf "$DIR"; echo "RTSP Studio removido, incluindo todos os dados."
else echo "RTSP Studio removido. Seus dados foram mantidos em $DIR/data."; fi
