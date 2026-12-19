from pathlib import Path
from hashlib import sha256

root = Path(__file__).resolve().parent
build = root / 'build-server/vendor'
control = root / 'control-server/vendor'
checks = dict(line.split('=', 1) for line in
              (root / 'control-server/config/control.env.example').read_text().splitlines()
              if '=' in line)
files = {
    build / 'harbor-offline-installer-v2.15.5.tgz': '18f9d4c47ad603743591e814b6c32136532ba7670132a94f4d9661f0fe46882c',
    control / 'k3d-linux-amd64': checks['K3D_SHA256'],
    control / 'kubectl': checks['KUBECTL_SHA256'],
    control / 'argocd-install.yaml': checks['ARGOCD_MANIFEST_SHA256'],
}
jenkins = build / 'jenkins.tar.sha256'
files[build / 'jenkins.tar'] = jenkins.read_text().split()[0] if jenkins.exists() else None
for path, expected in files.items():
    partial = Path(str(path) + '.ranges')
    if path.is_file():
        digest = sha256()
        with path.open('rb') as f:
            for block in iter(lambda: f.read(1048576), b''):
                digest.update(block)
        status = '可上传' if digest.hexdigest() == expected else '校验失败'
    elif partial.exists():
        with partial.open('rb') as f:
            size = sum(len(block) for block in iter(lambda: f.read(2097152), b'') if block[:4096].strip(b'\0'))
        status = f'未完成 {size / 1048576:.1f} MiB ({size/partial.stat().st_size:.1%})'
    else:
        status = '未就绪'
    print(path.name, status)
