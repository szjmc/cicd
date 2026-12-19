#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || exit 1
src=$(cd "$(dirname "$0")/.." && pwd)
read -rp 'Gitee GitOps HTTPS URL: ' REPO_URL
read -rp 'Local k3s API HTTPS URL (same as exported cluster Secret): ' API_SERVER
[[ $REPO_URL =~ ^https://gitee.com/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+(\.git)?$ ]]
[[ $API_SERVER =~ ^https://[a-zA-Z0-9][a-zA-Z0-9.-]*:[0-9]+$ ]]
export REPO_URL API_SERVER
python3 - "$src/infra/argocd/application.yaml" <<'PY' | cicd-kubectl apply -f -
import os,sys
from pathlib import Path
s=Path(sys.argv[1]).read_text()
print(s.replace('https://gitee.com/YOUR_OWNER/YOUR_GITOPS.git',os.environ['REPO_URL']).replace('https://K3S_API_DOMAIN:443',os.environ['API_SERVER']))
PY
