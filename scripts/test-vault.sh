#!/usr/bin/env bash
# The keeper's Vault path against a real server: an OpenBao dev server (Vault's API, MPL-2.0) on
# 127.0.0.1:18200, an AppRole that may read secret/data/ontological/*, one KV v2 secret — then the
# Vault cases of test/credentials.test.js. The server lives only for the run.
#   bash scripts/test-vault.sh            (downloads OpenBao into .cache/openbao once, checksum verified)
#   BAO_BIN=/path/to/bao bash scripts/test-vault.sh
set -euo pipefail
source "$(dirname "$0")/env.sh"
VER="${OPENBAO_VERSION:-2.7.2}"
ARCH="$(uname -m | sed 's/x86_64/amd64/')"
BAO="${BAO_BIN:-$CACHE/openbao/bao}"
if [ ! -x "$BAO" ]; then
  mkdir -p "$CACHE/openbao"; cd "$CACHE/openbao"
  f="openbao_${VER}_darwin_${ARCH}.tar.gz"
  curl -sSfL -o "$f" "https://github.com/openbao/openbao/releases/download/v${VER}/$f"
  want="$(curl -sSfL "https://github.com/openbao/openbao/releases/download/v${VER}/checksums.txt" | awk -v f="$f" '$2==f {print $1}')"
  [ "$(shasum -a 256 "$f" | awk '{print $1}')" = "$want" ] || { echo "checksum mismatch for $f" >&2; exit 1; }
  tar xzf "$f" bao; cd - >/dev/null
fi

ADDR="http://127.0.0.1:18200"
ROOT_TOKEN="$(node -e 'console.log(require("crypto").randomBytes(16).toString("hex"))')"
LOG="$CACHE/openbao/dev.log"
"$BAO" server -dev -dev-listen-address=127.0.0.1:18200 -dev-root-token-id="$ROOT_TOKEN" >"$LOG" 2>&1 &
PID=$!
trap 'kill $PID 2>/dev/null || true' EXIT
for _ in $(seq 1 50); do curl -sf "$ADDR/v1/sys/health" >/dev/null && break; sleep 0.2; done

api() { curl -sSf -H "X-Vault-Token: $ROOT_TOKEN" -H 'content-type: application/json' "$@"; }
api -X POST "$ADDR/v1/sys/auth/approle" -d '{"type":"approle"}' >/dev/null
api -X PUT "$ADDR/v1/sys/policies/acl/ontological" -d '{"policy":"path \"secret/data/ontological/*\" { capabilities = [\"read\"] }"}' >/dev/null
api -X POST "$ADDR/v1/auth/approle/role/ontological" -d '{"token_policies":["ontological"],"token_ttl":"10m"}' >/dev/null
api -X POST "$ADDR/v1/secret/data/ontological/erp" -d '{"data":{"password":"from-vault:pw","user":"fabric_ro"}}' >/dev/null
ROLE_ID="$(api "$ADDR/v1/auth/approle/role/ontological/role-id" | node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>console.log(JSON.parse(s).data.role_id))')"
SECRET_ID="$(api -X POST "$ADDR/v1/auth/approle/role/ontological/secret-id" | node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>console.log(JSON.parse(s).data.secret_id))')"

cd "$ROOT"
OG_TEST_VAULT_ADDR="$ADDR" OG_TEST_VAULT_ROLE_ID="$ROLE_ID" OG_TEST_VAULT_SECRET_ID="$SECRET_ID" \
  node --test test/credentials.test.js
