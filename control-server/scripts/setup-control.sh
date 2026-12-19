#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || exit 1
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 22.04 ]] || exit 1
if ! command -v python3 >/dev/null || [[ ! -s /etc/ssl/certs/ca-certificates.crt ]]; then
  apt-get update
  apt-get install -y python3 ca-certificates
fi
source "${1:-/opt/cicd/control.env}"
for k in K3D_BINARY K3D_SHA256 KUBECTL_BINARY KUBECTL_SHA256 K3S_IMAGE ARGOCD_MANIFEST ARGOCD_MANIFEST_SHA256; do
  [[ -n ${!k:-} && ${!k} != *CHANGE_ME* ]] || { echo "请配置 $k"; exit 1; }
done
docker info >/dev/null
for value in "$K3D_SHA256" "$KUBECTL_SHA256" "$ARGOCD_MANIFEST_SHA256"; do [[ $value =~ ^[a-f0-9]{64}$ ]]; done
echo "$K3D_SHA256  $K3D_BINARY" | sha256sum -c -
echo "$KUBECTL_SHA256  $KUBECTL_BINARY" | sha256sum -c -
echo "$ARGOCD_MANIFEST_SHA256  $ARGOCD_MANIFEST" | sha256sum -c -
install -m 0755 "$K3D_BINARY" /usr/local/bin/k3d
install -m 0755 "$KUBECTL_BINARY" /usr/local/bin/kubectl
[[ ! -e /opt/cicd/control.kubeconfig ]] || { echo '已有控制集群凭据，拒绝覆盖'; exit 1; }
k3d cluster create control --image "$K3S_IMAGE" --servers 1 --agents 0 \
  --api-port 127.0.0.1:6446 --k3s-arg '--disable=traefik@server:*' \
  --k3s-arg '--disable=servicelb@server:*' --wait
umask 077
k3d kubeconfig get control > /opt/cicd/control.kubeconfig
cat > /usr/local/sbin/cicd-kubectl <<'EOF'
#!/bin/sh
exec /usr/local/bin/kubectl --kubeconfig=/opt/cicd/control.kubeconfig "$@"
EOF
chmod 0755 /usr/local/sbin/cicd-kubectl
cicd-kubectl create namespace argocd --dry-run=client -o yaml | cicd-kubectl apply -f -
python3 "$(dirname "$0")/use-imported.py" "$ARGOCD_MANIFEST"
