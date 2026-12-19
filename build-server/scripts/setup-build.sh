#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo '请使用 sudo bash'; exit 1; }
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 22.04 ]] || { echo '需要 Ubuntu 22.04'; exit 1; }
src=$(cd "$(dirname "$0")/.." && pwd)
source "${1:-/opt/cicd/build.env}"
for k in HARBOR_HOST HARBOR_VERSION HARBOR_OFFLINE_SHA256 HARBOR_ADMIN_PASSWORD HARBOR_DB_PASSWORD TLS_CERT TLS_KEY JENKINS_IMAGE; do
  [[ -n ${!k:-} && ${!k} != *CHANGE_ME* ]] || { echo "请配置 $k"; exit 1; }
done
[[ $HARBOR_VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && $HARBOR_OFFLINE_SHA256 =~ ^[a-f0-9]{64}$ ]]
[[ $HARBOR_HOST =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]]
docker info >/dev/null
docker compose version
apt-get update
apt-get install -y curl ca-certificates python3-yaml openssl
if [[ $HARBOR_HOST =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  openssl x509 -in "$TLS_CERT" -noout -checkip "$HARBOR_HOST"
else
  openssl x509 -in "$TLS_CERT" -noout -checkhost "$HARBOR_HOST"
fi
[[ -s $TLS_KEY ]]
install -d -m 0700 /opt/cicd/harbor
[[ ! -e /opt/cicd/harbor/harbor ]] || { echo 'Harbor 已解压，拒绝覆盖；升级或失败恢复请按手册处理'; exit 1; }
pkg=/opt/cicd/harbor/harbor-offline.tgz
local_pkg="$src/vendor/harbor-offline-installer-v${HARBOR_VERSION}.tgz"
if [[ -f $local_pkg ]]; then
  echo "使用已上传的 Harbor 安装包 $local_pkg"
  pkg=$local_pkg
else
  curl -fL --retry 3 "https://github.com/goharbor/harbor/releases/download/v${HARBOR_VERSION}/harbor-offline-installer-v${HARBOR_VERSION}.tgz" -o "$pkg"
fi
if [[ -f $src/vendor/jenkins.tar && $JENKINS_IMAGE == jenkins/jenkins:lts-jdk21 ]]; then
  (cd "$src/vendor" && sha256sum -c jenkins.tar.sha256)
  docker load -i "$src/vendor/jenkins.tar"
fi
echo "$HARBOR_OFFLINE_SHA256  $pkg" | sha256sum -c -
tar -xzf "$pkg" -C /opt/cicd/harbor
export HARBOR_HOST HARBOR_ADMIN_PASSWORD HARBOR_DB_PASSWORD TLS_CERT TLS_KEY
python3 - <<'PY'
import os,yaml
from pathlib import Path
p=Path('/opt/cicd/harbor/harbor')
c=yaml.safe_load((p/'harbor.yml.tmpl').read_text())
c.update(hostname=os.environ['HARBOR_HOST'],data_volume='/data/harbor',harbor_admin_password=os.environ['HARBOR_ADMIN_PASSWORD'])
c['https']={'port':443,'certificate':os.environ['TLS_CERT'],'private_key':os.environ['TLS_KEY']}
c['database']['password']=os.environ['HARBOR_DB_PASSWORD']
(p/'harbor.yml').write_text(yaml.safe_dump(c,sort_keys=False))
(p/'harbor.yml').chmod(0o600)
PY
cd /opt/cicd/harbor/harbor
# 暂不启用 Trivy，为 Jenkins 留出内存。
bash install.sh
install -d -m 0755 /opt/cicd/jenkins
cp "$src/infra/jenkins/compose.yaml" "$src/infra/jenkins/Dockerfile" /opt/cicd/jenkins/
install -d -m 0755 "/etc/docker/certs.d/$HARBOR_HOST"
install -m 0644 "$TLS_CERT" "/etc/docker/certs.d/$HARBOR_HOST/ca.crt"
install -m 0644 "$TLS_CERT" /opt/cicd/jenkins/harbor-ca.crt
export JENKINS_IMAGE JENKINS_HTTP_PORT
export DOCKER_GID=$(stat -c '%g' /var/run/docker.sock)
cd /opt/cicd/jenkins
printf 'JENKINS_IMAGE=%s\nJENKINS_HTTP_PORT=%s\nDOCKER_GID=%s\n' "$JENKINS_IMAGE" "${JENKINS_HTTP_PORT:-18080}" "$DOCKER_GID" > .env
docker compose up -d --build
echo 'Harbor 与 Jenkins 已启动；按 README 完成项目、机器人凭据和 Pipeline 配置。'
