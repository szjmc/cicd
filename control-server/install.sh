#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
[[ $EUID == 0 && $(uname -m) == x86_64 ]] || { echo '需要 root 和 x86_64'; exit 1; }
docker info >/dev/null
install -d /opt/cicd
if [[ -f vendor/pause-3.6-amd64.tar && ! -e /opt/cicd/pause-3.6-amd64.tar ]]; then
  install -m 0644 vendor/pause-3.6-amd64.tar /opt/cicd/
fi
if [[ -s /opt/cicd/control.kubeconfig ]]; then
  existing=$(/usr/local/sbin/cicd-kubectl -n argocd get deploy argocd-server --ignore-not-found -o name)
  if [[ -n $existing ]]; then
    exec python3 scripts/use-imported.py
  fi
  source /opt/cicd/control.env
  echo "$ARGOCD_MANIFEST_SHA256  $ARGOCD_MANIFEST" | sha256sum -c -
  exec python3 scripts/use-imported.py "$ARGOCD_MANIFEST"
fi
install -d /opt/cicd/vendor
install -m 0644 vendor/{k3d-linux-amd64,kubectl,argocd-install.yaml} /opt/cicd/vendor/
if [[ ! -e /opt/cicd/control.env ]]; then
  install -m 0600 config/control.env.example /opt/cicd/control.env
fi
if [[ -f /opt/cicd/k3d-images.tar ]]; then
  docker load -i /opt/cicd/k3d-images.tar
fi
exec bash scripts/setup-control.sh
