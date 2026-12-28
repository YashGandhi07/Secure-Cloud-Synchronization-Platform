#!/usr/bin/env bash
# An encrypted copy of the live project on this Mac, tested by restoring it into the local Supabase: scripts/mac-backup.sh [FOLDER]
# The keys come from the login keychain (scripts/credentials.py put them there); the folder never holds them.
set -euo pipefail
cd "$(dirname "$0")/.."
folder=${1:-$HOME/PersonalCloud-Backups/supabase}
case "$(cd "$(dirname "$folder")" && pwd)/" in "$PWD"/*) echo "not inside the repository" >&2; exit 2 ;; esac
mac() { security find-generic-password -s personal-cloud-recovery -a "$1" -w; }
BACKUP_KEY=$(mac supabase-backup-key) SOURCE_DB_URL=$(mac supabase-backup-url) BACKUP_TOKEN=$(mac supabase-backup-token)
API_URL=https://$(cat supabase/.temp/project-ref).supabase.co/functions/v1/api SCRATCH_DB_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres
export BACKUP_KEY SOURCE_DB_URL BACKUP_TOKEN API_URL SCRATCH_DB_URL
.venv/bin/python backup/cloud_backup.py backup "$folder" --keep 30 --days 30     # the privacy notice promises 90 days, the disk included
scripts/supabase.sh db reset >/dev/null 2>&1               # the drill needs an empty copy with the same migrations
.venv/bin/python backup/cloud_backup.py drill "$folder"
