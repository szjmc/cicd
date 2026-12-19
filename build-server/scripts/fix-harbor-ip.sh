#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || exit 1
ip=8.138.91.45
base=/opt/cicd
cert=$base/certs/fullchain.pem
key=$base/certs/privkey.pem
trust=/etc/docker/certs.d/$ip/ca.crt
cd "$base/harbor/harbor"
for f in harbor.yml docker-compose.yml prepare "$cert" "$key" "$base/build.env"; do
  [[ -s $f ]] || { echo "缺少 $f"; exit 1; }
done
docker compose config -q
python3 - <<'PY'
import yaml
c=yaml.safe_load(open('harbor.yml'))
assert c['hostname'] in ('8.138.91.45','8.139.91.45') and not c.get('external_url'), '请核对 hostname 和 external_url'
assert c['https']['certificate']=='/opt/cicd/certs/fullchain.pem' and c['https']['private_key']=='/opt/cicd/certs/privkey.pem'
assert c['https']['port']==443
PY
grep -q '^HARBOR_HOST=' "$base/build.env"
backup=$(mktemp -d "$base/harbor-ip-backup.XXXXXXXX")
echo "配置备份 $backup"
cp -a harbor.yml docker-compose.yml "$cert" "$key" "$base/build.env" "$backup/"
if [[ -f $trust ]]; then cp "$trust" "$backup/ca.crt"; fi
if ! openssl verify -CAfile "$cert" -verify_ip "$ip" "$cert" >/dev/null 2>&1; then
  openssl req -x509 -newkey rsa:3072 -nodes -days 365 -sha256 \
    -keyout "$backup/new.key" -out "$backup/new.crt" -subj "/CN=$ip" \
    -addext "subjectAltName=IP:$ip" -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign'
  openssl verify -CAfile "$backup/new.crt" -verify_ip "$ip" "$backup/new.crt"
fi
rollback() {
  trap - ERR
  echo "应用失败，尝试恢复原配置。备份位于 $backup"
  cp -a "$backup/harbor.yml" "$backup/docker-compose.yml" .
  cp -a "$backup/fullchain.pem" "$backup/privkey.pem" "$base/certs/"
  cp -a "$backup/build.env" "$base/"
  if [[ -f $backup/ca.crt ]]; then install -m 0644 "$backup/ca.crt" "$trust"; else rm -f "$trust"; fi
  ./prepare
  docker compose up -d --pull never --force-recreate
  exit 1
}
trap rollback ERR
if [[ -f $backup/new.crt ]]; then
  install -m 0600 "$backup/new.key" "$key"
  install -m 0644 "$backup/new.crt" "$cert"
fi
sed -i "s/^HARBOR_HOST=.*/HARBOR_HOST=$ip/" "$base/build.env"
sed -i "s/^hostname:.*/hostname: $ip/" harbor.yml
grep -Fxq "hostname: $ip" harbor.yml
install -D -m 0644 "$cert" "$trust"
docker compose down
./prepare
docker compose up -d --pull never
trap - ERR
sha256sum "$cert"
probe() {
  curl --noproxy '*' --cacert "$cert" -sS -o /dev/null -w '%{http_code}' --max-time 6 "$@" "https://$ip/v2/"
}
for i in {1..30}; do
  code=$(probe --connect-to "$ip:443:127.0.0.1:443" 2>/dev/null || true)
  if [[ $code == 401 || $code == 200 ]]; then break; fi
  sleep 3
done
echo "本机 TLS 检查 HTTP $code"
if [[ $code != 401 && $code != 200 ]]; then
  docker compose ps
  probe --connect-to "$ip:443:127.0.0.1:443" || true
  exit 2
fi
code=$(probe || true)
echo "公网 IP 检查 HTTP $code"
if [[ $code != 401 && $code != 200 ]]; then
  echo '本机证书验证已通过，公网路径仍有问题。请检查安全组与公网回环。'
  exit 3
fi
