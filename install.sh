#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "ERRO na linha $LINENO: $BASH_COMMAND. Instalação NÃO concluída." >&2' ERR
die(){ echo "ERRO: $*" >&2; exit 1; }
[ "$EUID" -eq 0 ] || die "execute com: sudo bash install.sh"
. /etc/os-release; [ "$ID" = ubuntu ] || die "apenas Ubuntu é suportado"
[ "$(uname -m)" = x86_64 ] || die "apenas x86_64"
SRC="$(cd "$(dirname "$0")" && pwd)"; DIR=/opt/simulador-cctv
export DEBIAN_FRONTEND=noninteractive
if [ -z "${RTSP_STUDIO_NOAPT:-}" ]; then
apt-get update -qq
apt-get install -y -qq curl openssl iproute2 >/dev/null
command -v docker >/dev/null || apt-get install -y -qq docker.io >/dev/null
docker compose version >/dev/null 2>&1 || apt-get install -y -qq docker-compose-v2 >/dev/null || apt-get install -y -qq docker-compose-plugin >/dev/null
fi
systemctl enable --now docker >/dev/null

used(){ ss -H -ln"$1" | awk '{print $4}' | grep -qE ":$2$"; }
pick(){ local p=$2; while used "$1" "$p"; do p=$((p+1)); done; echo "$p"; }

mkdir -p "$DIR/data/videos" "$DIR/data/cache" "$DIR/data/logs"
[ "$SRC" = "$DIR" ] || cp -r "$SRC/app" "$SRC/Dockerfile" "$SRC/docker-compose.yml" "$SRC/install.sh" "$SRC/uninstall.sh" "$SRC/.dockerignore" "$SRC/LICENSE.txt" "$SRC/TERMOS-DE-USO-BETA.txt" "$SRC/THIRD-PARTY-NOTICES.txt" "$DIR/"
cd "$DIR"
if [ ! -f .env ]; then
  IP=$(ip -4 route get 1.1.1.1 2>/dev/null | grep -oP 'src \K\S+' || hostname -I | awk '{print $1}')
  [ -n "$IP" ] || die "não foi possível detectar o IP"
  WEB=$(pick t 8080); RTSP=$(pick t 8554)
  RTP=18000; while used u $RTP || used u $((RTP+1)) || used u $((RTP+2)) || used u $((RTP+3)); do RTP=$((RTP+10)); done
  API=$(pick t 9997)
  ONVIF=8001
  while :; do
    ok=1; for p in $(seq $ONVIF $((ONVIF+63))); do if used t $p || [ $p = $WEB ] || [ $p = $RTSP ]; then ok=0; break; fi; done
    [ $ok = 1 ] && break; ONVIF=$((ONVIF+100))
  done
  umask 077
  cat > .env <<E
HOST_IP=$IP
WEB_PORT=$WEB
RTSP_PORT=$RTSP
RTP_PORT=$RTP
API_PORT=$API
ONVIF_BASE=$ONVIF
PUB_PASS=$(openssl rand -hex 16)
E
  used u 3702 && echo "AVISO: UDP 3702 já em uso; a descoberta ONVIF pode ser afetada."
fi
grep -q "^HLS_PORT=" .env || echo "HLS_PORT=$(pick t 18888)" >> .env
set -a; . ./.env; set +a
docker compose build web
docker compose up -d --force-recreate
for i in $(seq 1 60); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$WEB_PORT/" || true); [ "$code" = 000 ] && code=$(curl -sk -o /dev/null -w '%{http_code}' "https://127.0.0.1:$WEB_PORT/" || true)
  case "$code" in 200|302|307|401) [ -f data/mediamtx.yml ] && break;; esac
  [ "$i" = 60 ] && { docker compose logs --tail 30; die "a interface não respondeu"; }
  sleep 2
done
sleep 5
[ "$(docker compose ps --status running -q | wc -l)" = 4 ] || { docker compose logs --tail 30; die "há serviços parados"; }
command -v ufw >/dev/null && ufw status | grep -q "Status: active" && echo "AVISO: UFW ativo. Libere TCP $WEB_PORT,$RTSP_PORT,$ONVIF_BASE:$((ONVIF_BASE+63)) e UDP 3702,$RTP_PORT:$((RTP_PORT+3))."
SCH=http; [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$WEB_PORT/" || true)" = 000 ] && SCH=https
echo "$HOST_IP:$WEB_PORT" > "$DIR/panel.url"; chmod 644 "$DIR/panel.url"
cat <<E
========================================
 RTSP STUDIO
========================================
Instalação concluída!

Interface Web:
$SCH://$HOST_IP:$WEB_PORT

RTSP:
rtsp://$HOST_IP:$RTSP_PORT/camera1

ONVIF (câmera 1): porta $ONVIF_BASE
Vídeos no servidor: $DIR/data/videos
Câmeras suportadas: 64
========================================
E
echo "Primeiro acesso (instalação nova): usuário admin, senha admin. A troca da senha é obrigatória no primeiro login."
