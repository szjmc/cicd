"""Prepare the first installation. Run with sudo python3 init-build.py IPV4."""
import ipaddress
import os
from pathlib import Path
import secrets
import subprocess
import sys

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / 'config/build.env.example'


def write_config(ip, target):
    values = {
        'HARBOR_HOST': str(ipaddress.IPv4Address(ip)),
        'HARBOR_ADMIN_PASSWORD': secrets.token_hex(16),
        'HARBOR_DB_PASSWORD': secrets.token_hex(16),
    }
    text = TEMPLATE.read_text(encoding='utf-8')
    for key, value in values.items():
        text = text.replace(key + '=CHANGE_ME', key + '=' + value)
    if 'CHANGE_ME' in text:
        raise ValueError('模板仍有未填写的配置')
    with target.open('x', encoding='utf-8', newline='\n') as output:
        output.write(text)


if __name__ == '__main__':
    if len(sys.argv) != 2 or os.geteuid() != 0:
        sys.exit('用法：sudo python3 init-build.py 构建机公网IPv4')
    ip = str(ipaddress.IPv4Address(sys.argv[1]))
    target = Path('/opt/cicd/build.env')
    if target.exists() or Path('/opt/cicd/harbor/harbor').exists():
        sys.exit('已有配置或 Harbor 安装目录，未覆盖。请查看 README 第 6 节。')
    cert = target.parent / 'certs/fullchain.pem'
    key = target.parent / 'certs/privkey.pem'
    if not cert.exists() and not key.exists():
        subprocess.run(['bash', str(HERE / 'create-harbor-cert.sh'), ip], check=True)
    if not cert.is_file() or not key.is_file():
        sys.exit('已有证书文件不完整，请检查 /opt/cicd/certs')
    def openssl(*args):
        return subprocess.check_output(['openssl', *args])
    if openssl('x509', '-in', str(cert), '-pubkey', '-noout') != openssl('pkey', '-in', str(key), '-pubout'):
        sys.exit('现有证书与私钥不匹配')
    subprocess.run(['openssl', 'verify', '-CAfile', str(cert), '-verify_ip', ip, str(cert)], check=True)
    os.umask(0o077)
    write_config(ip, target)
    print('已生成 /opt/cicd/build.env。下一步运行 sudo bash ~/build-server/scripts/setup-build.sh')
