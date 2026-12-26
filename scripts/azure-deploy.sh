#!/bin/bash
# scripts/azure-deploy.sh deploy VERSION | rollback     needs: az signed in; GROUP, VM, RELEASES from `terraform output`
set -euo pipefail
cd "$(dirname "$0")/.."
: "${GROUP:?}" "${VM:?}" "${RELEASES:?}"
case "$1" in
  deploy)
    v=$2; read -r file sum < <(scripts/release.sh "$v" "${ARCHITECTURE:-linux/amd64}")
    az storage blob upload --auth-mode login --overwrite false --blob-url "$RELEASES/$v.tar.gz" --file "$file" --only-show-errors >/dev/null
    command="pcloud-deploy '$v' '$sum'" ;;
  rollback) command="pcloud-deploy rollback" ;;
  *) echo "deploy VERSION | rollback" >&2; exit 2 ;;
esac
# run-command reports success even when the script fails, so the outcome is read from a marker it prints itself.
out=$(az vm run-command invoke -g "$GROUP" -n "$VM" --command-id RunShellScript --scripts "$command && echo PCLOUD-OK || echo PCLOUD-FAILED" --query "value[0].message" -o tsv)
echo "$out"
grep -q '^PCLOUD-OK' <<<"$out"
