#!/bin/bash
# Runs a script from standard input as root on the server, without SSH, and prints its output (Azure keeps the last 4 KB).
#   scripts/vm.sh [ARG=value ...] < script      fails if the script fails
set -euo pipefail
cd "$(dirname "$0")/.."; export PATH="$PWD/.tools/az/bin:$PATH"
tf() { .tools/bin/terraform -chdir=infra output -raw "$1"; }
f=$(mktemp); trap 'rm -f "$f"' EXIT
{ echo "#!/bin/bash"; for a in "$@"; do printf 'export %s=%q\n' "${a%%=*}" "${a#*=}"; done; echo 'dc() { /usr/local/sbin/pcloud-deploy compose "$@"; }'
  echo 'main() { set -euo pipefail'; cat; printf '\n}\n( main ) 2>&1\n[ $? = 0 ] && echo VM-OK || echo VM-FAILED\n'; } > "$f"
bash -n "$f"
out=$(az vm run-command invoke -g "$(tf resource_group)" -n "$(tf vm)" --command-id RunShellScript --scripts "@$f" --query "value[0].message" -o tsv --only-show-errors)
sed -e '/^Enable succeeded/d' -e '/^\[stdout\]$/d' -e '/^\[stderr\]$/d' -e '/^VM-OK$/d' -e '/^$/d' <<<"$out"
grep -q '^VM-OK' <<<"$out"
