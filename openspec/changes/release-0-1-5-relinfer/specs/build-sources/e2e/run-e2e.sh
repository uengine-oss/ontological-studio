#!/usr/bin/env bash
# Dev-app E2E runs for the 0.1.5 merge: fresh data folder per script, own port block (28xxx), sequential.
#   run-e2e.sh <name> <script> [args...]
set -uo pipefail
R=/Users/uengine/uengine-platform/ontology-studio-desktop-release-0-1-5-relinfer
NAME=$1; shift; SCRIPT=$1; shift
UD=/Users/uengine/worktrees/rel015/ud/$NAME
LOG=/Users/uengine/worktrees/rel015/e2e-logs; mkdir -p "$LOG"
rm -rf "$UD"; mkdir -p "$UD"
export ONTOLOGY_LITE_USER_DATA="$UD" ONTOLOGICAL_STUDIO_USER_DATA="$UD"
export ONTOLOGY_LITE_PG_PORT=28432 ONTOLOGY_LITE_BOLT_PORT=28687 ONTOLOGY_LITE_PORTAL_PORT=28474 ONTOLOGY_LITE_BACKEND_PORT=28500 \
  ONTOLOGY_LITE_MCP_PORT=28510 ONTOLOGY_LITE_WEB_PORT=28600 ONTOLOGY_LITE_KINETIC_PORT=28530 ONTOLOGY_LITE_ERP_PORT=28541 \
  ONTOLOGY_LITE_WMS_PORT=28542 ONTOLOGY_LITE_CRM_PORT=28543 STUDIO_MCP_GATEWAY_PORT=28511
export ONTOLOGY_LITE_KEYCHAIN_NAME="Ontological Studio Test rel015 $NAME"
unset ELECTRON_RUN_AS_NODE
cd "$R"
start=$(date +%s)
node "$SCRIPT" --dev "$@" > "$LOG/$NAME.log" 2>&1
code=$?
echo "exit $code after $(( $(date +%s) - start ))s" >> "$LOG/$NAME.log"
# the run's keychain entry
security delete-generic-password -s "$ONTOLOGY_LITE_KEYCHAIN_NAME Safe Storage" >/dev/null 2>&1 || true
# anything still holding the folder (a failed run)
pkill -f "$UD" 2>/dev/null || true
tail -3 "$LOG/$NAME.log"
exit $code
