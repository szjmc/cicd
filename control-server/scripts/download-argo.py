import urllib.request as u,json,hashlib,concurrent.futures as cf,pathlib,time,tarfile,io,gzip,threading
from pathlib import Path
root=Path(__file__).resolve().parents[2]
cache=root/'.runtime/argo'
cache.mkdir(parents=True,exist_ok=True)
refs=['ghcr.io/dexidp/dex:v2.46.0','public.ecr.aws/docker/library/redis:8.10.1-alpine','quay.io/argoproj/argocd:v3.6.6']
accept=', '.join(['application/vnd.oci.image.index.v1+json','application/vnd.docker.distribution.manifest.list.v2+json','application/vnd.oci.image.manifest.v1+json','application/vnd.docker.distribution.manifest.v2+json'])
tokens={}
def get(repo,path,byte_range=None):
 host=repo.split('/')[0]
 for attempt in range(6):
  try:
   req=u.Request('https://'+host+'/v2/'+repo.split('/',1)[1]+'/'+path,headers={'Accept':accept if path.startswith('manifests') else '*/*'})
   if host!='quay.io':
    if time.time()-tokens.get(host,(0,''))[0]>180:
     url='https://ghcr.io/token?service=ghcr.io&scope=repository:dexidp/dex:pull' if host=='ghcr.io' else 'https://public.ecr.aws/token/?service=public.ecr.aws&scope=repository:docker/library/redis:pull'
     tokens[host]=(time.time(),json.load(u.urlopen(url,timeout=35))['token'])
    req.add_unredirected_header('Authorization','Bearer '+tokens[host][1])
   if byte_range:req.add_header('Range','bytes=%d-%d'%byte_range)
   with u.urlopen(req,timeout=65) as r:
    if byte_range and r.status==206:
     assert r.headers['Content-Range'].startswith('bytes %d-%d/'%byte_range)
    data=r.read()
    if byte_range and r.status==200:data=data[byte_range[0]:byte_range[1]+1]
    if byte_range:assert len(data)==byte_range[1]-byte_range[0]+1
    return data
  except Exception as ex:
   print(host,path[-9:],type(ex).__name__,getattr(ex,'code',''),flush=True)
   if getattr(ex,'code',0)==401:tokens.pop(host,None)
   if attempt==5:raise
   time.sleep(2)
def sha(b):return 'sha256:'+hashlib.sha256(b).hexdigest()
def manifest(ref):
 repo,tag=ref.split(':')
 f=cache/(repo.split('/')[-1]+'.json')
 if not f.exists():
  raw=get(repo,'manifests/'+tag)
  m=json.loads(raw)
  if 'manifests' in m:
   d=next(x['digest'] for x in m['manifests'] if x['platform']['os']=='linux' and x['platform']['architecture']=='amd64')
   raw=get(repo,'manifests/'+d)
   if sha(raw)!=d:raise ValueError('digest')
  f.write_bytes(raw)
 m=json.loads(f.read_bytes())
 print(ref,len(m['layers']),sum(l['size'] for l in m['layers']),flush=True)
 return m
step=2**21
def piece(args):
 repo,d,n,a=args
 path=cache/(d[7:]+'.'+str(a))
 size=min(step,n-a)
 if not path.exists() or path.stat().st_size!=size:
  b=get(repo,'blobs/'+d,(a,a+size-1) if n>step else None)
  if len(b)!=size:raise ValueError('size')
  path.write_bytes(b)
  print(repo,a,len(b),flush=True)
def blob(d):
 b=b''.join((cache/(d['digest'][7:]+'.'+str(a))).read_bytes() for a in range(0,d['size'],step))
 if sha(b)!=d['digest']:raise ValueError(d)
 return b
def run():
 work={}
 with cf.ThreadPoolExecutor(14) as pool:
  futures={pool.submit(manifest,ref):ref for ref in refs}
  tasks=[]
  for fut in cf.as_completed(futures):
   ref=futures[fut]
   try:m=fut.result()
   except Exception as e:print('manifest failed',ref,type(e).__name__);continue
   work[ref]=m
   for d in [m['config']]+m['layers']:
    for a in range(0,d['size'],step):tasks.append(pool.submit(piece,(ref.split(':')[0],d['digest'],d['size'],a)))
  for t in cf.as_completed(tasks):t.result()
 if len(work)!=3:raise ValueError('missing manifest')
 p=root/'control-server/vendor/argo-images.tar'
 tmp=cache/'argo.tar'
 with tarfile.open(tmp,'w') as t:
  seen=set()
  def add(name,b):
   if name in seen:return
   seen.add(name);h=tarfile.TarInfo(name);h.size=len(b);t.addfile(h,io.BytesIO(b))
  entries=[]
  for ref,m in work.items():
   c=blob(m['config']);meta=json.loads(c)
   assert meta['architecture']=='amd64' and meta['os']=='linux'
   cfg=m['config']['digest'][7:]+'.json';add(cfg,c)
   names=[]
   for i,d in enumerate(m['layers']):
    b=blob(d)
    assert sha(gzip.decompress(b))==meta['rootfs']['diff_ids'][i]
    name=d['digest'][7:]+'/layer.tar.gz';add(name,b);names.append(name)
   entries.append(dict(Config=cfg,RepoTags=[ref],Layers=names))
  add('manifest.json',json.dumps(entries).encode())
 tmp.replace(p)
 p.with_suffix('.tar.sha256').write_text(sha(p.read_bytes())[7:]+'  argo-images.tar\n',newline='\n')
 print('Verified',p)
if __name__=='__main__':run()
