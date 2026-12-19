import argparse, base64, getpass, json, os, re, secrets, shutil, socket, subprocess as sp, sys, time
from pathlib import Path
from urllib import request, parse, error

BASE = Path(__file__).resolve().parent
ROOT = Path(r'D:\CICD')
K = ['kubectl','--context','k3d-workload','-n','demo']
HOST = '8.138.91.45'
JOB = '/job/hub-main'
SRC = 'https://gitee.com/San_gitee/cicd-app.git'
OPS = 'https://gitee.com/San_gitee/cicd-gitops.git'
http = request.build_opener(request.ProxyHandler({}))
def require(ok, message):
    if not ok: raise RuntimeError(message)

def run(*args, data=None, private=False):
    result=sp.run(args,input=data,stdout=sp.PIPE,stderr=sp.PIPE,encoding='utf8',errors='replace',timeout=120)
    if result.returncode:
        raise RuntimeError('命令失败 '+str(args[0])+('，请检查权限与配置' if private else ' '+result.stderr[-400:]))
    return result.stdout.strip()

def k(*args, **kw): return run(*K,*args,**kw)
def obj(*args): return json.loads(k('get',*args,'-o','json'))
def wait_for(action, seconds, interval=5):
    deadline=time.monotonic()+seconds
    while True:
        value=action()
        if value: return value
        require(time.monotonic()<deadline,'等待超时，请先核对远端状态，勿重复触发。')
        time.sleep(interval)

def envfile(path):
    result={}
    if path.exists():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            if not line.strip() or line.lstrip().startswith('#'): continue
            key,sep,value=line.partition('=')
            require(sep and re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',key) and key not in result,'环境文件格式或重复键错误 '+path.name)
            result[key]=value
    return result

def secret(name):
    raw=k('get','secret',name,'--ignore-not-found','-o','json',private=True)
    if not raw: return {}
    return {a:base64.b64decode(b).decode() for a,b in json.loads(raw)['data'].items()}

def valid(s):
    return bool(s and not re.search('REPLACE|CHANGE_ME|替换为|请填写|你的cpolar',s,re.I))

def configure():
    target=ROOT/'hub.env'
    old=secret('hub-env')
    local=envfile(target)
    dep=envfile(ROOT/'laptop/infra/local/.env')
    cfg=envfile(BASE/'hub.env.example')
    cfg.update(old)
    cfg.update(local)
    def need(key):
        for v in (dep.get(key),''):
            if valid(v): return v
        val=getpass.getpass('输入 '+key+'（隐藏）: ')
        require(valid(val),'必填项为空 '+key)
        return val
    for key in cfg:
        if not valid(cfg[key]) and valid(old.get(key)): cfg[key]=old[key]
    if not valid(cfg.get('DATABASE_URL')):
        cfg['DATABASE_URL']='postgresql+psycopg2://app:'+parse.quote(need('POSTGRES_PASSWORD'),safe='')+'@postgres:5432/app'
    if not valid(cfg.get('REDIS_URL')):
        cfg['REDIS_URL']='redis://:'+parse.quote(need('REDIS_PASSWORD'),safe='')+'@redis:6379/0'
    for key in ('MINIO_ACCESS_KEY','MINIO_SECRET_KEY'):
        if not valid(cfg.get(key)): cfg[key]=need(key)
    if not valid(cfg.get('SECRET_KEY')): cfg['SECRET_KEY']=secrets.token_hex(32)
    require(not cfg.get('BUSINESS_DATABASE_URL') and not cfg.get('ANALYTICS_DATABASE_URL'),'双库模式需要独立备份，停止。')
    require(all('\n' not in x and '\r' not in x for x in cfg.values()),'不支持多行配置')
    require(not old or old.get('SECRET_KEY')==cfg['SECRET_KEY'],'已有 SECRET_KEY 与文件不一致，请先核对，避免意外轮换。')
    for key in ('MINIO_ENDPOINT','MILVUS_HOST','CORS_ORIGINS','LLM_PROVIDER'):
        if not valid(cfg.get(key)):
            cfg[key]=input('请输入 '+key+': ').strip()
            require(valid(cfg[key]),'无效配置 '+key)
    if cfg['LLM_PROVIDER']!='mock' and not valid(cfg.get('LLM_API_KEY')): cfg['LLM_API_KEY']=need('LLM_API_KEY')
    if 'https://' not in cfg['CORS_ORIGINS']:
        origin=input('cpolar 业务 HTTPS 域名（留空仅验证本机）: ').strip()
        if origin:
            origin=origin.removeprefix('https://').rstrip('/')
            require(re.fullmatch('[A-Za-z0-9.-]+',origin),'请填写业务域名')
            cfg['CORS_ORIGINS']+=',https://'+origin
    if local!=cfg:
        if target.exists():
            shutil.copyfile(target,ROOT/('hub.env.'+time.strftime('%Y%m%d-%H%M%S')+'.bak'))
        temp=target.with_suffix('.tmp-'+secrets.token_hex(4))
        temp.write_text(''.join(f'{a}={b}\n' for a,b in cfg.items()),encoding='utf8')
        temp.replace(target)
    return cfg,old

def preflight():
    for exe in ('docker','kubectl','powershell.exe','ssh'):
        require(shutil.which(exe),'找不到 '+exe)
    run('docker','version','--format','{{.Server.Version}}')
    node=obj('node','k3d-workload-server-0')
    require(any(c['type']=='Ready' and c['status']=='True' for c in node['status']['conditions']),'目标节点未就绪')
    for name in ('postgres','redis','milvus','minio'):
        obj('service',name)
        slices=obj('endpointslices','-l','kubernetes.io/service-name='+name)['items']
        addresses=[ip for s in slices for e in s.get('endpoints',[]) if e.get('conditions',{}).get('ready') is not False for ip in e['addresses']]
        require(addresses,'缺少可用服务端点 '+name)
        print(name,addresses)
        if name=='postgres':
            ids=run('docker','ps','--filter','label=com.docker.compose.project=cicd-local','--filter','label=com.docker.compose.service=postgres','--filter','network=cicd-deps','-q').split()
            require(len(ids)==1,'无法唯一确定 cicd-local PostgreSQL，停止以免备份错库。')
            net=json.loads(run('docker','inspect','--format','{{json .NetworkSettings.Networks}}',ids[0]))
            require(addresses==[net['cicd-deps']['IPAddress']],'PostgreSQL 端点和容器地址不一致，请刷新 Dependencies。')
    require(k('get','secret','harbor-pull','-o','jsonpath={.type}')=='kubernetes.io/dockerconfigjson','请先运行 local.ps1 -Action PullSecret')
    active=obj('jobs','-l','app=hub-migration')['items']
    require(not any(j.get('status',{}).get('active') for j in active),'有迁移正在执行')
    print('环境检查通过。hub.env 存在：',(ROOT/'hub.env').exists())

def backup():
    result=sp.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(BASE/'backup-postgres.ps1'),'-Root',str(ROOT)])
    require(result.returncode==0,'备份失败，未运行迁移。')

def migrate(cfg, image):
    # Use the validated configuration directly for the migration via hub-env.
    doc={'apiVersion':'v1','kind':'Secret','metadata':{'name':'hub-env','namespace':'demo'},'type':'Opaque','data':{a:base64.b64encode(b.encode()).decode() for a,b in cfg.items()}}
    if secret('hub-env')!=cfg:
        if k('get','secret','hub-env','--ignore-not-found','-o','name'):
            current=obj('secret','hub-env')
            current['data']=doc['data']
            current['metadata'].get('annotations',{}).pop('kubectl.kubernetes.io/last-applied-configuration',None)
            current['metadata'].pop('managedFields',None)
            k('replace','-f','-',data=json.dumps(current),private=True)
        else:
            k('create','-f','-',data=json.dumps(doc),private=True)
    job=json.loads((BASE/'migration.json').read_text())
    job['spec']['template']['spec']['containers'][0]['image']=image
    job['spec']['activeDeadlineSeconds']=1200
    name=k('create','-f','-','-o','name',data=json.dumps(job))
    print('迁移任务',name)
    def done():
        status=obj(name).get('status',{})
        require(not status.get('failed') and not any(c.get('type')=='Failed' and c.get('status')=='True' for c in status.get('conditions',[])), '迁移失败，请检查 kubectl --context k3d-workload -n demo logs '+name)
        return any(c['type']=='Complete' and c['status']=='True' for c in status.get('conditions',[]))
    wait_for(done,1250)
import xml.etree.ElementTree as ET

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args): return None

class Jenkins:
    def __init__(self,port):
        self.url='http://127.0.0.1:'+str(port)
        self.client=request.build_opener(request.ProxyHandler({}),NoRedirect())
        try:
            with self.client.open(self.url+'/login',timeout=8) as response:
                print('Jenkins 版本:',response.headers.get('X-Jenkins','未知'),'实例标识:',response.headers.get('X-Jenkins-Session','未知'))
                page=response.read(200000)
                require(response.headers.get('X-Jenkins') or b'jenkins' in page.lower(),f'{port} 未识别为 Jenkins，请先核对 SSH 隧道。')
        except error.HTTPError as exc:
            require(exc.headers.get('X-Jenkins'),f'无法确认 {port} 为 Jenkins，请检查隧道或反向代理。')
        except error.URLError:
            raise RuntimeError(f'无法连接 127.0.0.1:{port}，请先建立并保持 Jenkins SSH 隧道。')
        print('已识别 Jenkins。请在已登录的浏览器打开 '+self.url+'/whoAmI/api/json 核对 name。')
        user=input('Jenkins 用户 ID（name 字段）[admin]: ').strip() or 'admin'
        if input('只复制 Token 原值后按回车读取剪贴板，手动输入请键入 m: ').strip().lower()=='m':
            token=getpass.getpass('Jenkins API Token: ').strip()
        else:
            token=run('powershell.exe','-NoProfile','-Command','[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw',private=True).strip()
            require(re.fullmatch('[0-9A-Fa-f]{32,34}',token),'剪贴板不是常见的 Jenkins Token 格式，未发送。请仅复制令牌值，其他格式请用 m 输入。')
        print('读取字符数:',len(token),'（不会显示令牌）')
        require(token,'必须提供 Jenkins API Token')
        self.auth='Basic '+base64.b64encode((user+':'+token).encode()).decode()
        try:
            identity=self.get('/whoAmI/api/json')
        except error.HTTPError as e:
            if e.code==401: raise RuntimeError('Jenkins 身份验证 401。请核对 name 和该账号生成的 API Token 原值。不要填写网页登录密码或令牌名称。') from None
            if e.code==403: raise RuntimeError('Jenkins 身份接口返回 403，请检查账号读取权限和代理配置。') from None
            raise
        require(identity.get('authenticated') and identity.get('name')==user,'身份未通过或用户 ID 与 Jenkins 返回值不符。')
        print('Jenkins 身份验证成功：',user)
    def call(self,path,body=None,xml=False):
        require(path.startswith('/'),'无效 Jenkins 路径')
        headers={'Authorization':self.auth,'Content-Type':'application/xml' if xml else 'application/x-www-form-urlencoded'}
        req=request.Request(self.url+path,data=body,headers=headers)
        try:
            with self.client.open(req,timeout=40) as r: return r.read().decode('utf8','replace'),r.headers
        except error.HTTPError as e:
            if e.code in (302,303) and path.endswith('/proceedEmpty') and 'login' not in e.headers.get('Location',''): return '',e.headers
            raise
    def get(self,path): return json.loads(self.call(path)[0])
    def setup(self):
        require(self.get('/whoAmI/api/json').get('authenticated'),'Jenkins 登录失败')
        try: xml=self.call(JOB+'/config.xml')[0]
        except error.HTTPError as exc:
            if exc.code!=404: raise
            xml=(BASE/'hub-main.xml').read_text(encoding='utf8')
            self.call('/createItem?name=hub-main',xml.encode(),True)
            print('已创建 hub-main')
        tree=ET.fromstring(xml)
        require(tree.findtext('.//scriptPath')=='release/Jenkinsfile.hub' and tree.findtext('.//url')==SRC and tree.findtext('.//branches/*/name') in ('*/main','main','refs/heads/main'),'现有 hub-main 的源码、分支或脚本路径不一致，未覆盖')
        info=self.get(JOB+'/api/json?tree=buildable,inQueue,builds[number,building]{0,10}')
        require(info['buildable'] and not info['inQueue'],'任务禁用或已排队，请先核对 Jenkins')
        running=[b['number'] for b in info['builds'] if b['building']]
        if running:
            require(len(running)==1,'多个构建运行中')
            return running[0]
        params={'HARBOR':HOST,'GITOPS_URL':OPS}
        path='/buildWithParameters' if tree.find('.//hudson.model.ParametersDefinitionProperty') is not None else '/build'
        _,headers=self.call(JOB+path,parse.urlencode(params).encode())
        queue=parse.urlsplit(headers.get('Location','')).path.rstrip('/')
        require(re.fullmatch('/queue/item/[0-9]+',queue),'未取得 Jenkins 队列编号，请检查任务是否已启动')
        def queued():
            q=self.get(queue+'/api/json')
            require(not q.get('cancelled'),'队列已取消')
            return q.get('executable',{}).get('number')
        return wait_for(queued,900)
    def images(self,path):
        cursor=0
        logs=''
        def poll():
            nonlocal cursor,logs
            chunk,headers=self.call(path+'/logText/progressiveText?start='+str(cursor))
            cursor=int(headers.get('X-Text-Size',cursor+len(chunk.encode())))
            logs=(logs+chunk)[-2000000:]
            require(self.get(path+'/api/json?tree=building,result')['building'],'构建已结束，未检测到批准点，请查看 Jenkins 控制台')
            if 'Approve after migration' not in logs or not ('Input requested' in logs or 'Confirm backup, migration and release readiness' in logs): return
            refs=[]
            for part in ('backend','frontend'):
                hits=re.findall(r'(?m)^8\.138\.91\.45/demo/hub-'+part+r':[a-f0-9]{40}@sha256:[a-f0-9]{64}\s*$',logs)
                require(hits,'未识别完整镜像引用 '+part)
                refs.append(hits[-1].strip())
            sha=refs[0].split(':')[1].split('@')[0]
            require(sha in refs[1],'镜像版本不一致')
            return refs
        return wait_for(poll,5700,8)
    def approve(self,path):
        # Only approve this exact build and the one expected prompt.
        try:
            items=self.get(path+'/wfapi/pendingInputActions')
            matched=[x for x in items if x.get('message')=='Confirm backup, migration and release readiness']
            require(len(matched)==1,'无法唯一确认 Jenkins 审批项')
            ident=matched[0]['id']
            require(re.fullmatch('[a-zA-Z0-9_-]+',ident),'审批编号无效')
            self.call(path+'/input/'+ident+'/proceedEmpty',b'')
        except (error.HTTPError,RuntimeError,KeyError) as exc:
            print('审批接口不可用，请在 Jenkins 当前构建中点击 Proceed。',type(exc).__name__)
        def finished():
            r=self.get(path+'/api/json?tree=building,result')
            if r['building']: return False
            require(r['result']=='SUCCESS','GitOps 更新未成功，请检查 Jenkins 记录')
            return True
        wait_for(finished,1200)

def verify(refs,changed):
    for name,ref in zip(('hub-api','hub-worker','hub-web'),[refs[0],refs[0],refs[1]]):
        def ready():
            raw=k('get','deployment',name,'--ignore-not-found','-o','json')
            if not raw:return False
            d=json.loads(raw)
            s=d.get('status',{})
            return (d['spec']['template']['spec']['containers'][0]['image']==ref and
                    s.get('observedGeneration',0)>=d['metadata']['generation'] and
                    s.get('updatedReplicas',0)==s.get('availableReplicas',0)==s.get('replicas',0)==d['spec'].get('replicas',1)>0)
        print('等待目标版本就绪',name)
        wait_for(ready,600,8)
        if changed and name!='hub-web':
            k('rollout','restart','deployment/'+name)
            wait_for(ready,300)
    wait_for(lambda:obj('service','demo')['spec']['selector'].get('app')=='hub-web',300)
    def health():
        try:
            for endpoint in ('ready','health'):
                with http.open('http://127.0.0.1:18080/api/v1/'+endpoint,timeout=10) as response:
                    data=json.load(response)['data']
                    if not data.get('database'):return False
                    if endpoint=='health' and data.get('redis_backend')!='redis':return False
            return True
        except (OSError,ValueError,KeyError,TypeError): return False
    wait_for(health,120)
    print('目标版本、数据库和 Redis 检查通过。请打开 http://127.0.0.1:18080/ 验收业务。')

def choose_port():
    port=input('本地 SSH 转发端口 [19081]，原隧道填 18081: ').strip() or '19081'
    require(port in ('18081','19081'),'仅支持 18081 或 19081')
    return int(port)

def main():
    global ROOT
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--jenkins-test',action='store_true')
    args=parser.parse_args()
    if args.jenkins_test:
        Jenkins(choose_port())
        print('只读测试结束，未触发构建或部署。')
        return
    ROOT=args.root.resolve()
    preflight()
    if args.check:return
    ROOT.mkdir(exist_ok=True,parents=True)
    cfg,old=configure()
    print('业务配置已准备。LLM:',cfg.get('LLM_PROVIDER'))
    proc=None
    try:
        port=18081
        if input('已打开可信的 Jenkins 本地 SSH 隧道？[y/N] ').lower()=='y':
            port=choose_port()
        else:
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0))
                port=sock.getsockname()[1]
            print('正在连接 8 GB 构建机，请按 SSH 提示登录。')
            proc=sp.Popen(['ssh','-o','ExitOnForwardFailure=yes','-o','ServerAliveInterval=30','-N','-L',f'127.0.0.1:{port}:127.0.0.1:18080','root@'+HOST])
            def tunnel():
                require(proc.poll() is None,'SSH 隧道失败')
                with socket.socket() as sock:
                    sock.settimeout(0.5)
                    return sock.connect_ex(('127.0.0.1',port))==0
            wait_for(tunnel,120,1)
        print('Jenkins 地址 http://127.0.0.1:'+str(port))
        j=Jenkins(port)
        try:
            demo=j.get('/job/cicd-app-main/api/json?tree=buildable,inQueue,lastBuild[building]')
            require(not demo.get('buildable') and not demo.get('inQueue') and not (demo.get('lastBuild') or {}).get('building'),'请先停用旧任务 cicd-app-main 并等待旧构建结束')
        except error.HTTPError as e:
            if e.code!=404: raise
        number=j.setup()
        path=JOB+'/'+str(number)
        print('正在等待构建',j.url+path+'/console')
        refs=j.images(path)
        print('本次后端与前端镜像',*refs,sep='\n')
        backup()
        require(input('请确认备份、目标库和上方版本。输入 DEPLOY 将执行数据库升级并替换 demo 页面：').strip()=='DEPLOY','已停止，Jenkins 构建仍在等待审批。')
        require(secret('hub-env')==old,'集群配置在构建期间已变化，请重新核对。')
        require(j.get(path+'/api/json?tree=building')['building'],'构建已结束，停止迁移')
        migrate(cfg,refs[0])
        print('迁移完成，正在放行本次构建。')
        j.approve(path)
        print('GitOps 已更新，正在等待 Argo CD 同步至目标笔记本。')
        verify(refs,old!=cfg)
        ctl=ROOT/'laptop/config/local.ps1'
        match=re.search(r'''(?m)^\$ControlHost\s*=\s*['"]([a-zA-Z0-9.-]+)['"]''',ctl.read_text(encoding='utf-8-sig')) if ctl.exists() else None
        host=match[1] if match else input('控制机公网 IP（回车跳过 Argo 状态复核）: ').strip()
        if host:
            require(re.fullmatch('[a-zA-Z0-9.-]+',host),'控制机地址无效')
            result=sp.check_output(['ssh','root@'+host,'cicd-kubectl -n argocd get application demo -o json'],timeout=120)
            status=json.loads(result)['status']
            print('Argo CD:',status['sync']['status'],status['health']['status'],status['sync'].get('revision'))
            require(status['sync']['status']=='Synced' and status['health']['status']=='Healthy','本地版本已更新，请稍后复核 Argo CD 状态')
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)

if __name__=='__main__':
    try: main()
    except (Exception,KeyboardInterrupt) as exc:
        print('未完成：',str(exc) if isinstance(exc,(RuntimeError,error.HTTPError)) else type(exc).__name__)
        print('请核对 Jenkins、迁移 Job 和当前版本。脚本不会回滚数据库或自动删除工作负载。')
        sys.exit(1)
