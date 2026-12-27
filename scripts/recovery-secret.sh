#!/bin/bash
# What is needed to read the backups, from this Mac's login keychain. Without it no archive can be opened.
#   scripts/recovery-secret.sh copy [ACCOUNT]     to the clipboard for 60 seconds, to paste into your password manager
#   scripts/recovery-secret.sh verify [ACCOUNT]   compares what you stored there (copy it from there first) with the keychain
# ACCOUNT: supabase-backup-key (the default), azure-archive-key for the archives of the earlier Azure version, or platform-env for its stored files (base64 of its secret).
set -euo pipefail
cd "$(dirname "$0")/.."
item=personal-cloud-recovery account=${2:-supabase-backup-key}
mac() { security find-generic-password -s "$item" -a "$account" -w; }
hash() { shasum -a 256 | cut -c1-16; }
case "${1:-}" in
  copy) mac | tr -d '\n' | pbcopy; echo "In the clipboard for 60 seconds. Paste it into your password manager now."; sleep 60
        if [ "$(pbpaste | tr -d '\n' | hash)" = "$(mac | tr -d '\n' | hash)" ]; then pbcopy </dev/null; fi; echo "Clipboard cleared." ;;
  verify) [ "$(pbpaste | tr -d '[:space:]' | hash)" = "$(mac | tr -d '\n' | hash)" ] && echo "identical" || { echo "DIFFERENT" >&2; exit 1; }; pbcopy </dev/null ;;
  *) sed -n 2,5p "$0"; exit 2 ;;
esac
