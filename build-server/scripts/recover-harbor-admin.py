"""Harbor 2.15.5 single-node Compose admin recovery. Run as root."""
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import subprocess as sp
import sys
import tempfile
import time

ROOT = Path('/opt/cicd/harbor/harbor')
IP = '8.138.91.45'
COMPOSE = ['docker', 'compose', '-f', 'docker-compose.yml']
WHERE = "user_id=1 AND username='admin' AND deleted=false"
FIELDS = 'password,salt,password_version'


def sql(query):
    return sp.run(['docker', 'exec', '-i', 'harbor-db', 'psql', '-XqAt',
                   '-v', 'ON_ERROR_STOP=1', '-U', 'postgres', '-d', 'registry'],
                  input=query, text=True, stdout=sp.PIPE, check=True).stdout.strip()


def login(password):
    # curl reads the credential from stdin, never from argv.
    import base64
    auth = base64.b64encode(('admin:' + password).encode()).decode()
    r = sp.run(['curl', '--noproxy', '*', '--max-time', '5', '--silent',
                '--cacert', '/opt/cicd/certs/fullchain.pem',
                '--connect-to', IP + ':443:127.0.0.1:443', '-H', '@-',
                '-w', '\n%{http_code}', 'https://' + IP + '/api/v2.0/users/current'],
               input='Authorization: Basic ' + auth + '\n', text=True, stdout=sp.PIPE)
    body, _, status = r.stdout.rpartition('\n')
    if status == '200' and json.loads(body).get('username') == 'admin':
        return 'ok'
    return 'failed' if status == '401' else 'unavailable'


def recovery():
    if os.geteuid() != 0:
        sys.exit('请使用 root 执行')
    os.chdir(ROOT)
    os.umask(0o077)
    image = sp.check_output(['docker', 'inspect', '-f', '{{.Config.Image}}',
                             'harbor-core'], text=True).strip()
    if not image.endswith('harbor-core:v2.15.5'):
        sys.exit('版本不匹配，未修改：' + image)
    cfg = json.loads(sp.check_output(COMPOSE + ['config', '--format', 'json']))
    core = cfg['services']['core']
    if core['image'] != image or core.get('container_name') != 'harbor-core':
        sys.exit('Compose 与运行中的 core 不匹配')
    if sql('SELECT count(*) FROM harbor_user WHERE ' + WHERE + ';') != '1':
        sys.exit('没有唯一有效的 admin 记录')
    print('版本和管理员记录检查通过。')
    if '--reset' not in sys.argv:
        print('只读检查结束。需要恢复时加 --reset。')
        return
    pwd = getpass.getpass('输入希望用于 admin 的密码（不回显）：')
    if len(pwd) < 12 or len(pwd) > 64 or not all(re.search(p, pwd) for p in ['[A-Z]', '[a-z]', '[0-9]']):
        sys.exit('本工具要求 12 至 64 个字符，含大小写字母和数字。未修改。')
    if pwd != getpass.getpass('再次输入：'):
        sys.exit('两次输入不同，未修改。')
    result = login(pwd)
    if result == 'ok':
        print('该密码已能登录，无需恢复。')
        return
    if result != 'failed':
        sys.exit('本机 Harbor API 未返回明确的 401，先排查 HTTPS 或服务状态。未修改。')
    backup = Path(tempfile.mkdtemp(prefix='admin-recovery-', dir='/opt/cicd'))
    # PostgreSQL quotes the old values, including NULL, for exact restoration.
    expr = " || ',' || ".join('quote_nullable(' + k + ')' for k in FIELDS.split(','))
    old = sql('SELECT ' + expr + ' FROM harbor_user WHERE ' + WHERE + ';')
    if not old:
        sys.exit('备份失败，未修改。')
    restore = 'UPDATE harbor_user SET (' + FIELDS + ')=(' + old + ') WHERE ' + WHERE + ';\n'
    (backup/'restore.sql').write_text(restore)
    print('原认证字段已备份到', backup/'restore.sql')
    override = backup/'override.json'
    override.write_text(json.dumps({'services':{'core':{'environment':{
        'HARBOR_ADMIN_PASSWORD':'${RECOVERY_PASS:?required}'}}}}))
    start = ['up', '-d', '--no-deps', '--pull', 'never', '--force-recreate', 'core']
    env = dict(os.environ, RECOVERY_PASS=pwd)
    cmd = COMPOSE + ['-f', str(override)]
    sp.run(cmd + ['config','-q'], env=env, check=True)
    changed = False
    try:
        sp.run(COMPOSE + ['stop','core'], check=True)
        changed = True
        if sql("UPDATE harbor_user SET salt='' WHERE " + WHERE + ' RETURNING user_id;') != '1':
            raise RuntimeError('管理员记录没有更新')
        sp.run(cmd + start, env=env, check=True)
        for _ in range(45):
            time.sleep(2)
            if sql("SELECT count(*) FROM harbor_user WHERE " + WHERE + " AND salt<>'';") == '1':
                break
        else:
            raise RuntimeError('Harbor 未完成密码初始化')
        # Remove temporary password override before testing normal service.
        sp.run(COMPOSE + start, check=True)
        for _ in range(45):
            time.sleep(2)
            result = login(pwd)
            if result == 'ok':
                print('已通过 Harbor API 验证，请使用 admin 和刚输入的密码登录。')
                return
            if result == 'failed':
                break
        raise RuntimeError('登录验证未通过')
    except BaseException:
        if changed:
            print('恢复失败，正在回滚。若回滚也失败，请保留备份并检查 core 日志。')
            sp.run(COMPOSE + ['stop','core'], check=True)
            sql(restore)
        sp.run(COMPOSE + start, check=True)
        raise


if __name__ == '__main__':
    recovery()
