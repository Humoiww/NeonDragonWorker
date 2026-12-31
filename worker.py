import argparse, json, secrets, threading, time, webbrowser, sys
import subprocess
from urllib.parse import urlsplit,parse_qs
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from core import engine as e
from adapters import clients, catalog

TOKEN=secrets.token_hex(24)
PICKER=threading.Lock()


def pick_folder(image=False):
    if not PICKER.acquire(False): raise ValueError('已有目录选择窗口打开')
    try:
        script="""import tkinter as tk
from tkinter import filedialog
root=tk.Tk()
root.withdraw()
root.attributes('-topmost',True)
print(filedialog.askdirectory(parent=root,mustexist=True))
root.destroy()"""
        if image: script=script.replace("askdirectory(parent=root,mustexist=True)", "askopenfilename(parent=root,filetypes=[('Images','*.png *.jpg *.jpeg *.webp *.gif *.bmp')])")
        result=subprocess.run([sys.executable,'-I','-X','utf8','-c',script],capture_output=True,timeout=180)
        if result.returncode: raise ValueError('无法打开目录选择器，请粘贴本机完整路径')
        path=result.stdout.decode('utf8').strip()
        return str(Path(path)) if path else ''
    except (OSError,subprocess.TimeoutExpired):
        raise ValueError('目录选择不可用或已超时，请直接粘贴路径')
    finally: PICKER.release()
WEB=e.ROOT/'web'
ASSETS={'/room.js':('room.js','text/javascript'),'/':('index.html','text/html'),'/style.css':('style.css','text/css'),'/app.js':('app.js','text/javascript')}

def public_job(job):
    if job:
        job.update(phase=job['state'],state=e.public(job))
        for field in ('conversation','thread_id','desktop_snapshot'): job.pop(field,None)
    return job


def snapshot():
    job=e.read(limit=20)
    if job:
        job['activity']=clients.activity(job['ticket'])
        job['duration']=int(job['elapsed']+(max(0,time.time()-job['since']) if job['since'] else 0))
    return dict(job=public_job(job),history=e.history(),token=TOKEN)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def allowed(self):
        return self.headers.get('Host') in ('127.0.0.1:'+str(self.server.server_port),'localhost:'+str(self.server.server_port))
    def send(self,data,code=200,mime='application/json'):
        body=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime if mime.startswith('image/') else mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-cache' if mime.startswith('image/') else 'no-store')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; img-src 'self' data: blob:; object-src 'none'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if not self.allowed(): return self.send({},403)
        if urlsplit(self.path).path=='/project-media':
            q=parse_qs(urlsplit(self.path).query)
            try:
                key=q['job'][0]
                j=e.read(key,-1)
                if not j or not key: raise ValueError()
                path,mime=e.room.media(j,e.directory(j),q['path'][0])
                if 'info' in q: return self.send(dict(path=str(path)))
                return self.send(path.read_bytes(),200,mime)
            except (ValueError,OSError,KeyError,RuntimeError): return self.send({},404)
        if self.path in ASSETS:
            name,mime=ASSETS[self.path]
            return self.send((WEB/name).read_bytes(),200,mime)
        if self.path in ('/health','/health?refresh=1'): return self.send(clients.status('?' in self.path))
        if self.path in ('/catalog','/catalog?refresh=1'): return self.send(catalog.get('?' in self.path))
        if self.path=='/state': return self.send(snapshot())
        if urlsplit(self.path).path=='/desk':
            q=parse_qs(urlsplit(self.path).query)
            try: after=max(0,int(q.get('after',['0'])[0]))
            except ValueError: return self.send({},400)
            return self.send(dict(e.dashboard(q.get('job',[''])[0],min(after,2**63-1)),token=TOKEN))
        if self.path.startswith('/history/'): return self.send(public_job(e.read(self.path[9:])))
        self.send({},404)
    def do_POST(self):
        if not self.allowed() or self.headers.get('X-Worker')!=TOKEN or self.path not in ('/action-images','/pick-image','/discover-context','/action','/pick-folder','/validate-folder'):
            return self.send({},403)
        try:
            if self.path=='/pick-image': return self.send(dict(path=pick_folder(True)))
            if self.path=='/pick-folder': return self.send(dict(folder=pick_folder()))
            size=int(self.headers['Content-Length'])
            upload=self.path=='/action-images'
            if not 0<size<=(22*1024*1024 if upload else 64000): raise ValueError('请求长度错误')
            data=json.loads(self.rfile.read(size))
            images=()
            if upload:
                images=e.artifacts.pasted_images(data.pop('images'))
                if not images or data['action'] not in ('start','resume','steer','note') or len(json.dumps(data,ensure_ascii=False).encode())>64000:
                    raise ValueError('图片消息无效或文字过长')
            if self.path=='/discover-context': return self.send(e.room.discover(e.clean_folder(data['folder'])))
            if self.path=='/validate-folder':
                path=Path(e.clean_folder(data['folder']))
                if not path.is_absolute() or not path.is_dir(): raise ValueError('找不到目录，请检查完整路径')
                return self.send(dict(folder=str(path.resolve())))
            if data['action']=='delete':
                e.delete_stopped(data['id'])
                return self.send({'ok':True})
            if data['action']=='start':
                job=e.start(data['mode'],data['goal'],data['folder'],int(data.get('limit',0)),data.get('access','read-only'),data.get('settings'),data.get('room'),images=images)
                return self.send({'ok':True,'id':job['id']})
            else: e.control(data['id'],data['action'],data.get('text',''),data.get('ticket',''),int(data['limit']) if 'limit' in data else None,data.get('settings'),data.get('target','auto'),data.get('room'),images=images)
            self.send({'ok':True})
        except (KeyError,ValueError,TypeError,OSError,AttributeError) as ex:
            self.send({'error':str(ex)},400)

def execution_state(required):
    # Windows execution requests belong to the calling thread.
    if sys.platform!='win32': return True
    import ctypes
    flags=0x80000001 if required else 0x80000000
    return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))


def loop(stop=None):
    stop=stop or threading.Event()
    awake=False
    try:
        while not stop.wait(.45):
            try:
                job=e.read(limit=-1)
                required=bool(job and job['state'] in e.RUNNING)
                if required!=awake:
                    if execution_state(required): awake=required
                    else: print('Windows 防休眠请求失败，将重试',flush=True)
                if job and job['state']=='ready' and job.get('retry_at',0)<=time.time():
                    e.step(stop)
            except Exception as exc:
                print('调度异常',clients.clean(str(exc)),flush=True)
                stop.wait(2)
    finally:
        execution_state(False)


def serve(port,open_browser):
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    # Only one scheduler may own this data directory, even on different ports.
    e.DATA.mkdir(exist_ok=True)
    lock=(e.DATA/'worker.lock').open('a+b')
    if sys.platform=='win32':
        import msvcrt
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    else:
        import fcntl
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    e.change(e.recover)

    stop=threading.Event()
    scheduler=threading.Thread(target=loop,args=(stop,),daemon=True)
    scheduler.start()
    url='http://127.0.0.1:'+str(server.server_port)
    print(url,flush=True)
    if open_browser: webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        stop.set()
        with e.MUTEX:
            job=e.read(limit=-1)
            if job and job['state'] in e.RUNNING: e.control(job['id'],'interrupt')
        scheduler.join(timeout=5)
        server.server_close()

def bridge(ticket,wait):
    if ticket:
        job=e.read()
        if not job or job['state']!='waiting' or job['ticket']!=ticket:
            raise ValueError('票据已失效')
        answer=(e.DATA/(ticket+'.json')).read_text('utf-8-sig')
        e.control(job['id'],'reply',answer,ticket)
    initial=e.read(limit=-1)
    end=time.monotonic()+wait
    while True:
        j=e.read(limit=1)
        if not j or not initial or initial['id']!=j['id'] or j['mode']!='desktop':
            print('没有桌面协作任务'); return
        if j['state']=='waiting':
            print('任务 ID '+j['id'])
            print(e.request(j))
            print('请把 Markdown 回复写入（保留 .json 后缀）  '+str(e.DATA/(j['ticket']+'.json')))
            print('然后执行 .\\Bridge.bat '+j['ticket'])
            return
        if j['state'] not in ('ready','calling') or time.monotonic()>=end:
            print(j['state'], '仅重新运行 Bridge.bat，不要重复提交票据' if j['state'] in ('calling','ready') else j['log'][-1]['msg']); return
        time.sleep(1)

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser()
    parser.add_argument('command',nargs='?',choices=['serve','bridge','doctor'],default='serve')
    parser.add_argument('ticket',nargs='?')
    parser.add_argument('--wait',type=int,default=90)
    parser.add_argument('--port',type=int,default=clients.CFG['port'])
    parser.add_argument('--open',action='store_true')
    args=parser.parse_args()
    if args.command=='doctor': print(clients.status())
    elif args.command=='bridge': bridge(args.ticket,args.wait)
    else: serve(args.port,args.open)


