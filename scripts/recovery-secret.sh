#!/bin/bash
# What is needed to read the backups, from this Mac's login keychain. Without it no archive can be opened.
#   scripts/recovery-secret.sh copy [ACCOUNT]     to the clipboard for 60 seconds, to paste into your password manager
#   scripts/recovery-secret.sh verify [ACCOUNT]   compares what you stored there (copy it from there first) with the keychain
# ACCOUNT: supabase-backup-key (the default), or platform-env for the archives of the earlier Azure version (base64 of its secret).
# For Azure itself, while it exists:  save, check
set -euo pipefail
cd "$(dirname "$0")/.."; export PATH="$PWD/.tools/az/bin:$PATH"
item=personal-cloud-recovery account=${2:-supabase-backup-key}
case "${1:-}" in save|check) account=platform-env ;; esac
azure() { az keyvault secret show --id "$(.tools/bin/terraform -chdir=infra output -raw vault)secrets/platform-env" --query value -o tsv --only-show-errors | tr -d '\n' | base64 | tr -d '\n'; }
mac() { security find-generic-password -s "$item" -a "$account" -w; }
hash() { shasum -a 256 | cut -c1-16; }
case "${1:-}" in
  save) v=$(azure); [ ${#v} -gt 400 ] || { echo "nothing usable came from Azure" >&2; exit 1; }
        security -i <<<"add-generic-password -U -s $item -a $account -j \"PersonalCloud server keys, base64\" -w $v" # through stdin, so it isn't visible in the process list
        "$0" check ;;
  check) a=$(azure | hash) m=$(mac | tr -d '\n' | hash); [ "$a" = "$m" ] && echo "identical ($a)" || { echo "DIFFERENT" >&2; exit 1; } ;;
  copy) mac | tr -d '\n' | pbcopy; echo "In the clipboard for 60 seconds. Paste it into your password manager now."; sleep 60
        if [ "$(pbpaste | tr -d '\n' | hash)" = "$(mac | tr -d '\n' | hash)" ]; then pbcopy </dev/null; fi; echo "Clipboard cleared." ;;
  verify) [ "$(pbpaste | tr -d '[:space:]' | hash)" = "$(mac | tr -d '\n' | hash)" ] && echo "identical" || { echo "DIFFERENT" >&2; exit 1; }; pbcopy </dev/null ;;
  *) sed -n 2,6p "$0"; exit 2 ;;
esac
