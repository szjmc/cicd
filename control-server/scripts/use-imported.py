"""Use local images only on the single-node k3d control cluster."""
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys

NODE = 'k3d-control-server-0'
K = ['/usr/local/sbin/cicd-kubectl']
NS = K + ['-n', 'argocd']
PAUSE = 'docker.io/rancher/mirrored-pause:3.6'
SOCKET = '/run/k3s/containerd/containerd.sock'
CTR = ['ctr', '--address', SOCKET, '-n', 'k8s.io', 'images']


def output(args):
    return sp.check_output(args, text=True)


def images():
    prefix = ['docker', 'exec', NODE]
    cli = ['crictl', '--runtime-endpoint', 'unix://' + SOCKET, 'images', '-o', 'json']
    result = sp.run(prefix + cli, capture_output=True, text=True)
    if result.returncode == 0:
        return {tag for img in json.loads(result.stdout)['images'] for tag in img.get('repoTags') or []}
    result = sp.run(prefix + CTR + ['ls', '-q'], capture_output=True, text=True)
    if result.returncode:
        sys.exit('无法读取节点 containerd，请检查节点内 ctr 和套接字：' + result.stderr + result.stdout)
    return set(result.stdout.splitlines())


def import_stream(src):
    result = sp.run(['docker', 'exec', '-i', NODE] + CTR + ['import', '-'], stdin=src)
    if result.returncode:
        sys.exit('节点 containerd 导入失败，未修改工作负载。请检查上方错误。')


def ensure(required):
    missing = required - images()
    for archive, expected in [('pause-3.6-amd64.tar', {PAUSE}), ('argo-images.tar', required - {PAUSE})]:
        path = Path('/opt/cicd') / archive
        if missing & expected and path.is_file():
            print('从本地导入', path, flush=True)
            with path.open('rb') as src:
                import_stream(src)
            missing = required - images()
    for name in sorted(missing):
        if sp.run(['docker', 'image', 'inspect', name], stdout=sp.DEVNULL,
                  stderr=sp.DEVNULL).returncode == 0:
            print('从宿主 Docker 导入', name, flush=True)
            with sp.Popen(['docker', 'save', name], stdout=sp.PIPE) as src:
                import_stream(src.stdout)
                if src.wait():
                    sys.exit('docker save 失败')
    missing = required - images()
    if missing:
        sys.exit('节点缺少以下镜像，请导入相同名称和标签后重试。未修改工作负载。\n' +
                 '\n'.join(sorted(missing)))
    print('节点镜像检查通过', flush=True)


def plan(items):
    required = {PAUSE}
    changes = []
    for item in items:
        name = item['metadata']['name']
        if not name.startswith('argocd-'):
            continue
        resource = item['kind'].lower() + '/' + name
        spec = item['spec']['template']['spec']
        patch = {}
        for field in ('containers', 'initContainers'):
            for c in spec.get(field, []):
                required.add(c['image'])
                if c.get('imagePullPolicy') != 'Never':
                    patch.setdefault(field, []).append(dict(name=c['name'], imagePullPolicy='Never'))
        if patch:
            changes.append((resource, {'spec': {'template': {'spec': patch}}}))
    return required, changes


def render(text):
    text = re.sub(r'(?m)^        imagePullPolicy: \w+\s*$', '', text)
    return re.sub(r'(?m)^(        image: [^\n]+)$', r'\1\n        imagePullPolicy: Never', text)


def main():
    if os.geteuid() != 0:
        sys.exit('请用 sudo python3 运行')
    if len(sys.argv) == 2:
        text = render(Path(sys.argv[1]).read_text())
        refs = set(re.findall(r'(?m)^        image: (\S+)$', text))
        if not refs or 'imagePullPolicy: Always' in text:
            sys.exit('无法识别安装清单')
        ensure(refs | {PAUSE})
        sp.run(NS + ['apply', '--server-side', '-f', '-'], input=text, text=True, check=True)
    else:
        items = json.loads(output(NS + ['get', 'deployment,statefulset', '-o', 'json']))['items']
        if not any(i['metadata']['name'] == 'argocd-server' for i in items):
            sys.exit('当前集群未发现 argocd-server')
        required, changes = plan(items)
        ensure(required)
        for resource, patch in changes:
            sp.run(NS + ['patch', resource, '--type=strategic', '-p', json.dumps(patch)], check=True)
    sp.run(NS + ['get', 'pods', '-o', 'wide'], check=True)
    print('已设置 Never。等待控制器完成滚动更新，使用 cicd-kubectl -n argocd get pods -w 查看。')


if __name__ == '__main__':
    main()
