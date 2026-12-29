"""Geopolitical Empire online: serves the game from public/ and a tiny room API.
Run locally: python server.py [port] (this computer only). On a host that sets PORT it listens for everyone.
No accounts, nothing written to disk: rooms live in memory and are lost on restart."""
import gzip,hashlib,json,mimetypes,os,re,secrets,sys,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
ROOMS={};LOCK=threading.Lock();TTL=6*3600
class Err(Exception):pass
def room(d):
    r=ROOMS.get(str(d.get('code')))
    if not r: raise Err('noroom')
    k=next((i for i,p in enumerate(r['p']) if secrets.compare_digest(p['t'],str(d.get('token','')))),None)
    if k is None: raise Err('token')
    r['at']=r['p'][k]['seen']=time.time()
    return r,k
def country(d):
    c=str(d.get('c',''))
    if not re.fullmatch('[A-Z]{2}',c): raise Err('country')
    return c
MAXP=5
def player(c): return {'t':secrets.token_urlsafe(16),'c':c,'seen':time.time(),'gone':False}
def api(path,d):
    now=time.time()
    for k in [k for k,r in ROOMS.items() if now-r['at']>TTL]: del ROOMS[k]
    if path=='create':
        if len(ROOMS)>=500: raise Err('busy')
        c=country(d)
        while (code:=f'{secrets.randbelow(900000)+100000}') in ROOMS: pass
        p=player(c);ROOMS[code]={'p':[p],'rw':bool(d.get('rw')),'turns':{},'on':False,'at':now}
        return {'code':code,'token':p['t']}
    if path=='join':
        r=ROOMS.get(str(d.get('code')));c=country(d)
        if not r: raise Err('noroom')
        if r['on']: raise Err('started')
        if len(r['p'])>=MAXP: raise Err('full')
        if any(p['c']==c for p in r['p']): raise Err('same')
        p=player(c);r['p'].append(p);r['at']=now
        return {'code':str(d['code']),'token':p['t']}
    r,k=room(d);P=r['p']
    if path=='leave':
        if r['on']: P[k]['gone']=True
        elif k==0: del ROOMS[str(d['code'])]
        else: P.pop(k)
        return {}
    if path=='start' and k==0 and len(P)>1: r['on']=True
    if path in('turn','skip') and r['on']:
        m=int(d['m']);T=r['turns'].setdefault(m,{'at':now})
        if path=='turn': T.setdefault(k,d.get('data'));P[k]['gone']=False
        elif k in T:
            for i,p in enumerate(P):
                if i not in T and late(p,T,now): T[i]=None
        for q in [q for q in r['turns'] if q<m-3]: del r['turns'][q]
    out={'me':k,'on':r['on'],'rw':r['rw']};T={}
    if r['on'] and 'm' in d:
        m=int(d['m']);T=r['turns'].get(m,{})
        done=(m+1) in r['turns'] or all(i in T or p['gone'] for i,p in enumerate(P))
        if k in T and done: out['go']=[T.get(i) for i in range(len(P))]
        out['skip']=k in T and any(i not in T and not p['gone'] and late(p,T,now) for i,p in enumerate(P))
    out['players']=[{'c':p['c'],'gone':p['gone'],'ready':i in T,'away':now-p['seen']>70} for i,p in enumerate(P)]
    return out
def late(p,T,now): return now-p['seen']>70 or now-T['at']>90
class S(ThreadingHTTPServer): request_queue_size=128;daemon_threads=True
FILES={}
def load():
    root=Path(__file__).parent/'public'
    for f in root.rglob('*'):
        if not f.is_file(): continue
        b=f.read_bytes();t=mimetypes.guess_type(f.name)[0] or 'application/octet-stream'
        if f.suffix=='.js': t='text/javascript'
        if f.suffix=='.webmanifest': t='application/manifest+json'
        if t.startswith('text/') or 'json' in t: t+='; charset=utf-8'
        FILES['/'+f.relative_to(root).as_posix()]=(t,b,gzip.compress(b,9) if f.suffix!='.png' else None,'"'+hashlib.sha256(b).hexdigest()[:16]+'"')
    FILES['/']=FILES['/index.html']
class H(BaseHTTPRequestHandler):
    timeout=30
    def do_HEAD(s): s.do_GET()
    def do_GET(s):
        f=FILES.get(s.path.split('?')[0])
        if not f: s.send_error(404);return
        t,b,z,tag=f;gz=bool(z) and 'gzip' in s.headers.get('Accept-Encoding','')
        same=tag in s.headers.get('If-None-Match','')
        s.send_response(304 if same else 200);s.send_header('ETag',tag);s.send_header('Cache-Control','no-cache');s.send_header('Vary','Accept-Encoding')
        if not same:
            if gz: b=z;s.send_header('Content-Encoding','gzip')
            s.send_header('Content-Type',t);s.send_header('Content-Length',str(len(b)))
        s.end_headers()
        if not same and s.command=='GET': s.wfile.write(b)
    def do_POST(s):
        try:
            n=int(s.headers.get('Content-Length') or 0)
            if not s.path.startswith('/api/') or not 0<n<=300000: raise Err('bad')
            d=json.loads(s.rfile.read(n))
            with LOCK: b,c=api(s.path[5:],d),200
        except Err as e: b,c={'err':str(e)},400
        except (ValueError,KeyError,TypeError,AttributeError): b,c={'err':'bad'},400
        b=json.dumps(b).encode();s.send_response(c);s.send_header('Content-Type','application/json');s.send_header('Cache-Control','no-store');s.send_header('Content-Length',str(len(b)));s.end_headers();s.wfile.write(b)
    def log_message(s,*a): pass
if __name__=='__main__':
    port=int(sys.argv[1]) if len(sys.argv)>1 else 8790
    host='127.0.0.1'
    if os.environ.get('PORT'): host,port='0.0.0.0',int(os.environ['PORT'])
    load();print('listening on %s:%d'%(host,port),flush=True)
    S((host,port),H).serve_forever()
