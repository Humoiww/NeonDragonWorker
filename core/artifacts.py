"""Collect only direct image children of the current AGY conversation."""
import os
import re
import shutil
import stat
from pathlib import Path
from urllib.parse import unquote

from core import room


def regular(p):
    s=p.lstat()
    return stat.S_ISREG(s.st_mode) and s.st_nlink==1 and not room.linked(p)


def scan(cid):
    if not isinstance(cid,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',cid):
        return {}
    if re.fullmatch(r'CON|PRN|AUX|NUL|(?:COM|LPT)[1-9]',cid,re.I): return {}
    result={}
    for product in ('antigravity-cli','antigravity'):
        try:
            d=Path.home()
            for part in ('.gemini',product,'brain',cid):
                d=d/part
                if room.linked(d) or not d.is_dir(): break
            else:
                if d.resolve()!=d: continue
                for p in d.iterdir():
                    try:
                        if p.suffix.lower() not in room.IMAGES or not regular(p): continue
                        s=p.stat()
                        if s.st_size: result[p]=(s.st_size,s.st_mtime_ns)
                    except OSError: continue
        except OSError: continue
    return result


def identical(f,old):
    while True:
        block=f.read(65536)
        if block!=old.read(65536): return False
        if not block: return True


def archive(src,base):
    if not base.is_dir() or base.resolve()!=base or room.linked(base): raise ValueError('房间目录异常')
    d=base
    for part in ('dispatch','generated'):
        d=d/part
        d.mkdir(exist_ok=True)
        if room.linked(d) or d.resolve()!=d or not d.is_dir(): raise ValueError('制品目录异常')
    stem=re.sub(r'[^\w.-]','_',src.stem)[:120].strip('.') or 'image'
    with src.open('rb') as f:
        if not regular(src) or not os.path.samestat(os.fstat(f.fileno()),src.lstat()):
            raise ValueError('制品文件已变化')
        for n in range(10000):
            dest=d/(stem+('_'+str(n) if n else '')+src.suffix)
            try: out=dest.open('xb')
            except FileExistsError:
                if not regular(dest): raise ValueError('制品目标不是普通文件')
                with dest.open('rb') as old:
                    if identical(f,old):
                        return dest
                f.seek(0)
                continue
            try:
                with out: shutil.copyfileobj(f,out)
            except OSError:
                dest.unlink(missing_ok=True)
                raise
            return dest
    raise ValueError('同名制品过多')


def pattern(p):
    # Include JSON-escaped Windows paths used in trace details.
    plain=p.as_posix()
    variants={plain,plain.replace('/','\\'),plain.replace('/','\\\\'),p.as_uri(),unquote(p.as_uri())}
    return re.compile(r'(?<![\w:/\\])(?:'+'|'.join(re.escape(v) for v in sorted(variants,key=len,reverse=True))+
                      r')(?![\w/\\])',re.I if os.name=='nt' else 0)


def insert(text,links):
    if not links: return text
    block='### 🎨 本轮生成视觉参考\n'+'\n'.join(links)+'\n\n'
    action,_=room.decision(text)
    pos=len(text)
    if action:
        brace=text.rfind('{')
        if brace>=0 and room.decision(text[brace:])[0]==action:
            pos=brace
            fence=re.search(r'(?i)\x60{3}(?:ndw-decision|json)?\s*\Z',text[:brace])
            if fence: pos=fence.start()
        else:
            pos=text.rstrip().rfind('\n')+1
    return text[:pos].rstrip()+'\n\n'+block+text[pos:]


def collect(base,cid,before,text,trace):
    links=[]
    paths=[]
    for src,stamp in scan(cid).items():
        rx=pattern(src)
        if before.get(src)==stamp and not rx.search(text) and not any(
                rx.search(str(step.get(k,''))) for step in trace for k in ('detail','output')):
            continue
        dest=archive(src,base)
        rel=dest.relative_to(base).as_posix()
        text=rx.sub(rel,text)
        for step in trace:
            for k in ('detail','output'):
                if isinstance(step.get(k),str): step[k]=rx.sub(rel,step[k])
        if rel not in paths:
            paths.append(rel)
            if not re.search(r'!\[[^\]\n]*\]\('+re.escape(rel)+r'\)',text):
                links.append(f'![{dest.name}]({rel})')
    for step in trace:
        if paths and step.get('kind')=='生图':
            existing=step.get('output','').splitlines()
            step['output']='\n'.join(dict.fromkeys(existing+paths))
            if step.get('state') in ('ACTIVE','finished'): step['state']='DONE'
    return insert(text,links)


def pasted_images(encoded):
    """Decode a bounded group of clipboard files. Never trust client filenames."""
    import base64
    if not isinstance(encoded,list) or len(encoded)>8: raise ValueError('每次最多粘贴 8 张图片')
    result=[]
    remaining=16*1024*1024
    for value in encoded:
        if not isinstance(value,str): raise ValueError('无效图片')
        data=base64.b64decode(value,validate=True)
        remaining-=len(data)
        if remaining<0: raise ValueError('图片合计不能超过 16 MB')
        if data.startswith(b'\x89PNG\r\n\x1a\n') and data[12:16]==b'IHDR' and b'IEND' in data[-12:]: ext='png'
        elif data.startswith(b'\xff\xd8\xff') and b'\xff\xd9' in data[-1024:]: ext='jpg'
        elif data.startswith((b'GIF87a',b'GIF89a')) and len(data)>13: ext='gif'
        elif data.startswith(b'RIFF') and data[8:15]==b'WEBPVP8': ext='webp'
        elif data.startswith(b'BM') and len(data)>=54: ext='bmp'
        else: raise ValueError('请粘贴有效的 PNG、JPEG、WebP、GIF 或 BMP 图片')
        result.append((ext,data))
    return result


def attach(base,text,images):
    if not images: return text
    import uuid
    dest=base.parent.parent
    if dest.resolve()!=dest: raise ValueError('运行库路径异常')
    for part in ('jobs',base.name,'dispatch','pasted'):
        dest=dest/part
        dest.mkdir(exist_ok=True)
        if room.linked(dest) or dest.resolve()!=dest: raise ValueError('粘贴目录异常')
    saved=[]
    try:
        for ext,data in images:
            p=dest/(uuid.uuid4().hex+'.'+ext)
            with p.open('xb') as f:
                saved.append(p)
                f.write(data)
    except OSError:
        for p in saved: p.unlink(missing_ok=True)
        raise
    return (text.rstrip()+'\n\n'+'\n'.join(f'![粘贴图片 {i}]({p.relative_to(base).as_posix()})'
                                         for i,p in enumerate(saved,1))).strip()
