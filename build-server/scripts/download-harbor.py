import pathlib,concurrent.futures as cf,urllib.request as u,hashlib,time,threading
root=pathlib.Path(__file__).resolve().parents[1]
def download(url,p,n,sha,step=2097152):
 q=p.with_suffix(p.suffix+'.ranges')
 if p.exists() and hashlib.sha256(p.read_bytes()).hexdigest()==sha:return
 if not q.exists():
  with q.open('wb') as f:f.truncate(n)
 def piece(a):
  b=min(a+step,n)
  with q.open('rb') as f:
   f.seek(a)
   if f.read(b-a).strip(b'\0'):return
  data=b''
  for i in range(10):
   try:
    start=a+len(data)
    with u.urlopen(u.Request(url,headers={'Range':f'bytes={start}-{b-1}'}),timeout=65) as r:
     if r.headers.get('Content-Range')!=f'bytes {start}-{b-1}/{n}':raise ValueError('range unsupported')
     while len(data)<b-a:
      chunk=r.read(65536)
      if not chunk:break
      data+=chunk
    if len(data)==b-a:
     with q.open('r+b') as f:f.seek(a);f.write(data)
     print(p.name,a//step,flush=True)
     return
   except Exception as e:print(a,type(e).__name__,flush=True)
   time.sleep(2)
  raise RuntimeError(a)
 with cf.ThreadPoolExecutor(16) as pool:list(pool.map(piece,range(0,n,step)))
 if hashlib.sha256(q.read_bytes()).hexdigest()!=sha:raise ValueError('Checksum mismatch')
 q.rename(p)
 print('Verified',p,flush=True)
if __name__=='__main__':
 (root/'vendor').mkdir(exist_ok=True)
 name='harbor-offline-installer-v2.15.5.tgz'
 download('https://github.com/goharbor/harbor/releases/download/v2.15.5/'+name,root/'vendor'/name,783838458,'18f9d4c47ad603743591e814b6c32136532ba7670132a94f4d9661f0fe46882c')
