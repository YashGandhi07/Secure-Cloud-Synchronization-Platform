#!/bin/bash
# scripts/account-code.sh EMAIL [lost-second-factor | person]    a code to choose a password on the Azure server; valid once, for 10 minutes.
# For the administrator, or with `person` for an ordinary account.
set -euo pipefail
[[ ${1:-} =~ ^[^@[:space:]\'\"]+@[^@[:space:]\'\"]+$ ]] || { sed -n 2,3p "$0"; exit 2; }
cd "$(dirname "$0")/.."
case "${2:-}" in "") c=invite-admin ;; lost-second-factor) c=recover-by-code ;; person) c=invite-person ;; *) sed -n 2,3p "$0"; exit 2 ;; esac
echo "Your code (takes about 30 seconds to arrive):"
echo 'dc exec -T worker python -m app.manage "$C" "$EMAIL"' | scripts/vm.sh "EMAIL=$1" "C=$c"
echo "Now open $(.tools/bin/terraform -chdir=infra output -raw address)/admin and choose \"I have a setup or reset code\"."
