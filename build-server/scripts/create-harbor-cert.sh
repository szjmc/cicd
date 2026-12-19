#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || exit 1
ip=${1:?用法: sudo bash scripts/create-harbor-cert.sh 构建机公网IPv4}
[[ $ip =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]
dir=/opt/cicd/certs
install -d -m 0700 "$dir"
[[ ! -e $dir/privkey.pem && ! -e $dir/fullchain.pem ]] || { echo '证书已存在，拒绝覆盖'; exit 1; }
openssl req -x509 -newkey rsa:3072 -sha256 -days 365 -nodes \
  -keyout "$dir/privkey.pem" -out "$dir/fullchain.pem" \
  -subj "/CN=$ip" -addext "subjectAltName=IP:$ip" \
  -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign'
chmod 600 "$dir/privkey.pem"
chmod 644 "$dir/fullchain.pem"
openssl x509 -in "$dir/fullchain.pem" -noout -fingerprint -sha256
