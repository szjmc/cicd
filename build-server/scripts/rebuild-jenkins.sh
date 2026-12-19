#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo '请使用 sudo bash'; exit 1; }
src=$(cd "$(dirname "$0")/../infra/jenkins" && pwd)
cd /opt/cicd/jenkins
for file in compose.yaml .env harbor-ca.crt "$src/Dockerfile"; do
  [[ -s $file ]] || { echo "缺少 $file，请先检查 Jenkins 安装目录"; exit 1; }
done
image=${JENKINS_IMAGE:-jenkins/jenkins:lts-jdk21}
[[ $image =~ ^[a-zA-Z0-9][a-zA-Z0-9./:@_-]*$ ]] || exit 1
if [[ ${1:-} == --local ]]; then
  docker image inspect "$image" >/dev/null
else
  if ! docker pull "$image"; then
    echo '基础镜像拉取失败，未更改 Jenkins 配置。请检查 docker info 中的 Registry Mirrors，或导入镜像后使用 --local。'
    exit 1
  fi
fi
docker run --rm --entrypoint sh "$image" -ec '
  . /etc/os-release
  echo "$PRETTY_NAME"
  test "$ID" = debian && test "$VERSION_CODENAME" != bullseye || exit 1
  command -v jenkins-plugin-cli
  java -version
'
backup=$(mktemp -d /opt/cicd/jenkins-backup.XXXXXXXX)
cp .env Dockerfile "$backup/"
echo "已备份原配置到 $backup"
grep -q '^JENKINS_IMAGE=' .env || { echo '缺少 JENKINS_IMAGE'; exit 1; }
sed -i "s|^JENKINS_IMAGE=.*|JENKINS_IMAGE=$image|" .env
export JENKINS_IMAGE="$image"
install -m 0644 "$src/Dockerfile" Dockerfile
docker compose build --no-cache jenkins
docker compose up -d --no-build --no-deps jenkins
docker compose ps jenkins
