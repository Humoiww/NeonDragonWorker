import json, tempfile, threading, unittest, urllib.request, urllib.error, io
import sys, time, subprocess, socket
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
from core import engine as e
from adapters import clients as c
import worker
from adapters.catalog import low_weekly_quota as quota_check

ORDER='【本步单一目标】核对 A 与 B【保护红线】不覆盖【根因定位与施工要求】检查记录【必交验收证据】测试结果\n[DISPATCH]'

class TestWorker(unittest.TestCase):
    def setUp(self):
        # Never query a real account in a simulated turn.
        quota=patch.object(e.catalog,'low_weekly_quota',return_value=None)
        self.quota=quota.start()
        self.addCleanup(quota.stop)
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project=Path(self.tmp.name)/'project'
        self.project.mkdir()
        (Path(self.tmp.name)/'runtime').mkdir()
        self.p=patch.object(e,'DATA',Path(self.tmp.name)/'runtime')
        self.p.start()
        self.addCleanup(self.p.stop)
    def start(self,mode='desktop',n=2):
        return e.start(mode,'中文任务',str(self.project),n,options=dict(first=False,rules=[],continuous=False))['id']
    def reply(self,action='dispatch'):
        ticket=e.read()['ticket']
        (e.DATA/(ticket+'.json')).write_text(ORDER if action=='dispatch' else '[ASK_USER] 确认',encoding='utf8')
        with redirect_stdout(io.StringIO()): worker.bridge(ticket,0)
        return ticket
    def test_desktop(self):
        self.start(n=1)
        e.step()
        ticket=self.reply()
        with self.assertRaises(ValueError): worker.bridge(ticket,0)
        with patch.object(c,'ask',return_value=('报告','')): e.step()
        e.step()
        self.assertIn('报告',e.request(e.read()))
        self.reply('finish')
        self.assertEqual(e.read()['state'],'awaiting_user')
    def test_note_pause(self):
        key=self.start()
        e.step()
        t=e.read()['ticket']
        e.control(key,'note','修订')
        e.step()
        self.assertNotEqual(t,e.read()['ticket'])
        e.control(key,'pause')
        e.step()
        self.assertEqual(e.read()['state'],'paused')
        e.control(key,'resume')
        e.step()
        self.assertIn('修订',e.request(e.read()))
    def test_continuous(self):
        key=self.start(n=0)
        with patch.object(c,'ask',return_value=('报告','')):
            for _ in range(6):
                e.step()
                e.control(key,'reply',ORDER.replace('核对 A','核对 '+str(_)),e.read()['ticket'])
                e.step()
        self.assertEqual(e.read()['n'],6)
        self.assertEqual(e.read()['state'],'awaiting_user')
        e.control(key,'resume')
        e.control(key,'stop')
        e.step()
        self.assertEqual(e.read()['state'],'paused')
    def test_resume(self):
        key=self.start('demo',99)
        for state in e.RESUMABLE:
            e.change(lambda j:dict(j,state=state))
            e.control(key,'resume','补充'+state,limit=0)
            self.assertEqual(e.read()['state'],'ready')
        e.control(key,'stop')
        other=self.start('demo')
        e.control(other,'pause')
        e.control(key,'resume','旧任务')
        self.assertEqual(e.read()['id'],key)
        self.assertIn('补充failed',e.request(e.read()))
        self.assertIn('旧任务',e.request(e.read()))
    def test_restart(self):
        self.start()
        with self.assertRaises(ValueError): self.start()
        e.change(e.recover)
        e.step()
        self.assertEqual(e.read()['state'],'failed')
    def test_memory(self):
        long='长'*15000+'完整尾部'
        with patch.object(c,'binary',return_value='fake'),patch.object(c,'ask',
          side_effect=[('初检'+ORDER,'cid'),(long,''),('复查'+ORDER,'cid'),('回应','')]) as ask:
            key=self.start('cli',0)
            e.control(key,'note','要求一')
            for _ in range(4):e.step()
            self.assertEqual(ask.call_args_list[2].kwargs['conversation'],'cid')
            for text in ['初检',long,'复查','要求一']:
                self.assertIn(text,ask.call_args.args[1])
        folder=e.directory(e.read())
        self.assertIn(long,(folder/'transcript.md').read_text('utf8'))
        self.assertIn('完整尾部',(folder/'summary.md').read_text('utf8'))
        self.assertTrue(any(x['msg']==long for x in e.read()['log']))
    def test_flags(self):
        for access,mode in [('read-only','plan'),('workspace-write','auto')]:
            a,b=c.arguments('agy','a','x'*100000,e.DATA,access,'cid','f')
            self.assertLess(len(a[-1]),6000)
            self.assertEqual(a[a.index('--mode')+1],mode)
            for opt in ['--sandbox','--conversation','--add-dir','cid']:
                self.assertIn(opt,a)
            self.assertNotIn('--disable-slash-commands',a)
            a,b=c.arguments('codex','c','输入',e.DATA,access,'','f')
            self.assertEqual(a[a.index('-s')+1],access)
            self.assertIn('-o',a)
            self.assertEqual(a[-1],'-')
            self.assertEqual(b.decode(),'输入')
    def fake(self,code):
        for name,value in [('binary',lambda _:sys.executable),
                           ('arguments',lambda *a:([sys.executable,'-c',code,str(a[6]),a[5]],b''))]:
            p=patch.object(c,name,value)
            p.start()
            self.addCleanup(p.stop)
    def test_fallback(self):
        self.fake("""import sys
if sys.argv[-1]:
    print('resume invalid token=abc',file=sys.stderr)
    sys.exit(2)
print('noise ```json\\n{"response":"OK","conversation_id":"new"}\\n``` tail')""")
        self.start('cli')
        e.change(lambda j:dict(j,conversation='expired'))
        e.step()
        j=e.read()
        self.assertEqual(j['conversation'],'new')
        self.assertEqual(j['log'][-1]['msg'],'OK')
        self.assertIn('resume invalid',str(j))
        self.assertNotIn('token=abc',str(j))
    def test_markdown_and_final(self):
        self.fake("""import sys,pathlib
print('markdown {bad json')
pathlib.Path(sys.argv[1]).write_text('clean',encoding='utf8') if not sys.argv[2] else None""")
        self.start('cli')
        e.change(lambda j:dict(j,conversation='id'))
        e.step()
        self.assertIn('markdown',e.read()['log'][-1]['msg'])
        e.control(e.read()['id'],'resume','检查',target='executor')
        e.step()
        self.assertEqual('clean',e.read()['log'][-1]['msg'])
    def test_tree(self):
        child=f"import socket,time,pathlib;s=socket.socket();s.bind(('127.0.0.1',0));s.listen();pathlib.Path({str(e.DATA/'port')!r}).write_text(str(s.getsockname()[1]));time.sleep(30)"
        self.fake(f"import subprocess,sys,time;subprocess.Popen([sys.executable,'-c',{child!r}]);time.sleep(30)")
        key=self.start('cli',0)
        for action,state in [('interrupt','paused'),('stop','paused')]:
            f=e.DATA/'port'
            f.unlink(missing_ok=True)
            t=threading.Thread(target=e.step,daemon=True)
            t.start()
            try:
                for _ in range(150):
                    if f.exists() and f.stat().st_size:break
                    time.sleep(.03)
                port=int(f.read_text())
                with socket.create_connection(('127.0.0.1',port),timeout=.5): pass
                self.assertTrue(c.activity(e.read()['ticket'])['pid'])
            finally:
                start=time.monotonic()
                e.control(key,action)
                t.join(1.9)
            duration=time.monotonic()-start
            print('tree',action,round(duration,3),'s')
            self.assertLess(duration,1)
            self.assertFalse(t.is_alive())
            self.assertEqual(e.read()['state'],state)
            with self.assertRaises(OSError): socket.create_connection(('127.0.0.1',port),timeout=.2)
            e.control(key,'resume')
    def test_stop_retry(self):
        self.fake('import sys;sys.exit(4)')
        key=self.start('cli')
        t=threading.Thread(target=e.step)
        t.start()
        for _ in range(100):
            if '退避' in c.activity(e.read()['ticket'])['phase']: break
            time.sleep(.02)
        e.control(key,'stop')
        t.join(1)
        self.assertFalse(t.is_alive())
        self.assertEqual(e.read()['state'],'paused')
    def test_health(self):
        with patch.object(c,'CACHE',{}),patch.object(c,'login',return_value='已登录') as login:
            c.status()
            c.status()
            self.assertEqual(login.call_count,2)
            c.status(True)
            self.assertEqual(login.call_count,4)
    def test_login(self):
        with patch.object(c,'binary',return_value='fake'),patch.object(subprocess,'Popen') as launch:
            p=launch.return_value
            p.returncode=0
            p.communicate.return_value=(b'Authorized',b'')
            self.assertEqual(c.login('codex'),'已登录')
            self.assertEqual(launch.call_args.args[0],['fake','login','status'])
            p.communicate.return_value=(b'not logged in',b'')
            self.assertNotEqual(c.login('agy'),'已登录')
            self.assertEqual(launch.call_args.args[0],['fake','login','--status'])
    def test_soft_pause(self):
        key=self.start()
        e.step()
        self.reply()
        def reply(*args,**kwargs):
            e.control(key,'pause')
            return '保留本轮结果',''
        with patch.object(c,'ask',side_effect=reply): e.step()
        self.assertEqual(e.read()['state'],'paused')
        self.assertEqual(e.read()['log'][-1]['msg'],'保留本轮结果')
    def test_old_job(self):
        key=self.start()
        db=e.connect()
        old=dict(id=key,mode='desktop',state='held',role='agy',goal='旧目标',folder=str(e.DATA),
                 limit=4,n=1,ticket='',log=[dict(who='codex',msg='上次意见',at='old')])
        db.execute('UPDATE jobs SET body=?',(json.dumps(old),))
        db.close()
        e.control(key,'resume','追加',limit=0)
        self.assertIn('上次意见',e.request(e.read()))
        self.assertEqual(e.read()['access'],'read-only')
    def test_quoted_path_and_metadata(self):
        for quote in ("'",'"'):
            path=f'   {quote} {e.DATA} {quote}   '
            key=e.start('desktop','两个模型核对项目第一个阶段的实际进展和缺失证据并且提出建议',path)['id']
            e.step()
            snap=e.dashboard(key)
            self.assertEqual(snap['job']['folder'],str(e.DATA.resolve()))
            self.assertGreater(snap['job']['turn_since'],0)
            self.assertEqual(len(snap['cards'][0]['title']),25)
            self.assertTrue(snap['cards'][0]['title'].endswith('…'))
            self.assertTrue(snap['cards'][0]['updated'])
            after=snap['job']['log'][-1]['seq']
            self.assertFalse(e.dashboard(key,after)['job']['log'])
            e.control(key,'note','收到增量')
            self.assertEqual(e.dashboard(key,after)['job']['log'][0]['msg'],'收到增量')
            with self.assertRaises(ValueError): e.delete_stopped(key)
            e.control(key,'stop')
            safe=e.directory(e.read())/'my-notes.md'
            safe.write_text('keep')
            e.delete_stopped(key)
            self.assertTrue(safe.exists())
            self.assertFalse((safe.parent/'transcript.md').exists())
            self.assertIsNone(e.read(key))

    def test_inline_context(self):
        latest='A'*1500+'B'*90000+'阶段摘要'+'Z'*1996
        with patch.object(c,'binary',return_value='fake'),patch.object(c,'ask',
              side_effect=[('first'+ORDER,'cid'),(latest,''),('again','cid')]) as ask:
            key=self.start('cli',0)
            e.control(key,'note','第一条')
            e.step()
            self.assertIn('第一条',ask.call_args.args[1])
            e.step()
            e.control(key,'note','核对最后一张图')
            e.step()
            brief=ask.call_args.args[1]
            folder=e.directory(e.read())
            args,_=c.arguments('agy','test',brief,folder,'read-only','cid','f')
            short=args[args.index('-p')+1]
            for part in ('当前为第 2 轮',str(folder/'context.md'),str(folder/'transcript.md'),
                         '核对最后一张图',latest[:1500],latest[-2000:]):
                self.assertIn(part,short)
            self.assertNotIn('B'*100,short)
            self.assertNotIn('第一条',short)
            self.assertIn(latest,(folder/'context.md').read_text('utf8'))
            self.assertLess(len(short),6000)
            job=e.read()
            job['notes'].append('大量要求'*10000+'新增要求末尾')
            text=c.agy_brief(job,folder,'x'*4000)
            self.assertIn('x'*4000,text)
            self.assertIn('新增要求末尾',text)
            self.assertLess(len(text),6000)

    def test_resume_preserves_range(self):
        key=self.start('demo',5)
        e.change(lambda j:dict(j,state='done',n=5))
        e.control(key,'resume')
        self.assertEqual(e.read()['limit'],10)
        e.control(key,'stop')
        e.control(key,'resume',limit=0)
        self.assertEqual(e.read()['limit'],0)

    def test_http(self):
        http=worker.ThreadingHTTPServer(('127.0.0.1',0),worker.Handler)
        threading.Thread(target=http.serve_forever,daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        url='http://127.0.0.1:'+str(http.server_port)
        def get(path): return urllib.request.urlopen(url+path,timeout=4).read()
        self.assertIn(b'NeonDragonWorker',get('/'))
        self.assertNotIn('unsafe-inline',urllib.request.urlopen(url+'/').headers['Content-Security-Policy'])
        self.assertNotIn(b'innerHTML',get('/app.js'))
        snap=json.loads(get('/desk'))
        self.assertFalse(snap['cards'])
        def post(path,body):
            req=urllib.request.Request(url+path,json.dumps(body).encode(),{'X-Worker':snap['token']})
            return json.load(urllib.request.urlopen(req))
        with patch.object(worker,'pick_folder',return_value=str(e.DATA)):
            self.assertEqual(post('/pick-folder',{})['folder'],str(e.DATA))
        self.assertEqual(post('/validate-folder',{'folder':'  "'+str(e.DATA)+'" '})['folder'],str(e.DATA.resolve()))
        with self.assertRaises(urllib.error.HTTPError): post('/validate-folder',{'folder':'bad'})
        with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(url+'/pick-folder',b'{}')
        for path in ('/style.css','/app.js'):self.assertGreater(len(get(path)),100)
        with self.assertRaises(urllib.error.HTTPError):get('/runtime/worker.db')
        self.assertIn(b'NeonDragonWorker',urllib.request.urlopen(url.replace('127.0.0.1','localhost')).read())
        body=json.dumps(dict(action='start',goal='演示',folder='',mode='demo',limit=2)).encode()
        with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(url+'/action',body)
        req=urllib.request.Request(url+'/action',body,{'X-Worker':json.loads(get('/state'))['token']})
        urllib.request.urlopen(req).close()
        with patch.object(threading.Event,'wait',return_value=False):
            e.step()
            self.assertEqual(e.read()['state'],'awaiting_user')
            e.control(e.read()['id'],'approve')
            for _ in range(3): e.step()
        j=json.loads(get('/state'))['job']
        self.assertEqual((j['state'],j['n']),('idle',1))
        self.assertEqual(json.loads(get('/history/'+j['id']))['goal'],'演示')
        self.assertIn('rules',post('/discover-context',dict(folder=str(self.project))))
        urlbase='/project-media?job='+j['id']+'&path='
        image=e.directory(j)/'画 面.png'
        image.write_bytes(b'picture')
        for path in (image.as_uri(),'./'+image.name,str(image)):
            with urllib.request.urlopen(url+urlbase+urllib.parse.quote(path)) as resp:
                self.assertEqual(resp.read(),b'picture')
                self.assertEqual(resp.headers['Content-Type'],'image/png')
                self.assertEqual(resp.headers['X-Content-Type-Options'],'nosniff')
        generated=image.parent/'dispatch'/'generated'/'sample.png'
        generated.parent.mkdir(parents=True,exist_ok=True)
        generated.write_bytes(b'gallery')
        self.assertEqual(get(urlbase+'dispatch/generated/sample.png'),b'gallery')
        outside=image.parent.parent/'other.png'
        outside.write_bytes(b'private')
        for path in ('../other.png',str(outside),'transcript.md','file://remote/share.png','a/../'+image.name):
            with self.assertRaises(urllib.error.HTTPError): get(urlbase+urllib.parse.quote(path))


    def test_quotas(self):
        from adapters import catalog as cat
        models=cat.agy_models('Fetching...\ngemini-high\tNeon (High)\ngemini-low\tNeon (Low)\nauto\tOrchestrator (Neon)\n')
        self.assertEqual(models[0]['variants'],dict(low='gemini-low',high='gemini-high'))
        self.assertEqual(models[1]['variants'],{'':'auto'})
        rows=cat.agy_usage('noise\nA\tWeekly Limit Remaining\t91%\t2026-12-29T11:58:26Z\nB\tFive Hour Limit Remaining\t100%\t')
        self.assertEqual([(r['minutes'],r['left'],r['reset']) for r in rows],
                         [(10080,91,1798545506),(300,100,None)])
        self.assertEqual(cat.codex_usage(dict(rateLimits={'credits':{'unlimited':True}}))['credits'],'无限')

    def test_rpc(self):
        from adapters import catalog as cat
        program="""import sys,json
def read():
    return json.loads(sys.stdin.readline())
def send(i,**params):
    print(json.dumps(dict(id=i,result=params)),flush=True)
assert read()['method']=='initialize'
print('not json',flush=True)
send(1)
assert read()['method']=='initialized'
assert read()['method']=='model/list'
assert read()['method']=='account/rateLimits/read'
send(3,rateLimits=dict(primary=dict(usedPercent=3,windowDurationMins=10080,resetsAt=42),
    secondary=dict(usedPercent=105,windowDurationMins=300),planType='pro',
    credits=dict(hasCredits=True,balance='458.950000')))
send(2,data=[dict(id='astra',displayName='Astra',isDefault=True,defaultReasoningEffort='high',
    supportedReasoningEfforts=[dict(reasoningEffort='ultra')])],nextCursor='next')
page=read()
assert page['params']['cursor']=='next'
send(page['id'],data=[dict(id='other')])
"""
        with subprocess.Popen([sys.executable,'-c',program],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
            result=cat.rpc(p)
        self.assertEqual([r['left'] for r in result['usage']['windows']],[97,0])
        self.assertEqual(result['usage']['credits'],'458.95')
        self.assertEqual(result['usage']['windows'][0]['reset'],42)
        self.assertEqual(result['models'][0]['levels'],['ultra'])
        self.assertEqual(result['models'][1]['id'],'other')

    def test_cache(self):
        from adapters import catalog as cat
        with patch.object(cat,'CACHE',{}),patch.object(cat,'agy',return_value=[]) as agy,patch.object(cat,'codex',return_value={}) as codex:
            cat.get()
            cat.get()
            self.assertEqual(agy.call_count,2)
            cat.invalidate()
            cat.get()
            codex.assert_called_with(False,True)
            self.assertEqual(agy.call_count,3)
            cat.get(True)
            codex.assert_called_with(True,True)

    def test_hot_switch(self):
        before={'agy_model':'gemini-4-neon-high','codex_model':'astra','codex_effort':'medium'}
        after={'agy_model':'gemini-4-carbon-low','codex_model':'sol','codex_effort':'ultra'}
        with patch.object(c,'binary',return_value='fake'):
            key=e.start('cli','check',str(self.project),options=dict(first=False),models=before)['id']
        def respond(role,*args,**kwargs):
            opts=kwargs['settings']
            flags,_=c.arguments(role,'tool','p',e.DATA,'read-only',kwargs['conversation'],'f',opts)
            if role=='agy' and opts['agy_model']==before['agy_model']:
                self.assertIn('gemini-4-neon-high',flags)
                self.assertNotIn('--effort',flags)
                e.control(key,'configure',models=after)
                return 'old'+ORDER,'stale'
            if role=='codex':
                self.assertIn('sol',flags)
                self.assertIn('model_reasoning_effort="ultra"',flags)
            else:
                self.assertNotIn('--conversation',flags)
                self.assertIn('gemini-4-carbon-low',flags)
            return 'new'+ORDER,'next'
        with patch.object(c,'ask',side_effect=respond):
            e.step()
            self.assertFalse(e.read()['conversation'])
            e.step()
            e.step()
        log=[(x['model'],x['effort']) for x in e.read()['log'] if x['who'] in ('agy','codex')]
        self.assertEqual(log,[('gemini-4-neon-high','high'),('sol','ultra'),('gemini-4-carbon-low','low')])
        e.control(key,'pause')
        e.control(key,'resume',models={'agy_effort':'xhigh'})
        self.assertFalse(e.read()['conversation'])
        flags,_=c.arguments('agy','a','p',e.DATA,'read-only','','f',e.read()['settings'])
        self.assertIn('--effort',flags)
        self.assertIn('xhigh',flags)

    def test_rebuild_notes(self):
        j=dict(n=2,access='read-only',notes=['old note','new note'],seen_notes=1,conversation='a',goal='g')
        self.assertNotIn('old note',c.agy_brief(j,e.DATA,''))
        self.assertIn('old note',c.agy_brief(dict(j,conversation=''),e.DATA,''))

    def test_delete_inactive(self):
        for state in e.RESUMABLE:
            key=self.start('demo')
            e.change(lambda j:dict(j,state=state))
            e.delete_stopped(key)
            self.assertNotIn(key,e.history())

    def test_markdown_table(self):
        import shutil
        node=shutil.which('node')
        if not node: self.skipTest('Optional JS test requires node')
        script=(e.ROOT/'web/app.js').read_text('utf8')
        code=script[script.index('const make='):script.index('function set(')]
        code+=script[script.index('function inline('):script.index('function traceView(')]
        code+="""
const assert=require('assert')
const document={
 createElement:tag=>({tag,children:[],append(...nodes){this.children.push(...nodes)}}),
 createTextNode:text=>({tag:'#text',text})
}
const el=markdown('| First | Last |\\n| --- | ---: |\\n| **ok** | <img src=x onerror=alert(1)> |')
const table=el.children[0].children[0]
assert.equal(table.tag,'table')
assert.equal(table.children[0].tag,'thead')
const row=table.children[1].children[0]
assert.equal(row.children[1].children[0].tag,'#text')
assert.equal(row.children[1].children[0].text,'<img src=x onerror=alert(1)>')
assert.equal(row.children[0].children[1].tag,'strong')
const mediaUrl=p=>'/project-media?job=abc&path='+encodeURIComponent(p)
const rendered=JSON.stringify(markdown('![old](./A.png)\\n|a|b|\\n|---|---|\\n|![x](B.png)|![y](C.png)|'))
assert.equal((rendered.match(/"tag":"img"/g)||[]).length,3)
assert(rendered.includes('/project-media?job=abc&path=.%2FA.png'))
for(const input of ['![test](javascript:alert(1))','![x](https://example.org/a.png)','![x](data:image/png,bad)'])
 assert(!JSON.stringify(markdown(input)).includes('"tag":"img"'))
const ref=markdown('[arm](file:///C:/A%20B/arm.png)')
assert.equal(ref.children[0].children.find(x=>x.tag==='button').title.split(String.fromCharCode(92)).join('/'),'C:/A B/arm.png')
assert(!JSON.stringify(markdown('[x](javascript:alert(1))')).includes('"tag":"a"'))
"""
        subprocess.run([node,'-'],input=code.encode(),check=True)


    def test_stream_codex(self):
        live=c.Live()
        for kind in ['thread.started','turn.started']: live.feed(dict(type=kind))
        for phase in ('started','updated','completed'):
            live.feed(dict(type='item.'+phase,item=dict(type='command_execution',id='one',command='dir',
                exit_code=0,aggregated_output='\x1b[32mhello\npassword=secret-value')))
        live.feed(dict(type='item.completed',item=dict(type='reasoning',text='public progress')))
        live.feed(dict(type='item.completed',item=dict(type='file_change',changes=[dict(path='file.txt',kind='add')])))
        live.feed(dict(type='item.completed',item=dict(type='mcp_tool_call',tool='read',arguments={'name':'arm'})))
        live.feed(dict(type='item.completed',item=dict(type='web_search',query='test')))
        live.feed(dict(type='item.completed',item=dict(type='agent_message',text='result')))
        snap=live.snapshot()
        self.assertEqual(snap['text'],'result')
        self.assertEqual(sum(x['kind']=='命令' for x in snap['steps']),1)
        self.assertNotIn('secret-value',str(snap))
        self.assertIn('file.txt',str(snap))
        self.assertIn('public progress',str(snap))
        self.assertIn('--json',c.arguments('codex','a','x',e.DATA,'read-only','','f')[0])

    def test_stream_agy(self):
        live=c.Live()
        live.feed(dict(event='init',init=dict(conversation_id='cid')))
        live.feed(dict(event='step_update',step_update=dict(step_index=0,step_type='thinking',text_delta='private content')))
        live.feed(dict(event='step_update',step_update=dict(step_index=1,tool_name='Read',
            tool_info=dict(parameters={'Path':'foo'},output='bar'))))
        live.feed(dict(event='command_result',command_result=dict(command='dir',exit_code=0,stdout='files')))
        for t in ('foo','bar'):
            live.feed(dict(event='step_update',step_update=dict(step_index=2,text_delta=t)))
        self.assertEqual(live.snapshot()['text'],'foobar')
        self.assertEqual(live.cid,'cid')
        self.assertNotIn('private content',str(live.snapshot()))
        self.assertIn('files',str(live.snapshot()))
        self.assertEqual(live.feed(dict(event='result',result=dict(response='final')))['response'],'final')
        self.assertIn('stream-json',c.arguments('agy','a','x',e.DATA,'read-only','','f')[0])

    def test_live_stop_resume(self):
        self.fake("""import json,sys,time,subprocess
child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'])
print(json.dumps(dict(event='init',conversation_id='saved-session')),flush=True)
print(json.dumps(dict(event='step_update',step_update=dict(step_index=1,tool_name='Read',
    tool_info=dict(parameters=dict(Path='arm.blend'),output='bone 75')))),flush=True)
for i in range(250): print('noise'*150,file=sys.stderr)
print(json.dumps(dict(event='step_update',step_update=dict(step_index=2,text_delta='partial answer'))),flush=True)
time.sleep(30)""")
        key=self.start('cli',0)
        t=threading.Thread(target=e.step)
        t.start()
        try:
            for _ in range(100):
                j=e.dashboard(key)['job']
                if j.get('live',{}).get('text') and e.read()['conversation']=='saved-session': break
                time.sleep(.03)
            self.assertEqual(j['live']['text'],'partial answer')
            self.assertIn('arm.blend',str(j['live']['steps']))
            self.assertEqual(e.read()['conversation'],'saved-session')
        finally:
            now=time.monotonic()
            e.control(key,'stop')
            t.join(.9)
        elapsed=time.monotonic()-now
        print('live stop',round(elapsed,3))
        self.assertLess(elapsed,1)
        self.assertFalse(t.is_alive())
        j=e.read()
        self.assertEqual((j['state'],j['role'],j['n']),('paused','agy',0))
        reports=[x for x in j['log'] if x['interrupted']]
        self.assertEqual(len(reports),1)
        self.assertIn('partial answer',reports[0]['msg'])
        self.assertIn('bone 75',str(reports[0]['trace']))
        self.assertIn('arm.blend',(e.directory(j)/'transcript.md').read_text('utf8'))
        e.control(key,'resume','review shoulder')
        with patch.object(c,'ask',return_value=('complete','cid')): e.step()
        text=(e.directory(j)/'context.md').read_text('utf8')
        for word in ['review shoulder','partial answer','arm.blend','bone 75']: self.assertIn(word,text)


    def cli(self,goal='audit',**cfg):
        cfg.setdefault('continuous',False)
        with patch.object(c,'binary',return_value='fake'):
            return e.start('cli',goal,str(self.project),access='workspace-write',options=cfg)['id']

    def turn(self,answer,test=False,image=False):
        def fake(role,prompt,cwd,**kw):
            live=c.ACTIVE[kw['ticket']]['live']
            if test: live.feed(dict(type='item.completed',item=dict(type='command_execution',command='pytest',exit_code=0,id='c')))
            if image: live.feed(dict(type='item.completed',item=dict(type='view_image',path='a.png',id='i')))
            return answer,role+'-id'
        with patch.object(c,'ask',side_effect=fake) as m: e.step()
        self.assertTrue(m.called,e.read()['log'][-1])
        return m.call_args

    def test_gate_and_switch(self):
        k=self.cli(dispatcher='codex')
        a=self.turn(ORDER)
        self.assertEqual(a.args[0],'codex')
        self.assertEqual(Path(a.args[2]),e.directory(e.read())/'dispatch')
        self.assertNotIn(str(self.project),a.kwargs['settings']['mounts'])
        self.assertEqual(e.read()['state'],'awaiting_user')
        with self.assertRaises(ValueError): e.control(k,'resume','edit',target='executor')
        e.control(k,'approve')
        b=self.turn(ORDER)
        self.assertIn('批准',b.args[1])
        self.assertEqual(b.kwargs['conversation'],'codex-id')
        self.assertNotIn('总目标',b.args[1])
        a=self.turn('{"action":"ASK_USER","summary":"which file"}')
        self.assertEqual(a.args[0],'agy')
        self.assertEqual(Path(a.args[2]),self.project)
        self.assertEqual(a.kwargs['access'],'workspace-write')
        self.assertEqual(e.read()['reason'],'which file')
        self.assertEqual(e.read()['n'],0)

    def test_guard(self):
        k=self.cli(first=False)
        (self.project/'old').write_text('old')
        def tamper(*args,**kw):
            (self.project/'old').unlink()
            (self.project/'new').write_text('new')
            return ORDER,'cid'
        with patch.object(c,'ask',side_effect=tamper): e.step()
        j=e.read()
        self.assertEqual(j['state'],'awaiting_user')
        self.assertEqual(j['role'],'agy')
        for s in ['越权','old','new']: self.assertIn(s,j['log'][-1]['msg'])
        e.control(k,'resume','check')
        with patch.object(c,'ask',side_effect=lambda *a,**kw: ((self.project/'new').write_text('changed'),1/0)): e.step()
        self.assertIn('越权',e.read()['reason'])

    def test_decisions(self):
        for a in e.room.ACTIONS:
            for tag in ('['+a+']','NDW-DECISION: '+a,'【'+a+'】',chr(96)*3+'ndw-decision\n{"action":"'+a.lower()+'",}\n'+chr(96)*3):
                self.assertEqual(e.room.decision('hello\n'+tag)[0],a)
        self.assertFalse(e.room.decision('bad {"action":null}')[0])
        self.assertFalse(e.room.contract('【本步单一目标】abc'))
        k=self.cli('验图',first=False)
        self.turn('[COMPLETE]',True,True)
        self.assertEqual(e.read()['state'],'awaiting_user')
        e.control(k,'resume','go')
        self.turn(ORDER)
        self.turn('deliver')
        self.turn('[COMPLETE]',True)
        self.assertEqual(e.read()['state'],'awaiting_user')
        e.control(k,'approve')
        self.turn('[COMPLETE]',True,True)
        self.assertEqual(e.read()['state'],'idle')
        e.control(k,'resume','new')
        self.assertFalse(e.read()['worked'])
        self.turn('[MILESTONE] review')
        self.assertEqual(e.read()['state'],'awaiting_user')
        e.control(k,'configure',options=dict(first=False,milestone=False,cap=2))
        e.control(k,'approve')
        self.turn('[MILESTONE]')
        self.assertEqual(e.read()['state'],'ready')
        self.turn(ORDER)
        self.assertIn('连续自动推进 2',e.read()['reason'])

    def test_mounts(self):
        home=self.project.parent
        rule=home/'AGENTS.md'
        rule.write_text('do not overwrite')
        paths=[]
        for group in ('.codex','.agents','.agent','.gemini/config'):
            f=home/group/'skills/tool/SKILL.md'
            f.parent.mkdir(parents=True)
            f.write_text('---\nname: audit\ndescription: inspect mesh\n---\nrun check')
            paths.append(str(f))
        with patch.object(Path,'home',return_value=home):
            found=e.room.discover(self.project)
            self.assertEqual(set(paths),{x['path'] for x in found['skills']})
            self.assertEqual(found['skills'][0]['description'],'inspect mesh')
            self.cli(first=False,skills=paths[:1],refs=[str(home/'.agent')])
        for answer in [ORDER,'report']:
            call=self.turn(answer)
            mounts=list(map(Path,call.kwargs['settings']['mounts']))
            self.assertIn('do not overwrite',(mounts[0]/'RULES.md').read_text())
            self.assertIn('run check',(mounts[0]/'SKILLS.md').read_text())
            self.assertEqual(len(mounts),3 if call.args[0]=='agy' else 1)
            self.assertEqual(Path(paths[0]).parent in mounts,call.args[0]=='agy')
            self.assertIn(str(home/'.agent'),(mounts[0]/'SKILLS.md').read_text('utf8'))
        self.assertNotEqual(mounts[0],e.directory(e.read())/'dispatch')

    def test_resume_codex(self):
        live=c.Live()
        live.feed(dict(type='thread.started',thread_id='t-1'))
        self.assertEqual(live.cid,'t-1')
        flags,_=c.arguments('codex','codex','delta',e.DATA,'workspace-write',live.cid,'final',
                            dict(mounts=['a','b'],codex_model='m',codex_effort='high'))
        self.assertEqual(flags[:9],['codex','-s','workspace-write','--add-dir','a','--add-dir','b','exec','resume'])
        self.assertEqual(flags[-2:],['t-1','-'])
        self.assertNotIn('--color',flags)
        self.fake("""import sys,pathlib
if sys.argv[-1]: sys.exit(2)
print('{"type":"thread.started","thread_id":"fresh"}')
pathlib.Path(sys.argv[1]).write_text('[ASK_USER]')""")
        self.cli(dispatcher='codex')
        e.change(lambda j:dict(j,thread_id='expired'))
        e.step()
        self.assertEqual(e.read()['thread_id'],'fresh')
        self.assertEqual(e.read()['state'],'awaiting_user')

    def test_steer(self):
        key=self.cli(first=False)
        def steer(*args,**kw):
            live=c.ACTIVE[kw['ticket']]['live']
            live.feed(dict(type='item.completed',item=dict(type='agent_message',id='a',text='partial')))
            e.control(key,'steer','correct now',target='executor')
            return 'late','expired'
        with patch.object(c,'ask',side_effect=steer): e.step()
        j=e.read()
        self.assertEqual((j['role'],j['state']),('codex','ready'))
        self.assertTrue(j['log'][-2]['trace'])
        self.assertIn('群主插话截停',j['log'][-2]['msg'])
        self.assertIn('partial',j['log'][-2]['msg'])
        self.assertEqual(j['log'][-1]['msg'],'correct now')
        self.assertIn('correct now',self.turn('report').args[1])
        self.assertEqual(e.read()['role'],'agy')

    def test_queue_direct_and_repeat(self):
        k=self.cli(first=False)
        def queued(*a,**kw):
            e.control(k,'note','explain',target='dispatcher')
            return ORDER,'session'
        with patch.object(c,'ask',side_effect=queued): e.step()
        self.assertTrue(e.read()['direct'])
        self.assertIn('explain',self.turn(ORDER).args[1])
        self.assertEqual(e.read()['state'],'awaiting_user')
        e.control(k,'resume','recheck')
        for _ in range(2):
            self.turn(ORDER)
            self.turn('returned')
        self.turn(ORDER)
        self.assertIn('连续派单',e.read()['reason'])

    def test_no_project_clone(self):
        ref=self.project.parent/'external'
        ref.mkdir()
        (ref/'SKILL.md').write_text('example')
        for root in (self.project,ref):
            with (root/'large.blend').open('wb') as f: f.truncate(22*1024*1024)
        self.cli(first=False,refs=[str(ref)],skills=[str(ref/'SKILL.md')])
        with patch('core.room.shutil.copy2',side_effect=AssertionError('unexpected clone')):
            args=self.turn(ORDER)
        base=e.directory(e.read())
        self.assertEqual(Path(args.args[2]),self.project)
        self.assertEqual(args.kwargs['access'],'read-only')
        flags,_=c.arguments('agy','agy','test',base,args.kwargs['access'],'','out',args.kwargs['settings'])
        self.assertIn('--sandbox',flags)
        self.assertEqual(flags[flags.index('--mode')+1],'plan')
        self.assertEqual(args.kwargs['settings']['mounts'],[str(base/'dispatch'),str(ref)])
        self.assertFalse((base/'inputs/project').exists())
        self.turn('report')
        self.assertFalse(list(base.rglob('*.blend')))

    def test_codex_model_reset(self):
        k=self.cli(first=False)
        self.turn(ORDER)
        self.turn('checked')
        self.assertEqual(e.read()['thread_id'],'codex-id')
        e.control(k,'configure',models=dict(codex_model='new-model'))
        self.assertFalse(e.read()['thread_id'])
        self.assertEqual(e.read()['conversation'],'agy-id')



    def test_agy_completion_events(self):
        self.cli('验图并运行测试',first=False)
        self.turn(ORDER)
        self.turn('交付 ![result](./Views/a.png)')
        def respond(*a,**kw):
            live=c.ACTIVE[kw['ticket']]['live']
            live.feed(dict(event='step_update',step_update=dict(step_index=1,state='DONE',
                tool_info=dict(name='read_file',parameters=dict(path='Views/a.png')))))
            live.feed(dict(event='step_update',step_update=dict(step_index=2,state='completed',
                tool_name='run_command',output='OK\nCommand exited with code 0.')))
            return '[COMPLETE]','agy-id'
        with patch.object(c,'ask',side_effect=respond): e.step()
        j=e.read()
        self.assertEqual(j['state'],'idle')
        image,command=j['log'][-1]['trace']
        self.assertEqual(command['code'],0)
        for path in ['x.PNG','x.jpg','x.jpeg','x.webp','x.gif','x.bmp','ImageOptions']:
            self.assertTrue(e.verified(j,[dict(image,detail=path),dict(command,code=None,state='DONE',output='OK')]))
        for bad in [dict(command,code=1),dict(command,code=None,output='Command exited with code 2.'),
                    dict(command,state='failed'),dict(command,state='running')]:
            self.assertFalse(e.verified(j,[image,bad]))
        self.assertFalse(e.verified(j,[dict(image,detail='a.md'),command]))
        self.assertTrue(e.verified(dict(goal='只读讨论',notes=[]),[dict(image,detail='readme.md')]))
        self.assertFalse(e.verified(j,[]))

    def test_delete_owned_trees(self):
        key=self.start('demo')
        e.control(key,'stop')
        root=e.directory(e.read())
        safe=self.project/'original'
        safe.write_text('keep')
        for rel in ['dispatch/probe.py','inputs/project/sub/old.blend','inputs/messages/context.md']:
            f=root/rel
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_text('old')
        linked=e.room.linked
        with patch.object(e.room,'linked',side_effect=lambda p:p.name=='sub' or linked(p)):
            with self.assertRaises(ValueError): e.delete_stopped(key)
        self.assertTrue((root/'dispatch/probe.py').exists())
        self.assertIn(key,e.history())
        e.delete_stopped(key)
        self.assertFalse(root.exists())
        self.assertEqual(safe.read_text(),'keep')

    def test_discovery_skips_denied_entries(self):
        home=self.project.parent
        (self.project/'AGENTS.md').write_text('valid')
        (home/'CLAUDE.md').write_text('denied')
        (home/'GEMINI.md').write_text('denied')
        for n in ('good','blocked'):
            path=home/'.codex/skills'/n/'SKILL.md'
            path.parent.mkdir(parents=True)
            path.write_text('sample')
        def deny(method,cond):
            def wrapped(path,*a,**kw):
                if cond(path): raise PermissionError('denied')
                return method(path,*a,**kw)
            return wrapped
        with patch.object(Path,'home',return_value=home), \
             patch.object(Path,'glob',deny(Path.glob,lambda p: '.gemini' in p.parts)), \
             patch.object(Path,'is_file',deny(Path.is_file,lambda p:p.name=='CLAUDE.md')), \
             patch.object(Path,'stat',deny(Path.stat,lambda p:p.name=='GEMINI.md')), \
             patch.object(Path,'read_text',deny(Path.read_text,lambda p:p.parent.name=='blocked')):
            found=e.room.discover(self.project)
        self.assertEqual([x['name'] for x in found['skills']],['good'])
        self.assertEqual([x['path'] for x in found['rules']],[str(self.project/'AGENTS.md')])


    def test_patrol_heartbeat_and_limits(self):
        live=c.Live()
        live.last_event_at=0
        self.assertEqual(list(c.lines(io.BytesIO(b'progress'),live)),[b'progress'])
        self.assertGreater(live.last_event_at,0)
        for i in range(102):
            live.feed(dict(type='item.started',item=dict(type='command_execution',command='render'*80,id=i)))
        data=live.telemetry(100)
        self.assertEqual((data['step_count'],data['new_steps'],len(data['recent'])),(102,2,25))
        self.assertIn('render',data['active']['detail'])
        self.assertLessEqual(len(json.dumps(data,ensure_ascii=False,separators=(',',':'))),3500)
        live.reset_attempt(1)
        self.assertFalse(live.steps or live.index or live.messages)
        cfg={}
        e.room.defaults(cfg)
        w=c.patrol.Monitor(live,cfg,True)
        w.last-=1201
        self.assertEqual(w.due(),'timer')
        w.last=live.started_at
        live.last_event_at-=301
        w.silence_floor-=301
        self.assertEqual(w.due(),'idle')
        w.resolve(live.telemetry(),('CONTINUE','ok',''),lambda x:None)
        w.cooldown=0
        self.assertIsNone(w.due())
        for i in range(100): live.feed(dict(type='turn.started'))
        self.assertEqual(w.due(),'steps')
        w.resolve(live.telemetry(),('CONTINUE','ok',''),lambda x:None)
        self.assertIsNone(w.due())
        self.assertEqual(w.last_steps,100)
        live.last_event_at-=700
        self.assertNotEqual(w.due(),'timeout')
        live.last_event_at-=201
        self.assertEqual(w.due(),'timeout')
        live.touch()
        live.started_at-=601
        self.assertEqual(c.patrol.Monitor(live,cfg,False).due(),'timeout')
        live.started_at-=601
        self.assertEqual(c.patrol.Monitor(live,dict(cfg,patrol=False),True).due(),'timeout')

    def test_patrol_fuses(self):
        cfg=dict(patrol_rounds=1,turn_redirects=2,patrol_redirects=2)
        live=c.Live()
        m=c.patrol.Monitor(live,cfg,True)
        def decide(v):
            return m.resolve(live.telemetry(),(v,'review','focus'),lambda x:None)
        self.assertIsNone(decide('CONTINUE'))
        self.assertIn('续命',str(decide('CONTINUE')))
        self.assertFalse(decide('ASK_USER').instruction)
        self.assertIn('上限',str(decide('REDIRECT')))
        self.assertEqual(c.patrol.parse('ok\n'+chr(96)*3+'ndw-patrol\n{"verdict":"REDIRECT","summary":"go","instruction":"x"}\n'+chr(96)*3),('REDIRECT','go','x'))
        with self.assertRaises(ValueError): c.patrol.parse('{"verdict":"REDIRECT","summary":"go"}')

    def simulate_work(self,verdict,seconds=15,**options):
        key=self.cli(first=False,**options)
        self.turn(ORDER)
        self.fake("""import time,json
print(json.dumps(dict(type='thread.started',thread_id='preserved')),flush=True)
for i in range(3):print(json.dumps(dict(type='item.completed',item=dict(type='command_execution',command='render',id=i))),flush=True)
print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text='part way',id='m'))),flush=True)
time.sleep(%s)
print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text='finished',id='m'))),flush=True)"""%seconds)
        def trigger(w):
            if len(w.live.steps)>2 and not w.cooldown: return 'timeout' if verdict=='timeout' else 'steps'
        with patch.object(c.patrol.Monitor,'due',trigger),patch.object(c,'inspect_turn',return_value=(verdict,'diagnosis','deliver now')) as inspect,patch.object(c,'launch',wraps=c.launch) as launch:
            e.step()
            self.assertEqual(launch.call_count,1)
            self.assertEqual(inspect.call_count,0 if verdict in ('timeout','quota') else 1)
        j=e.read()
        self.assertEqual(j['thread_id'],'preserved')
        return j

    def test_patrol_redirect_process(self):
        j=self.simulate_work('REDIRECT')
        self.assertEqual((j['role'],j['state'],j['turn_redirects']),('codex','ready',1))
        report=next(x for x in j['log'] if x.get('interrupted'))
        self.assertIn('调度者巡检截停',report['msg'])
        self.assertIn('part way',report['msg'])
        self.assertIn('render',str(report['trace']))
        self.assertEqual(j['log'][-1]['who'],'agy')
        args=self.turn('done')
        self.assertEqual(args.kwargs['conversation'],'preserved')
        self.assertIn('deliver now',args.args[1])
        self.assertEqual(e.read()['turn_redirects'],0)

    def test_patrol_ask_process(self):
        j=self.simulate_work('ASK_USER')
        self.assertEqual(j['state'],'awaiting_user')
        self.assertIn('diagnosis',j['reason'])

    def test_patrol_continue_process(self):
        j=self.simulate_work('CONTINUE',3)
        self.assertEqual(j['n'],1)
        self.assertTrue(any('继续运行' in x['msg'] for x in j['log']))
        self.assertEqual(j['log'][-1]['msg'],'finished')

    def test_timeout_checkpoint(self):
        j=self.simulate_work('timeout')
        self.assertEqual(j['state'],'awaiting_user')
        self.assertIn('part way',j['log'][-2]['msg'])
        e.control(j['id'],'approve')
        self.assertEqual(e.read()['role'],'codex')
        self.assertEqual(self.turn('done').kwargs['conversation'],'preserved')

    def test_early_attempt_cleanup(self):
        self.cli()
        e.change(lambda j:dict(j,conversation='invalid'))
        self.fake("""import sys,json
print(json.dumps(dict(event='init',conversation_id='stale' if sys.argv[-1] else 'fresh')))
if sys.argv[-1]:sys.exit(2)
print(json.dumps(dict(event='result',response='[ASK_USER]')))""")
        e.step()
        j=e.read()
        self.assertEqual(j['conversation'],'fresh')
        self.assertEqual(len(j['log'][-1]['trace']),1)

    def test_protected_snapshot(self):
        protected=self.project/'Models'
        protected.mkdir()
        f=protected/'asset'
        f.write_text('old')
        self.cli(first=False,protected=['Models'])
        self.turn(ORDER)
        def modify(*a,**kw):
            (self.project/'Work').mkdir(exist_ok=True)
            return 'report','id'
        with patch.object(c,'ask',side_effect=modify): e.step()
        self.assertEqual(e.read()['state'],'ready')
        self.turn(ORDER)
        def changed(*a,**kw):
            f.write_text('changed')
            return 'report','id'
        with patch.object(c,'ask',side_effect=changed): e.step()
        self.assertEqual(e.read()['state'],'awaiting_user')
        self.assertIn('Models/asset',e.read()['reason'])
        for path in ['..','sub/../a','C:/tmp','/abs','.']:
            with self.assertRaises(ValueError): e.room.options(self.project,dict(protected=[path]))

    def test_configure_preserves_sessions(self):
        k=self.cli(first=False)
        self.turn(ORDER)
        e.control(k,'pause')
        e.change(lambda j:dict(j,thread_id='executor-session'))
        old=e.read()
        e.control(k,'configure',options=dict(cap=17,patrol_steps=60,protected=['Views'],patrol=False))
        new=e.read()
        for key in ('conversation','thread_id','seen','role'):
            self.assertEqual(new[key],old[key])
        self.assertFalse(new['room']['patrol'])
        e.control(k,'configure',options=dict(refs=[str(self.project)]))
        new=e.read()
        self.assertFalse(new['conversation'] or new['thread_id'] or new['seen'])
        for name,(_,lo,hi) in e.room.LIMITS.items():
            for v in [lo-1,hi+1,True,1.5]:
                with self.assertRaises(ValueError): e.room.options(self.project,{name:v})

    def test_discovery_and_board(self):
        (self.project/'Models').mkdir()
        (self.project/'doc').mkdir()
        for file in ('doc/README.md','CLAUDE.md','GEMINI.md'):
            (self.project/file).write_text('test')
        found=e.room.discover(self.project)
        self.assertEqual(found['protected'],['Models'])
        for x in found['rules']:
            self.assertEqual(x['checked'],Path(x['path']).name!='README.md')
        self.cli()
        call=self.turn('[ASK_USER] inspect first')
        head=call.args[1]
        self.assertIn('仅使用 read_file',head)
        self.assertNotIn('运行只读审计脚本',head)
        self.assertNotIn('维护计划',head)
        self.assertIn('宿主级原件保护',head)
        self.assertIn('inspect first',(e.directory(e.read())/'dispatch/BOARD.md').read_text('utf8'))

    def test_patrol_failure_and_stale_verdict(self):
        class Process:
            done=False
            def poll(self): return 0 if self.done else None
            def wait(self,timeout):
                time.sleep(.02)
                if self.done: return 0
                raise subprocess.TimeoutExpired('test',timeout)
        for case in ('stop','natural','error'):
            proc=Process()
            notes=[]
            def log(msg):
                notes.append(msg)
                proc.done=True
            item=dict(stop=threading.Event(),live=c.Live(),supervision={'executor':True},notify=log)
            def inspect(cfg,data,abort):
                self.assertEqual(item['phase'],'调度者巡检中')
                if case=='stop':
                    item['stop'].set()
                    proc.done=True
                elif case=='natural': proc.done=True
                else: raise TimeoutError()
                return ('REDIRECT','late','discard')
            with patch.object(c,'inspect_turn',side_effect=inspect),patch.object(c.patrol.Monitor,'due',return_value='idle'):
                self.assertIsNone(c.monitor_process(proc,item))
            self.assertEqual(len(notes),int(case=='error'))
            self.assertEqual(item['phase'],'执行中')

    def test_isolated_patrol_cli(self):
        for role in ('codex','agy'):
            cfg=dict(dispatcher=role,dispatch_dir=self.project,models=dict(image_gen=True),order=ORDER)
            seen=[]
            def fake(*args):
                seen.append(args)
                return [sys.executable,'-c',"""import json
print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',id='msg',text=json.dumps(dict(verdict='CONTINUE',summary='fine'))))))"""],b''
            with patch.object(c,'binary',return_value=sys.executable),patch.object(c,'arguments',side_effect=fake):
                self.assertEqual(c.inspect_turn(cfg,{},threading.Event())[0],'CONTINUE')
            self.assertEqual(len(seen),1)
            self.assertEqual(seen[0][4:6],('read-only',''))
            self.assertIn('保护红线',seen[0][2])
            self.assertFalse(seen[0][7]['mounts'])
            self.assertFalse(seen[0][7]['image_gen'])
            self.assertTrue(seen[0][7]['inspection'])

    def test_protected_file_creation_removal_and_legacy_defaults(self):
        folder=self.project/'Views'
        snap=lambda:e.room.snapshot(self.project,e.DATA,['Views','file'])
        before=snap()
        folder.mkdir()
        f=folder/'view'
        f.write_text('test')
        after=snap()
        self.assertNotEqual(before,after)
        f.unlink()
        self.assertNotEqual(after,snap())
        k=self.cli()
        def legacy(j):
            for field in [*e.room.LIMITS,'patrol','protected']: j['room'].pop(field)
            return j
        e.change(legacy)
        job=e.read(k)
        self.assertTrue(job['room']['patrol'])
        self.assertEqual([job['room'][f] for f in e.room.LIMITS],[20,100,5,2,3,2])

    def test_early_timeout_no_replay(self):
        self.cli()
        self.fake("""import sys
print('{"event":"init","conversation_id":"stay"}',flush=True)
print('operation timed out',file=sys.stderr)
sys.exit(2)""")
        with patch.object(c,'launch',wraps=c.launch) as launch: e.step()
        j=e.read()
        self.assertEqual((j['state'],j['conversation'],launch.call_count),('awaiting_user','stay',1))
        self.assertFalse(j['approved'])
        e.control(j['id'],'approve')
        self.assertFalse(e.read()['approved'])


    def brain(self,cid='agy-id',product='antigravity-cli'):
        home=Path(self.tmp.name)
        mock=patch.object(Path,'home',return_value=home)
        mock.start()
        self.addCleanup(mock.stop)
        root=home/'.gemini'/product/'brain'/cid
        root.mkdir(parents=True,exist_ok=True)
        return root

    def test_image_switch(self):
        k=self.cli(first=False)
        self.assertFalse(e.read()['room']['image_gen'])
        self.turn(ORDER)
        e.control(k,'pause')
        e.change(lambda j:dict(j,thread_id='kept'))
        old=e.read()
        self.assertTrue(old['conversation'])
        e.control(k,'configure',options=dict(image_gen=True))
        j=e.read()
        self.assertEqual((j['conversation'],j['thread_id'],j['role']),('','kept',old['role']))
        self.assertTrue(j['room']['image_gen'])
        with self.assertRaises(ValueError): e.control(k,'configure',options=dict(image_gen='false'))
        e.control(k,'configure',options=dict(image_gen=False,network=True))
        self.assertFalse(e.read()['thread_id'])

    def test_image_mode(self):
        for enabled in (False,True):
            for access,mode in [('read-only','plan'),('workspace-write','auto')]:
                args,_=c.arguments('agy','agy.exe','prompt',self.project,access,'','',dict(image_gen=enabled))
                self.assertEqual(args[args.index('--mode')+1],mode)
                self.assertIn('--sandbox',args)
                self.assertEqual('禁止生图' in args[-1],not enabled)
        args,_=c.arguments('agy','agy.exe','prompt',self.project,'read-only','','',dict(image_gen=True,inspection=True))
        self.assertIn('strict',args[args.index('--settings')+1])
        self.assertIn('禁止生图',args[-1])

    def test_image_events(self):
        l=c.Live()
        a=dict(type_name='image-generator',initial_prompt='blue circle')
        row=dict(step_type='subagent',step_index=2,tool_name='invoke_subagent',conversation_id='main',
                 subagent_info=dict(subagents=[a]))
        l.feed(dict(event='step_update',step_update=dict(row,state='ACTIVE')))
        self.assertEqual(l.telemetry()['active']['kind'],'生图')
        a['conversation_id']='child'
        l.feed(dict(event='step_update',step_update=dict(row,state='DONE')))
        self.assertEqual(l.cid,'main')
        self.assertEqual(l.telemetry()['active']['kind'],'生图')
        l.feed(dict(event='step_update',step_update=dict(step_type='agent_response',step_index=5,text_delta='C:/brain/main/circle.jpg')))
        self.assertIn('circle.jpg',l.trace()[0]['output'])
        self.assertIsNone(l.telemetry()['active'])
        self.assertEqual(l.trace()[0]['detail'],'blue circle')
        self.assertTrue(e.verified(dict(goal='概念图',notes=[],room=dict(image_gen=True)),l.trace()))
        self.assertFalse(e.verified(dict(goal='实拍验图',notes=[],room=dict(image_gen=True)),l.trace()))
        l.feed(dict(event='step_update',step_update=dict(step_index=3,state='DONE',tool_name='generate_image',output='a.png')))
        self.assertEqual(l.trace()[-1]['kind'],'生图')

    def test_image_collision_and_paths(self):
        d=self.brain(product='antigravity')
        src=d/'image name.jpg'
        src.write_bytes(b'old')
        before=e.artifacts.scan('agy-id')
        def collect(text,trace=None):
            return e.artifacts.collect(self.project,'agy-id',before,text,trace or [])
        self.assertEqual(collect('none'),'none')
        uri=src.as_uri()
        for ref in (uri,src.as_posix(),str(src).replace('/','\\')):
            self.assertEqual(collect('![test]('+ref+')'),'![test](dispatch/generated/image_name.jpg)')
        trace=[dict(kind='生图',output=uri)]
        self.assertIn('![',collect('trace only',trace))
        self.assertNotIn(uri,trace[0]['output'])
        src.write_bytes(b'updated')
        for action in e.room.ACTIONS:
            for tail in ('['+action+']','```ndw-decision\n{"action":"'+action+'","summary":"ok"}\n```'):
                msg=collect('report\n'+tail)
                self.assertTrue(msg.endswith(tail))
                self.assertIn('dispatch/generated/image_name_1.jpg',msg)
                self.assertEqual(e.room.decision(msg)[0],action)
        out=self.project/'dispatch'/'generated'
        self.assertEqual(sorted(p.read_bytes() for p in out.iterdir()),[b'old',b'updated'])

    def test_image_boundaries(self):
        d=self.brain()
        other=d.parent/'other'
        other.mkdir()
        private=other/'secret.png'
        private.write_bytes(b'private')
        for bad in ('','..','..\\other','../other','agy-id/../other','C:other','a.b'):
            self.assertEqual(e.artifacts.scan(bad),{})
        self.assertEqual(e.artifacts.collect(self.project,'agy-id',{},str(private),[]),str(private))
        (d/'hard.png').hardlink_to(private)
        self.assertEqual(e.artifacts.scan('agy-id'),{})
        try: (d/'link.png').symlink_to(private)
        except OSError:
            if sys.platform!='win32': raise
            subprocess.run(['cmd.exe','/d','/c','mklink','/J',str(d.parent/'alias'),str(other)],check=True,capture_output=True)
            self.assertEqual(e.artifacts.scan('alias'),{})
        self.assertEqual(e.artifacts.scan('agy-id'),{})

    def test_image_dispatch_and_mirror(self):
        d=self.brain()
        self.cli(first=False,image_gen=True)
        def generate(role,prompt,cwd,**kw):
            self.assertTrue(kw['settings']['image_gen'])
            self.assertIn('Nano Banana',prompt)
            (d/'concept.webp').write_bytes(b'art')
            return ORDER,'agy-id'
        with patch.object(c,'ask',side_effect=generate): e.step()
        j=e.read()
        self.assertEqual(j['role'],'codex')
        self.assertIn('dispatch/generated/concept.webp',j['log'][-1]['msg'])
        call=self.turn('done')
        img=e.directory(j)/'inputs'/'dispatch'/'generated'/'concept.webp'
        self.assertEqual(img.read_bytes(),b'art')
        self.assertIn(str(img.parent),call.args[1])
        self.assertFalse(call.kwargs['settings']['image_gen'])

    def test_checkpoint_image(self):
        d=self.brain()
        self.cli(image_gen=True)
        l=c.Live()
        l.cid='agy-id'
        j=e.read()
        (d/'draft.png').write_bytes(b'draft')
        e.checkpoint(j,l)
        self.assertIn('dispatch/generated/draft.png',j['log'][-1]['msg'])
        self.assertTrue(j['log'][-1]['interrupted'])

    def test_no_image_collection_when_disabled(self):
        d=self.brain()
        (d/'old.png').write_bytes(b'ignored')
        self.cli(first=False)
        call=self.turn(ORDER)
        self.assertFalse(call.kwargs['settings']['image_gen'])
        self.assertFalse((e.directory(e.read())/'dispatch'/'generated').exists())

    def test_image_executor_and_guard(self):
        d=self.brain()
        self.cli(first=False,dispatcher='codex',image_gen=True)
        self.turn(ORDER)
        call=self.turn('done')
        self.assertTrue(call.kwargs['settings']['image_gen'])
        self.assertIn('指定工作子目录',call.args[1])
        self.assertEqual(call.kwargs['access'],'workspace-write')

    def test_image_snapshot_and_guard(self):
        d=self.brain()
        (d/'old.png').write_bytes(b'not referenced')
        self.cli(first=False,image_gen=True)
        e.change(lambda j:dict(j,conversation='agy-id'))
        def fake(*args,**kw):
            (self.project/'changed.txt').write_bytes(b'unexpected')
            (d/'new.png').write_bytes(b'new')
            return ORDER,'agy-id'
        with patch.object(c,'ask',side_effect=fake): e.step()
        j=e.read()
        self.assertEqual(j['state'],'awaiting_user')
        self.assertIn('越权',j['reason'])
        self.assertEqual([p.name for p in (e.directory(j)/'dispatch'/'generated').iterdir()],['new.png'])

    def test_paste_http(self):
        import base64
        png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
        http=worker.ThreadingHTTPServer(('127.0.0.1',0),worker.Handler)
        threading.Thread(target=http.serve_forever,daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        url='http://127.0.0.1:'+str(http.server_port)
        def post(images):
            body=json.dumps(dict(action='start',mode='demo',goal='',folder='',images=images)).encode()
            req=urllib.request.Request(url+'/action-images',body,{'X-Worker':worker.TOKEN})
            return json.load(urllib.request.urlopen(req))
        for bad in (['WA=='],[png]*9,['<svg>'],[]):
            with self.assertRaises(urllib.error.HTTPError): post(bad)
        key=post([png,png])['id']
        j=e.read()
        self.assertEqual(j['goal'].count('dispatch/pasted/'),2)
        path=j['goal'].split('](')[1].split(')')[0]
        self.assertEqual(urllib.request.urlopen(url+'/project-media?job='+key+'&path='+path).read(),base64.b64decode(png))
        self.assertNotIn(png,str(j))

    def test_paste_resume_and_mirror(self):
        key=self.cli(first=False)
        e.control(key,'pause')
        raw=b'image'
        e.control(key,'resume',images=[('png',raw)])
        call=self.turn(ORDER)
        self.assertIn('dispatch/pasted/',call.args[1])
        call=self.turn('ok')
        root=e.directory(e.read())
        self.assertEqual(next((root/'inputs/dispatch/pasted').glob('*.png')).read_bytes(),raw)
        self.assertIn(str(root/'inputs/dispatch/pasted'),call.args[1])
        self.assertFalse(list(self.project.iterdir()))

    def test_continuous_until_verified(self):
        self.assertTrue(e.room.options(self.project,dict(rules=[]))['continuous'])
        k=self.cli('模型验图',continuous=True,never_complete=False,cap=1)
        self.turn('[COMPLETE]')
        self.assertEqual(e.read()['state'],'ready')
        for i in range(4):
            self.turn(ORDER)
            self.assertEqual(e.read()['role'],'codex')
            self.turn('[ASK_USER] 基线' if i==0 else 'deliver')
            self.assertEqual(e.read()['state'],'ready')
        self.turn('[MILESTONE] ok')
        self.turn('[ASK_USER] 请审批')
        self.assertEqual(e.read()['state'],'ready')
        self.turn('[COMPLETE]',True,True)
        self.assertEqual(e.read()['state'],'idle')
        e.control(k,'configure',options=dict(continuous=False))
        e.control(k,'resume','new')
        self.turn('[ASK_USER] 请审批')
        self.assertEqual(e.read()['state'],'awaiting_user')

    def test_continuous_timeout_and_stop(self):
        k=self.cli(continuous=True)
        def timeout(*args,**kw):
            c.ACTIVE[kw['ticket']]['live'].cid='same'
            raise c.patrol.Suspend('timeout',timeout=True)
        with patch.object(c,'ask',side_effect=timeout): e.step()
        j=e.read()
        self.assertEqual((j['state'],j['conversation']),('ready','same'))
        e.control(k,'stop')
        self.assertEqual(e.read()['state'],'paused')

    def test_recurring_reminder(self):
        key=self.cli(continuous=True)
        self.assertEqual(e.read()['room']['agy_reminder'],'')
        e.control(key,'reminder','test focus')
        call=self.turn(ORDER)
        self.assertIn('test focus',call.args[1])
        self.assertNotIn('test focus',self.turn('ok').args[1])
        j=e.read()
        e.control(key,'reminder','new focus')
        self.assertEqual(j['conversation'],e.read()['conversation'])
        call=self.turn('[ASK_USER]')
        self.assertIn('new focus',call.args[1])
        self.assertNotIn('test focus',call.args[1])
        self.assertIn('new focus',call.kwargs['rebuild']())
        self.assertIn('new focus',e.request(e.read(),True))
        with self.assertRaises(ValueError): e.control(key,'reminder','x'*1501)
        e.control(key,'reminder','')
        self.assertNotIn('new focus',self.turn(ORDER).args[1])

    def test_service_tier_catalog(self):
        models=e.catalog.codex_models(dict(data=[
            dict(id='a',serviceTiers=[dict(id='priority',description='1.5x speed')]),
            dict(id='b',serviceTiers=[dict(id='priority',description='2x speed, increased usage')]),
            dict(id='c',additionalSpeedTiers=['fast']),
            dict(id='d',serviceTiers=[])]))
        self.assertEqual([m['fast'] for m in models],[
            dict(multiplier='1.5',increased=False),dict(multiplier='2',increased=True),
            dict(multiplier='',increased=False),None])

    def test_service_tier_arguments(self):
        for cid in ('','keep'):
            for tier in ('default','priority'):
                cfg=dict(codex_model='test',codex_service_tier=tier)
                args,_=c.arguments('codex','codex.exe','prompt',self.project,'read-only',cid,'out',cfg)
                self.assertIn('service_tier="'+tier+'"',args)
                self.assertEqual('resume' in args,bool(cid))
                self.assertEqual(args[-1],'-')
                if cid:self.assertEqual(args[-2],cid)
                args,_=c.arguments('agy','agy.exe','prompt',self.project,'read-only',cid,'out',cfg)
                self.assertNotIn('service_tier',' '.join(args))
        self.assertRaises(ValueError,e.settings,dict(codex_service_tier='invalid'))
        self.assertRaises(ValueError,e.settings,dict(codex_service_tier='priority'))

    def test_speed_live_session(self):
        key=self.cli(first=False)
        e.control(key,'configure',models=dict(codex_model='test',codex_effort='high'))
        self.turn(ORDER)
        e.change(lambda j:dict(j,thread_id='same-thread'))
        def switch(role,prompt,cwd,**kw):
            self.assertEqual(kw['conversation'],'same-thread')
            self.assertEqual(kw['settings']['codex_service_tier'],'default')
            e.control(key,'configure',models=dict(codex_service_tier='priority'))
            j=e.read()
            self.assertEqual(j['turn_settings']['codex_service_tier'],'default')
            self.assertEqual(j['settings']['codex_service_tier'],'priority')
            self.assertEqual((j['conversation'],j['thread_id']),('agy-id','same-thread'))
            return 'done','same-thread'
        with patch.object(c,'ask',side_effect=switch): e.step()
        self.turn(ORDER)
        call=self.turn('done')
        self.assertEqual(call.kwargs['conversation'],'same-thread')
        self.assertEqual(call.kwargs['settings']['codex_service_tier'],'priority')
        e.control(key,'configure',models=dict(codex_service_tier='default'))
        self.assertEqual(e.read()['thread_id'],'codex-id')

    def test_night_power_thread(self):
        from unittest.mock import Mock,call
        import ctypes
        stop=threading.Event()
        rows=iter([None,dict(state='ready'),dict(state='calling'),dict(state='waiting'),dict(state='paused'),dict(state='calling')])
        def read(**kw):
            j=next(rows)
            if j and j['state']=='calling' and len(api.call_args_list)==2: stop.set()
            return j
        api=Mock(return_value=1)
        dll=Mock()
        dll.kernel32.SetThreadExecutionState=api
        with patch.object(sys,'platform','win32'),patch.object(ctypes,'windll',dll,create=True),patch.object(e,'read',side_effect=read),patch.object(e,'step'),patch.object(stop,'wait',side_effect=lambda _:stop.is_set()):
            worker.loop(stop)
        self.assertEqual(api.call_args_list,[call(0x80000001),call(0x80000000)]*2)

    def test_night_continues_and_can_stop(self):
        k=self.cli(continuous=True)
        old={}
        e.room.defaults(old)
        self.assertTrue(old['never_complete'])
        with self.assertRaises(ValueError): e.room.options(self.project,dict(never_complete='yes'))
        self.turn(ORDER)
        self.turn('delivered')
        call=self.turn('[COMPLETE]',True,True)
        self.assertNotIn('COMPLETE',call.args[1])
        self.assertIn('材质节点',call.args[1])
        j=e.read()
        self.assertEqual((j['state'],j['role']),('ready','agy'))
        self.assertIn('深化',j['review_reason'])
        e.control(k,'reminder',text='focus',options={'never_complete':False})
        self.turn('[COMPLETE]',True,True)
        self.assertEqual(e.read()['state'],'idle')
        e.control(k,'resume','again')
        e.control(k,'stop')
        self.assertEqual(e.read()['state'],'paused')

    def test_night_image_timeout(self):
        l=c.Live()
        cfg=dict(role='agy',image_gen=True)
        for elapsed,idle,expected in [(601,301,None),(1199,599,None),(1200,1,'timeout'),(601,600,'timeout')]:
            with patch.object(time,'monotonic',return_value=2000):
                l.started_at=2000-elapsed
                l.last_event_at=2000-idle
                self.assertEqual(c.patrol.Monitor(l,cfg,False).due(),expected)
        for other in (dict(cfg,role='codex'),dict(cfg,image_gen=False)):
            self.assertEqual(c.patrol.Monitor(c.Live(),other,False).due(),None)
            with patch.object(time,'monotonic',return_value=2000):
                l.started_at=l.last_event_at=1700
                self.assertEqual(c.patrol.Monitor(l,other,False).due(),'timeout')

    def fail_turn(self,err):
        e.change(lambda j:dict(j,retry_at=0))
        with patch.object(c,'ask',side_effect=ValueError(err)): e.step()
        return e.read()

    def test_night_empty_and_backoff(self):
        self.cli(continuous=True)
        e.change(lambda j:dict(j,conversation='same'))
        for i,delay in enumerate([30,60,120,300,300]):
            j=self.fail_turn('agy: no output produced, check tool permission' if not i else '503 service unavailable')
            self.assertEqual((j['state'],j['conversation']),('ready','same'))
            self.assertAlmostEqual(j['retry_at']-time.time(),delay,delta=2)
            if not i:
                self.assertIn('无头 plan',e.request(j,True))
                self.assertIn('read_file',j['review_reason'])
            with patch.object(c,'ask') as ask: e.step(); ask.assert_not_called()
        e.change(lambda j:dict(j,retry_at=0))
        self.turn(ORDER)
        self.assertNotIn('retry_count',e.read())
        for code in '500 502 503 504 overloaded server_error eof stream socket ssl tls timeout econnreset connection network 无有效回复'.split()+['timed out','service unavailable','internal error','broken pipe']:
            self.assertEqual(c.failure_kind(code),'temporary',code)

    def test_night_rate_limit_and_quota(self):
        k=self.cli(continuous=True)
        for i,delay in enumerate([90,180,300,300,300]):
            j=self.fail_turn('429 Too Many Requests' if i%2 else 'rate limit per minute')
            self.assertEqual(j['state'],'ready')
            self.assertAlmostEqual(j['retry_at']-time.time(),delay,delta=2)
        self.assertEqual(self.fail_turn('429')['state'],'failed')
        for msg in ['quota exhausted','insufficient_quota','out of credits','billing','unauthorized','not logged in']:
            e.control(k,'resume')
            self.assertEqual(self.fail_turn('429 '+msg+' timeout')['state'],'failed')

    def test_night_cli_no_local_replay(self):
        self.cli(continuous=True)
        self.fake("""import sys
print('503 server_error',file=sys.stderr)
sys.exit(1)""")
        e.change(lambda j:dict(j,conversation='old'))
        with patch.object(c,'launch',wraps=c.launch) as launch: e.step()
        j=e.read()
        self.assertEqual((launch.call_count,j['state'],j['conversation'],j['retry_count']),(1,'ready','old',1))

    def test_weekly_matching(self):
        gem=dict(group='Gemini Models',minutes=10080,left=64)
        claude=dict(group='Claude and GPT models',minutes=10080,left=1)
        usage=dict(agy=[gem,claude,dict(gem,left=0,minutes=300)],
                   codex=dict(windows=[dict(minutes=300,left=0)]))
        with patch.object(e.catalog,'get',return_value=dict(usage=usage)) as get:
            self.assertIsNone(quota_check({},0))
            get.assert_not_called()
            for mid in ('','gemini-high','orchestrator'):
                self.assertIsNone(quota_check(dict(agy_model=mid),2))
            self.assertEqual(quota_check(dict(agy_model='claude-4'),2)['left'],1)
            usage['agy']=[claude]
            self.assertIsNone(quota_check({},2))
            usage['agy']=[dict(gem,left=2)]
            self.assertEqual(quota_check({},2),dict(role='agy',pool='Gemini Models',left=2,threshold=2))
            usage['agy']=[dict(gem,group='unknown',left=0)]
            self.assertEqual(quota_check({},2)['left'],0)
            usage['agy']=[]
            for val in (None,False,'',float('nan'),-1,2.1):
                usage['codex']['windows']=[dict(minutes=10080,left=val)]
                self.assertIsNone(quota_check({},2))
            usage['codex']['windows']=[dict(minutes=10080,left=1.5)]
            self.assertEqual(quota_check({},2)['role'],'codex')
        for err in (TimeoutError(),subprocess.TimeoutExpired('cli',9),OSError()):
            with patch.object(e.catalog,'get',side_effect=err): self.assertIsNone(quota_check({},2))

    def test_weekly_cache(self):
        cat=e.catalog
        with patch.object(cat,'CACHE',{}),patch.object(cat,'agy',return_value=[]),patch.object(cat,'codex',return_value={}) as cli:
            self.assertIsNone(quota_check({},2))
            self.assertIsNone(quota_check({},2))
            self.assertEqual(cli.call_count,1)
            cat.CACHE['checked']-=26
            cli.return_value=dict(usage=dict(windows=[dict(minutes=10080,left=0)]))
            self.assertEqual(quota_check({},2)['left'],0)
            cat.invalidate()
            cli.side_effect=TimeoutError()
            self.assertIsNone(quota_check({},2))
            self.assertEqual(cli.call_count,3)

    def test_weekly_wrap_resume(self):
        k=self.cli(continuous=True,never_complete=True,image_gen=True,first=False)
        self.turn(ORDER)
        self.quota.return_value=dict(role='agy',pool='Gemini Models',left=2,threshold=2)
        with patch.object(e,'verified',side_effect=AssertionError):
            call=self.turn('已存档 Work/file.blend，下一步复查表面。')
        self.assertEqual(call.args[0],'agy')
        self.assertTrue(call.args[1].startswith('【周限额保护'))
        self.assertFalse(call.kwargs['settings']['image_gen'])
        j=e.read()
        self.assertTrue(j['room']['image_gen'])
        self.assertEqual((j['state'],j['decision']),('idle','COMPLETE'))
        self.assertNotIn('quota_wrap',j)
        for path in ('dispatch/BOARD.md','summary.md'):
            self.assertIn('Work/file.blend',(e.directory(j)/path).read_text('utf8'))
        e.control(k,'configure',options=dict(quota_floor=0))
        self.quota.return_value=None
        e.control(k,'resume')
        self.turn(ORDER)
        self.assertEqual(e.read()['role'],'codex')

    def test_weekly_failure_and_timeout(self):
        k=self.cli(continuous=True,image_gen=True)
        self.quota.return_value=dict(role='codex',pool='Codex',left=0,threshold=2)
        for exc in (ValueError('quota exhausted'),c.patrol.Suspend('timeout',timeout=True)):
            def fail(*args,**kw):
                live=c.ACTIVE[kw['ticket']]['live']
                live.feed(dict(event='step_update',step_update=dict(step_index=1,text_delta='半截记录')))
                raise exc
            with patch.object(c,'ask',side_effect=fail) as ask:
                e.step()
                e.step()
                self.assertEqual(ask.call_count,1)
            j=e.read()
            self.assertEqual(j['state'],'idle')
            self.assertNotIn('retry_at',j)
            self.assertNotIn('quota_wrap',j)
            for path in ('dispatch/BOARD.md','summary.md'):
                text=(e.directory(j)/path).read_text('utf8')
                for key in ('半截记录','宿主交接记录','0%'): self.assertIn(key,text)
            e.control(k,'resume')

    def test_weekly_save_once(self):
        self.quota.side_effect=[None,None,dict(role='codex',pool='Codex',left=1,threshold=2)]
        j=self.simulate_work('quota',continuous=True)
        self.assertIn('quota_save',j)
        self.assertEqual(j['role'],'codex')
        self.assertEqual(j['turn_redirects'],0)
        saved=self.turn('saved')
        self.assertEqual(saved.kwargs['conversation'],'preserved')
        self.assertIn('立即保存',saved.args[1])
        self.assertIn('quota_wrap',e.read())
        self.assertEqual(self.turn('final').args[0],'agy')
        self.assertEqual(e.read()['state'],'idle')
        self.assertEqual(self.quota.call_count,3)

    def test_weekly_live(self):
        key=self.cli(continuous=True)
        self.assertEqual(e.read()['room']['quota_floor'],2)
        for n in (50,0,2):
            e.control(key,'reminder','focus',options=dict(quota_floor=n))
            self.assertEqual(e.read()['room']['quota_floor'],n)
        for n in (-1,51,True,3.5):
            with self.assertRaises(ValueError): e.control(key,'reminder',options=dict(quota_floor=n))
        self.assertEqual(e.read()['state'],'ready')

    def test_weekly_swapped_normal(self):
        self.cli(dispatcher='codex',continuous=False)
        self.quota.return_value=dict(role='agy',pool='Gemini',left=1,threshold=2)
        call=self.turn('总结交接\n[DISPATCH]')
        self.assertEqual(call.args[0],'codex')
        self.assertIn('本轮必须 COMPLETE',call.args[1])
        self.assertEqual(e.read()['state'],'idle')
