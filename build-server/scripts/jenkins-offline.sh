#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")"
[[ $EUID == 0 && $(uname -m) == x86_64 ]] || { echo '需要 root 和 x86_64'; exit 1; }
sha256sum -c SHA256SUMS --quiet
tarfile=${1:-/opt/cicd/jenkins.tar}
image=jenkins/jenkins:lts-jdk21
if [[ -f $tarfile ]]; then
  echo "$(cut -d' ' -f1 jenkins.tar.sha256)  $tarfile" | sha256sum -c -
  docker load -i "$tarfile"
elif [[ $(docker image inspect -f '{{.Id}}' "$image") != "$(cat image-id)" ]]; then
  echo "无法验证本地镜像，请提供 $tarfile"; exit 1
fi
actual=$(docker image inspect -f '{{.Os}}/{{.Architecture}} {{index .Config.Labels "org.opencontainers.image.version"}}' "$image")
[[ $actual == 'linux/amd64 2.580.3' ]] || {
  echo "镜像平台或版本异常：$actual，预期 linux/amd64 2.580.3"; exit 1;
}
dest=/opt/cicd/jenkins
mkdir -p "$dest/plugins"
if [[ -e $dest/compose.yaml ]]; then
  cp "$dest/compose.yaml" "$dest/compose.yaml.bak.$(date +%s)"
fi
install -m 0755 "$(command -v docker)" "$dest/docker"
buildx=$(docker info --format '{{range .ClientInfo.Plugins}}{{if eq .Name "buildx"}}{{.Path}}{{end}}{{end}}')
[[ -x $buildx ]] || { echo '宿主机缺少 Docker Buildx，请检查 docker buildx version'; exit 1; }
install -m 0755 "$buildx" "$dest/docker-buildx"
install -m 0755 jq-linux-amd64 "$dest/jq"
install -m 0644 plugins/*.jpi "$dest/plugins/"
install -m 0644 offline.yaml "$dest/offline.yaml"
cd "$dest"
export DOCKER_GID=$(stat -c %g /var/run/docker.sock)
if ! grep -qs '^DOCKER_GID=' .env; then
  printf '\nDOCKER_GID=%s\n' "$DOCKER_GID" >> .env
fi
docker compose -f offline.yaml run --rm --no-deps --pull never --entrypoint sh jenkins -ec 'docker version && docker buildx version && git --version && jq --version'
cp offline.yaml compose.yaml
docker compose -f compose.yaml up -d --no-build --pull never jenkins
docker compose -f compose.yaml ps jenkins
