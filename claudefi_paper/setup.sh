#!/usr/bin/env bash
# Descarga claudefi en una versión fija y lo adapta para paper trading con poco capital
# y un modelo LLM alternativo (p. ej. uno gratuito de OpenRouter).
#
# Uso: bash claudefi_paper/setup.sh <directorio_destino>
# Variables:
#   START_BALANCE  saldo inicial por mercado (por defecto 50)
#   LLM_MODEL      modelo a usar en lugar de los de Claude (vacío = no tocar)
set -euo pipefail

DEST="${1:-claudefi}"
PATCH_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/patches"
CLAUDEFI_COMMIT="e86dea3d3c5777d1145137c935de8e5487bcf0bf"
START_BALANCE="${START_BALANCE:-50}"
LLM_MODEL="${LLM_MODEL:-}"

if [ ! -d "$DEST/.git" ]; then
  # GitHub a veces responde 403/5xx un momento: reintentar
  for i in 1 2 3 4; do
    git clone --quiet https://github.com/claudefi/claudefi "$DEST" && break
    rm -rf "$DEST"; echo "clone falló, reintento $i"; sleep $((i * 15))
  done
  [ -d "$DEST/.git" ] || { echo "No se pudo clonar claudefi"; exit 1; }
fi
cd "$DEST"
git fetch --quiet --depth 1 origin "$CLAUDEFI_COMMIT" 2>/dev/null || true
git checkout --quiet --force "$CLAUDEFI_COMMIT"

# 0) Parches propios (robustez con modelos que no son Claude)
for p in "$PATCH_DIR"/*.patch; do
  [ -e "$p" ] && git apply "$p"
done

# 1) Saldo inicial: claudefi trae 2500 por mercado escrito a mano en varios sitios.
sed -i "s/@default(2500)/@default(${START_BALANCE})/" prisma/schema.prisma
sed -i "s/Balance: 2500,/Balance: ${START_BALANCE},/" src/db/prisma.ts
sed -i "s/return 2500;/return ${START_BALANCE};/; \
        s/dlmm: 2500, perps: 2500, polymarket: 2500, spot: 2500/dlmm: ${START_BALANCE}, perps: ${START_BALANCE}, polymarket: ${START_BALANCE}, spot: ${START_BALANCE}/; \
        s/const INITIAL_BALANCE = 2500;/const INITIAL_BALANCE = ${START_BALANCE};/" src/db/index.ts

if grep -rn "2500" prisma/schema.prisma src/db/prisma.ts src/db/index.ts; then
  echo "ERROR: quedan saldos de 2500 sin parchear" >&2
  exit 1
fi

# 2) Modelo: sustituye todos los IDs de Claude escritos a mano por LLM_MODEL.
if [ -n "$LLM_MODEL" ]; then
  for id in claude-opus-4-5-20251101 claude-sonnet-4-20250514 claude-3-5-sonnet-20241022 claude-3-5-haiku-20241022; do
    grep -rl --include='*.ts' "$id" src | xargs -r sed -i "s|'$id'|'$LLM_MODEL'|g"
  done
  if grep -rn --include='*.ts' -E "'claude-(opus|sonnet|3-5)[^']*'" src | grep -v '/test' | grep -v 'src/tests/'; then
    echo "AVISO: quedan IDs de Claude sin sustituir (ver arriba)" >&2
  fi
fi

echo "claudefi listo en $(pwd) (commit ${CLAUDEFI_COMMIT:0:7}, saldo ${START_BALANCE}, modelo ${LLM_MODEL:-por defecto})"
