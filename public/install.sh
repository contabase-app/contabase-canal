#!/usr/bin/env bash
set +xv
set -euo pipefail
umask 077
command -v python3 >/dev/null || { printf '%s\n' 'Erro: Python 3.9+ é necessário; nenhuma dependência será instalada.' >&2; exit 1; }
python3 -E -s -B -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || { printf '%s\n' 'Erro: Python 3.9+ é necessário.' >&2; exit 1; }
command -v curl >/dev/null || { printf '%s\n' 'Erro: curl é necessário.' >&2; exit 1; }
CHANNEL_BASE="https://get-contabase.pages.dev"
temporary="$(mktemp -d "${TMPDIR:-/tmp}/contabase-entry.XXXXXX")"
child=''
cleanup() {
  if [ -n "$child" ]; then
    kill -TERM "$child" 2>/dev/null || true
    wait "$child" 2>/dev/null || true
  fi
  rm -rf -- "$temporary"
}
trap cleanup EXIT
trap 'exit 2' HUP INT TERM
download() {
  local name="$1" digest="$2"
  # No redirect: an HTTP 3xx is never executable content.
  local status
  status="$(curl --disable --proto '=https' --tlsv1.2 --fail --silent --show-error \
    --connect-timeout 10 --max-time 60 --max-filesize 1048576 \
    --write-out '%{http_code}' --output "$temporary/$name" \
    "$CHANNEL_BASE/bootstrap/$name")"
  [ "$status" = 200 ] || { printf '%s\n' 'Erro: download do motor indisponível.' >&2; exit 1; }
  python3 -E -s -B -c 'import hashlib,sys; sys.exit(0 if hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest() == sys.argv[2] else 1)' "$temporary/$name" "$digest" \
    || { printf '%s\n' 'Erro: motor divergente do snapshot da entrada; tente novamente após alinhamento do canal.' >&2; exit 1; }
}
download contract.py 17b6afb95dccd5b50db8e3ba1da73696358124d34240908c09f2c5f077de48f1
download transport.py 6a5270f42451054935f99062d420d153897e17d107f1499da5619ff6a36d297e
download engine.py cde40974d3d2d7d642ef94c9591701fb98d58f3017e41ae46debb489decf28d6
python3 -E -s -B "$temporary/engine.py" --entry-channel stable "$@" <&0 &
child=$!
result=0
wait "$child" || result=$?
child=''
exit "$result"
