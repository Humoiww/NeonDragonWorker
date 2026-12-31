"""Read only the CLI model catalog and quota fields. Never persist account replies."""
import json
import math
import queue
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal, InvalidOperation
from adapters import clients as c

LEVELS = ('none','minimal','low','medium','high','xhigh','max','ultra')
LOCK = threading.Lock()
CACHE = {}
generation = 0


def invalidate():
    global generation
    generation += 1


def agy_models(raw):
    groups = {}
    for line in raw.splitlines():
        parts = line.split('\t')
        if len(parts)!=2: continue
        mid,name = (v.strip() for v in parts)
        if not mid or not name: continue
        match = re.search(r'\s+\((none|minimal|low|medium|high|xhigh|max|ultra)\)$',name,re.I)
        level = match[1].lower() if match else ''
        base = name[:match.start()] if match else name
        groups.setdefault(base,{})[level] = mid
    return [dict(name=k,variants={l:v[l] for l in ('',*LEVELS) if l in v}) for k,v in groups.items()]


def agy_usage(raw):
    rows=[]
    for line in raw.splitlines():
        parts=line.split('\t')
        if len(parts)!=4: continue
        group,window,percent,reset=[p.strip() for p in parts]
        if not re.fullmatch(r'\d+(?:\.\d+)?%',percent): continue
        try: stamp=int(datetime.fromisoformat(reset.replace('Z','+00:00')).timestamp()) if reset else None
        except (ValueError,OverflowError,OSError): stamp=None
        minutes={'Weekly Limit Remaining':10080,'Five Hour Limit Remaining':300}.get(window)
        rows.append(dict(group=group,minutes=minutes,label=window,left=min(100,float(percent[:-1])),reset=stamp))
    return rows


def fast_tier(model):
    """Expose only an advertised Fast tier. Never assume a fixed multiplier."""
    tiers=model.get('serviceTiers') or []
    tier=next((t for t in tiers if isinstance(t,dict) and t.get('id')=='priority'),None)
    if tier is None and 'fast' not in (model.get('additionalSpeedTiers') or []): return None
    description=str((tier or {}).get('description') or '')
    match=re.search(r'(?<![\d.])(\d+(?:\.\d+)?)\s*[x×]\s*(?:speed|速度|加速)',description,re.I)
    return dict(multiplier=match[1] if match else '',
                increased=bool(re.search(r'increased usage|增加用量|消耗更多',description,re.I)))


def codex_models(result):
    return [dict(id=m['id'],name=m.get('displayName') or m['id'],default=bool(m.get('isDefault')),
                 fast=fast_tier(m),effort=m.get('defaultReasoningEffort') or '',
                 levels=[v['reasoningEffort'] for v in m.get('supportedReasoningEfforts',[])
                         if v.get('reasoningEffort') in LEVELS])
            for m in result.get('data',[]) if m.get('id') and not m.get('hidden')]


def codex_usage(result):
    rates=result.get('rateLimits') or {}
    windows=[]
    for key in ('primary','secondary'):
        w=rates.get(key)
        if not w or w.get('usedPercent') is None: continue
        if isinstance(w['usedPercent'],bool): continue
        try: used=float(w['usedPercent'])
        except (TypeError,ValueError,OverflowError): continue
        if not math.isfinite(used) or used<0: continue
        windows.append(dict(label=key,left=max(0,100-used),
                            minutes=w.get('windowDurationMins'),reset=w.get('resetsAt')))
    credits=rates.get('credits') or {}
    balance=None
    if credits.get('unlimited'): balance='无限'
    elif credits.get('hasCredits') and credits.get('balance') is not None:
        try: balance=format(Decimal(str(credits['balance'])),'.2f')
        except InvalidOperation: pass
    return dict(windows=windows,plan=rates.get('planType'),credits=balance)


def rpc(p,models=True,usage=True,timeout=8):
    lines=queue.Queue()
    deadline=time.monotonic()+timeout
    def read():
        try:
            for line in p.stdout: lines.put(line)
        finally: lines.put(None)
    threading.Thread(target=read,daemon=True).start()
    def send(method,i=None,**params):
        msg=dict(jsonrpc='2.0',method=method,params=params)
        if i is not None: msg['id']=i
        p.stdin.write((json.dumps(msg)+'\n').encode())
        p.stdin.flush()
    def receive():
        while time.monotonic()<deadline:
            line=lines.get(timeout=max(0,deadline-time.monotonic()))
            if line is None: raise EOFError()
            try: obj=json.loads(line.decode('utf8',errors='replace'))
            except ValueError: continue
            if isinstance(obj,dict) and 'id' in obj and 'method' not in obj: return obj
        raise queue.Empty()
    result={}
    try:
        send('initialize',1,clientInfo=dict(name='ndw',version='1.0'))
        while True:
            msg=receive()
            if msg['id']==1: break
        if 'error' in msg: return result
        send('initialized')
        pending={}
        if models:
            pending[2]='models'
            send('model/list',2)
        if usage:
            pending[3]='usage'
            send('account/rateLimits/read',3)
        page=4
        seen=set()
        while pending:
            msg=receive()
            which=pending.pop(msg['id'],None)
            data=msg.get('result') or {}
            if which=='usage':
                result['usage']=codex_usage(data)
            elif which=='models':
                result.setdefault('models',[]).extend(codex_models(data))
                cursor=data.get('nextCursor')
                if cursor and cursor not in seen:
                    seen.add(cursor)
                    pending[page]='models'
                    send('model/list',page,cursor=cursor)
                    page+=1
    except (queue.Empty,EOFError,OSError,ValueError,TypeError,AttributeError):
        pass
    return result


def codex(models,usage):
    exe=c.binary('codex')
    if not exe: return {}
    p=subprocess.Popen([exe,'app-server'],env=c.environment(),stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL,start_new_session=c.os.name!='nt')
    try: return rpc(p,models,usage)
    finally:
        try: p.stdin.close()
        except OSError: pass
        c.terminate(p)
        p.wait(timeout=2)
        p.stdout.close()


def agy(command):
    exe=c.binary('agy')
    if not exe: return []
    p=subprocess.Popen([exe,command],env=c.environment(),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL,start_new_session=c.os.name!='nt')
    try: out,_=p.communicate(timeout=9)
    except subprocess.TimeoutExpired:
        c.terminate(p)
        p.wait(timeout=2)
        return []
    if p.returncode: return []
    return (agy_models if command=='models' else agy_usage)(out.decode('utf8',errors='replace'))


def get(force=False,*,usage_only=False):
    # Serialize refreshes across UI and scheduler, outside the job transaction.
    with LOCK:
        now=time.monotonic()
        version=generation
        models=not usage_only and (force or now>=CACHE.get('models_until',0))
        usage=force or now>=CACHE.get('usage_until',0) or version!=CACHE.get('generation')
        if usage_only and time.time()-CACHE.get('checked',0)>25: usage=True
        if models or usage:
            with ThreadPoolExecutor(max_workers=3) as pool:
                work={'codex':pool.submit(codex,models,usage)}
                if models: work['models']=pool.submit(agy,'models')
                if usage: work['usage']=pool.submit(agy,'usage')
                data={}
                for name,f in work.items():
                    try: data[name]=f.result()
                    except Exception: pass
            cx=data.get('codex',{})
            if models:
                CACHE.update(models=dict(agy=data.get('models',[]),codex=cx.get('models',[])),
                             models_until=now+300)
            if usage:
                CACHE.update(usage=dict(agy=data.get('usage',[]),codex=cx.get('usage',{})),
                             generation=version,usage_until=now+40,checked=time.time())
        return dict(models=CACHE.get('models',{}),usage=CACHE['usage'],checked=CACHE['checked'],
                    defaults={k:c.CFG.get(k,'') for k in ('agy_model','codex_model','agy_effort','codex_effort')})


def low_weekly_quota(settings,threshold):
    if threshold<=0: return None
    try:
        usage=get(usage_only=True)['usage']
        weekly=[w for w in usage.get('agy') or [] if w.get('minutes')==10080]
        model=(settings.get('agy_model') or '').lower()
        other='claude' in model or 'gpt' in model
        def pool(w):
            group=str(w.get('group','')).lower()
            if 'gemini' in group: return 'Gemini'
            if 'claude' in group or 'gpt' in group: return 'Claude/GPT'
            return ''
        target='Claude/GPT' if other else 'Gemini'
        # Never substitute a known opposite pool for a missing weekly window.
        if any(pool(w) for w in weekly): weekly=[w for w in weekly if pool(w)==target]
        candidates=[('agy',w.get('group') or target,w) for w in weekly]
        candidates.extend(('codex','Codex',w) for w in (usage.get('codex') or {}).get('windows',[])
                          if w.get('minutes')==10080)
        hits=[]
        for role,name,w in candidates:
            left=w.get('left')
            if type(left) in (int,float) and 0<=left<=threshold:
                hits.append(dict(role=role,pool=name,left=left,threshold=threshold))
        return min(hits,key=lambda h:h['left'],default=None)
    except (OSError,RuntimeError,ValueError,TypeError,KeyError,AttributeError,subprocess.SubprocessError,queue.Empty):
        return None


def quota_reason(hit):
    return f"{hit['role'].upper()} · {hit['pool']} 周剩余 {hit['left']:g}% ≤ {hit['threshold']}%"
