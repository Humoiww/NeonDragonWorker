"""Normalize public CLI events. Never forward opaque or private reasoning payloads."""
import json
import time
import re
from copy import deepcopy
from threading import RLock

def scrub(s):
    s=re.sub(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*\x07)', '', str(s))
    s=re.sub(r'(?i)(?:[\w-]{0,40}(?:api[_-]?key|token|password|secret|cookie|authorization)["\s:=]+|bearer\s+)[^\n]+','[已隐藏]',s)
    return re.sub(r'(?:sk-|AIza|ya29\.)[\w.-]+|[\w.+-]{1,100}@[\w.-]+|[A-Za-z0-9+/]{512,}={0,2}', '[已隐藏]',s)

def describe(value):
    if not isinstance(value,str): value=json.dumps(value,ensure_ascii=False)
    text=scrub(value)
    return text if len(text)<=4000 else text[:2000]+'\n…输出节选…\n'+text[-2000:]

def exit_code(code,output):
    matches=re.findall(r'Command exited with code\s+(-?\d+)\b',str(output),re.I)
    if isinstance(code,str) and re.fullmatch(r'-?\d+',code): code=int(code)
    if matches and code in (None,0): return int(matches[-1])
    return code


class Live:
    def __init__(self):
        self.lock=RLock()
        self.started_at=self.last_event_at=time.monotonic()
        self.steps=[]
        self.rev=0
        self.cid=''
        self.action='连接中'
        self.messages={}
        self.index={}
        self.attempt=0
        self.pending_images=set()

    def touch(self):
        with self.lock: self.last_event_at=time.monotonic()

    def reset_attempt(self,attempt):
        with self.lock:
            self.started_at=self.last_event_at=time.monotonic()
            self.steps.clear()
            self.index.clear()
            self.messages.clear()
            self.pending_images.clear()
            self.cid=''
            self.action='连接中'
            self.attempt=attempt
            self.rev+=1

    def telemetry(self,since_step=0):
        with self.lock:
            now=time.monotonic()
            n=len(self.steps)
            def compact(row,width):
                out={k:str(row[k])[:24] for k in ('kind','title','state') if k in row}
                if 'code' in row: out['code']=row['code']
                for k in ('detail','output'):
                    if row.get(k): out[k]=row[k][:width] if k=='detail' else row[k][-width:]
                return out
            active=next((compact(x,200) for x in reversed(self.steps)
                         if x['kind'] in ('命令','工具','查看','生图') and x.get('code') is None
                         and x['state'].lower() not in ('done','finished','completed','success','succeeded','failed','cancelled','error')),None)
            partial=next(reversed(self.messages.values()),'')
            progress=next((x.get('detail','') for x in reversed(self.steps) if x['kind']=='进度' and x.get('detail')),'')
            data=dict(elapsed_sec=int(now-self.started_at),idle_sec=int(now-self.last_event_at),
                      step_count=n,new_steps=max(0,n-since_step),active=active,
                      partial=scrub(partial[-350:]),progress=progress[-150:])
            for width in (60,32,16,8):
                data['recent']=[compact(x,width) for x in self.steps[-25:]]
                if len(json.dumps(data,ensure_ascii=False,separators=(',',':')))<=3500: return data
            # Preserve 25 rows even when keys and escaped text dominate the budget.
            data['recent']=[[str(x.get(k,''))[:n] for k,n in
                             zip(('kind','title','state','code','detail','output'),(5,14,10,5,10,10))]
                            for x in self.steps[-25:]]
            data['columns']='kind,title,state,code,detail,output'
            return data

    def snapshot(self):
        with self.lock:
            return dict(steps=deepcopy(self.steps),rev=self.rev,cid=self.cid,
                        text='\n\n'.join(self.messages.values()),current_action=self.action)

    def step(self,key,kind,title,detail='',state='',output='',code=None):
        pos=self.index.get(key)
        if pos is None or key is None:
            pos=len(self.steps)
            self.index[key]=pos
            self.steps.append({})
        row=self.steps[pos]
        row.update(kind=kind,title=describe(title),state=describe(state))
        if detail: row['detail']=describe(detail)
        if output: row['output']=describe(output)
        if code is not None: row['code']=code
        self.action=kind

    def image_result(self,text,final=False):
        # invoke_subagent DONE acknowledges launch. Its path arrives later.
        if not self.pending_images: return
        paths=re.findall(r'(?:file:///|[A-Za-z]:[\\/]|/)[^\n\x60<>"]*?\.(?:png|jpe?g|webp|gif|bmp)\b',str(text),re.I)
        if not paths and not final: return
        for key in self.pending_images:
            self.step(key,'生图','🎨 Nano Banana · image-generator',
                      state='DONE' if paths else 'finished',output='\n'.join(paths))
        self.pending_images.clear()

    def feed(self,o):
        with self.lock:
            self.last_event_at=time.monotonic()
            self.rev+=1
            event=o.get('event') or o.get('type') or ''
            data=o.get(event)
            d=data if isinstance(data,dict) else o
            cid=(o.get('thread_id') if event=='thread.started' else '') or o.get('conversation_id') or d.get('conversation_id')
            if isinstance(cid,str) and cid: self.cid=cid
            if event in ('init','thread.started','turn.started'):
                self.step(None,'连接','开始发言' if event=='turn.started' else '会话已连接')
                return
            if event=='result':
                self.image_result(d.get('response',''),final=True)
            if event=='result' or not event:
                return d
            if event in ('turn.failed','error','turn.completed'):
                if event!='turn.completed': self.step(None,'错误','调用异常',d.get('message') or d.get('error'))
                return
            i=o.get('item') or d
            typ=str(i.get('step_type') or i.get('type') or event).lower()
            idx=i.get('id',i.get('step_index'))
            key=(self.attempt,idx) if idx is not None else None
            state=i.get('state') or i.get('status') or event.split('.')[-1]
            if any(t in typ for t in ('reason','thought','thinking','analysis')):
                # Codex reasoning items are public summaries; ignore raw/private variants.
                summary=i.get('summary') or i.get('reasoning_summary')
                if typ=='reasoning' and event.startswith('item.'): summary=summary or i.get('text')
                if summary: self.step(key,'进度','推理摘要',summary,state)
                return
            tool=i.get('tool_info') or i.get('tool_call') or {}
            name=i.get('tool_name') or tool.get('name') or i.get('tool')
            agents=(i.get('subagent_info') or {}).get('subagents',[])
            images=[a for a in agents if isinstance(a,dict) and a.get('type_name')=='image-generator']
            if images or name in ('generate_image','image-generator') or typ in ('generate_image','image_generation'):
                brief='\n'.join(str(a.get('initial_prompt','')) for a in images) or tool.get('arguments') or i.get('input') or i.get('arguments')
                output=i.get('output') or i.get('result') or tool.get('output')
                if images and key and not i.get('error') and not tool.get('error'):
                    if str(state).lower() in ('done','completed') and not output:
                        self.pending_images.add(key)
                        state='ACTIVE'
                    elif str(state).lower() in ('failed','cancelled','error'):
                        self.pending_images.discard(key)
                self.step(key,'生图','🎨 Nano Banana · image-generator',brief,
                          'failed' if i.get('error') or tool.get('error') else state,output)
                return
            if name or 'command' in typ or 'image' in typ or typ in ('file_change','web_search','mcp_tool_call','tool_call','tool_result'):
                args=(tool.get('parameters') or tool.get('arguments') or tool.get('input') or i.get('input') or i.get('parameters') or
                      i.get('arguments') or i.get('command') or i.get('changes') or i.get('query') or i.get('path'))
                output=(i.get('aggregated_output') or i.get('output') or tool.get('output') or
                        i.get('result') or i.get('stdout') or i.get('error'))
                if i.get('stderr'): output=str(output or '')+'\n'+str(i['stderr'])
                kind='工具'
                if 'command' in typ or re.search('bash|command|shell',str(name),re.I): kind='命令'
                elif typ=='file_change': kind='文件变更'
                elif re.search('read|view|search|list|grep|glob',str(name or typ),re.I): kind='查看'
                label=str(name or typ)
                code=i.get('exit_code',tool.get('exit_code'))
                if kind=='命令': code=exit_code(code,output)
                if i.get('error') or tool.get('error'): state='failed'
                self.step(key,kind,label,args,state,output,code)
                return
            text=i.get('text_delta') or i.get('text') or i.get('response')
            if isinstance(text,str) and text:
                k=key or (self.attempt,'body')
                self.messages[k]=(self.messages.get(k,'') if i.get('text_delta') else '')+text
                self.image_result(self.messages[k])
                self.step(k,'说明','公开发言',state=state)
                self.action='撰写回复'
            elif event.startswith('item.') or event=='step_update':
                self.step(key,'进度',typ,state=state)

    def trace(self):
        with self.lock:
            rows=deepcopy(self.steps)
            for k,text in self.messages.items():
                if k in self.index: rows[self.index[k]]['detail']=text
            return rows



