"""Room policy, context discovery and isolated CLI inputs."""
import json, os, re, shutil, stat
from pathlib import Path
from urllib.parse import unquote, urlsplit

HEADINGS=('【本步单一目标】','【保护红线】','【根因定位与施工要求】','【必交验收证据】')
ACTIONS=('DISPATCH','ASK_USER','MILESTONE','COMPLETE')
IMAGES={'.png':'png','.jpg':'jpeg','.jpeg':'jpeg','.gif':'gif','.webp':'webp','.bmp':'bmp'}


def decision(text):
    tail=text.strip().rstrip(chr(96)).strip()
    m=re.search(r'\{\s*"action"\s*:\s*"(\w+)"(?:\s*,\s*"summary"\s*:\s*"(?:[^"\\]|\\.)*")?\s*,?\s*\}$',tail,re.S|re.I)
    start=tail.rfind('{') if not m else m.start()
    if start>=0:
        try:
            obj=json.loads(re.sub(r',\s*}$','}',tail[start:]))
            action=str(obj.get('action','')).strip().upper()
            if action in ACTIONS: return action,str(obj.get('summary',''))[:500]
        except (ValueError,AttributeError,RecursionError): pass
    m=re.search(r'(?im)^(?:[-*#\s]*)(?:[\[【<]*\s*(?:ndw(?:[-_]decision)?|action|决策)\s*[\]】>:：= -]*\s*)?[\[【<]*(DISPATCH|ASK_USER|MILESTONE|COMPLETE)[\]】>*]*(?:\s*[:：| -]\s*([^\n]*))?\s*\Z',tail)
    return (m[1].upper(),(m[2] or '')[:500]) if m else ('','')


def contract(text):
    for h in HEADINGS:
        _,found,text=text.partition(h)
        if not found or not text.split('【',1)[0].split(chr(96)*3,1)[0].strip(' \t\r\n*：:'): return False
    return True


def discover(folder):
    root=Path(folder).resolve(strict=True)
    if not root.is_dir() or not Path(folder).is_absolute(): raise ValueError('请选择有效项目目录')
    home=Path.home()
    try: home=home.resolve()
    except OSError: pass
    rules={}
    skills={}
    def scan(base,glob=False):
        for name in ('AGENTS.md','CLAUDE.md','GEMINI.md','doc/README.md'):
            f=base/name
            try:
                if not f.is_file(): continue
                path=str(f.resolve())
                size=f.stat().st_size
                with f.open('rb') as stream: stream.read(1)
                rules[path]=dict(path=path,size=size,checked=name!='doc/README.md')
            except OSError:
                continue
        for sub in (['skills'] if glob else ['.agents/skills','.agent/skills']):
            try:
                candidates=sorted((base/sub).glob('*/SKILL.md'))
            except OSError:
                continue
            for f in candidates:
                try:
                    if not f.is_file(): continue
                    path=str(f.resolve())
                    header=f.read_text('utf-8-sig',errors='replace').split('---',2)
                except OSError:
                    continue
                meta={}
                if len(header)==3 and not header[0].strip():
                    for k,v in re.findall(r'(?m)^(name|description):[ \t]*([^\n]*(?:\n[ \t]+[^\n]*)*)',header[1]):
                        meta[k]=' '.join(v.strip(' \n\t>|"\'-').split())
                skills[path]=dict(path=path,name=meta.get('name') or f.parent.name,description=meta.get('description',''))
    for base in (root,*root.parents):
        scan(base)
        if base==home: break
    for base in (home/'.codex',home/'.gemini/config'): scan(base,True)
    suggestions=[]
    for name in ('Models','References','Views'):
        try:
            if (root/name).is_dir() and not linked(root/name): suggestions.append(name)
        except OSError: continue
    return dict(rules=list(rules.values()),skills=list(skills.values()),protected=suggestions)


LIMITS={'patrol_mins':(20,2,120),'patrol_steps':(100,20,1000),'patrol_idle':(5,1,60),
        'patrol_redirects':(2,0,5),'patrol_rounds':(3,1,10),'quota_floor':(2,0,50)}


def limit_value(name,value):
    _,low,high=LIMITS[name]
    if type(value) is not int or not low<=value<=high: raise ValueError(f'{name} 须为 {low}–{high} 的整数')
    return value


def defaults(cfg):
    cfg.setdefault('continuous',False)
    cfg.setdefault('never_complete',True)
    cfg.setdefault('agy_reminder','')
    cfg.setdefault('image_gen',False)
    cfg.setdefault('patrol',True)
    cfg.setdefault('protected',[])
    for name,(value,_,_) in LIMITS.items(): cfg.setdefault(name,value)


def protected_path(folder,name):
    root=Path(folder).resolve()
    path=root
    for part in name.replace('\\','/').split('/'):
        if not part or part in ('.','..') or any(c in part for c in ':*?"<>|\0') or part.endswith((' ','.')):
            raise ValueError('保护路径须为项目内相对路径')
        path=path/part
        if path.is_symlink() or (path.exists() and linked(path)): raise ValueError('保护路径不能包含链接')
    if path.resolve()!=path or not path.is_relative_to(root): raise ValueError('保护路径越界')
    return path


def reminder(value):
    if not isinstance(value,str) or len(value)>1500 or '\x00' in value:
        raise ValueError('每轮提醒限 1500 字')
    return value.strip()


def options(folder,values=None):
    v=values or {}
    d=v.get('dispatcher','agy')
    cap=int(v.get('cap',12))
    if d not in ('agy','codex') or cap<1: raise ValueError('角色或交接上限无效')
    out=dict(dispatcher=d,cap=cap,first=v.get('first',True) is True,
             milestone=v.get('milestone',True) is True,network=v.get('network') is True)
    defaults(out)
    if type(v.get('continuous',True)) is not bool: raise ValueError('持续模式开关无效')
    out['continuous']=v.get('continuous',True)
    if type(v.get('never_complete',True)) is not bool: raise ValueError('持续打磨开关无效')
    out['never_complete']=v.get('never_complete',True)
    out['agy_reminder']=reminder(v.get('agy_reminder',''))
    if type(v.get('image_gen',False)) is not bool: raise ValueError('生图开关无效')
    out['image_gen']=v.get('image_gen',False)
    if not isinstance(v.get('patrol',True),bool): raise ValueError('巡检开关无效')
    out['patrol']=v.get('patrol',True)
    for name,(default,low,high) in LIMITS.items():
        out[name]=limit_value(name,v.get(name,default))
    paths=v.get('protected',[])
    if not isinstance(paths,list): raise ValueError('保护路径格式错误')
    for name in paths:
        if not isinstance(name,str): raise ValueError('保护路径格式错误')
        name=name.strip().replace('\\','/').rstrip('/')
        protected_path(folder,name)
        if name not in out['protected']: out['protected'].append(name)
    for kind in ('rules','skills','refs'):
        paths=v.get(kind,[])
        if kind=='rules' and kind not in v:
            paths=[r['path'] for r in discover(folder)['rules'] if r['checked']]
        if not isinstance(paths,list): raise ValueError('无效挂载列表')
        out[kind]=[]
        for value in paths:
            p=Path(value)
            if not p.is_absolute() or (not p.is_dir() if kind=='refs' else not p.is_file()):
                raise ValueError('找不到挂载路径 '+str(p))
            p=p.resolve()
            if kind=='skills' and p.name.lower()!='skill.md': raise ValueError('请选择 SKILL.md')
            if str(p) not in out[kind]: out[kind].append(str(p))
    return out


def linked(p):
    return p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT


def files(root,data):
    def fail(err): raise err
    for base,dirs,names in os.walk(root,onerror=fail):
        b=Path(base)
        dirs[:]=[n for n in dirs if n not in {'.git','__pycache__','node_modules'} and b/n!=data and not linked(b/n)]
        for n in names:
            p=b/n
            if not linked(p) and p.is_file(): yield p


def snapshot(root,data,protected=()):
    out={}
    if protected:
        def fail(err): raise err
        for name in protected:
            path=protected_path(root,name)
            if not path.exists(): continue
            s=path.stat()
            out[name]=(s.st_size,s.st_mtime_ns)
            if path.is_file(): continue
            for base,dirs,names in os.walk(path,onerror=fail):
                for entry in dirs+names:
                    p=Path(base)/entry
                    if linked(p): raise ValueError('保护目录含链接 '+str(p))
                    s=p.stat()
                    out[p.relative_to(root).as_posix()]=(s.st_size,s.st_mtime_ns)
        return out
    for p in files(root,data):
        s=p.stat()
        out[str(p.relative_to(root))]=(s.st_size,s.st_mtime_ns)
    return out


def mirror_dispatch(src,dst,data,stop):
    """Refresh a detached input tree. Never follow links from a previous turn."""
    if dst.resolve()!=dst: raise ValueError('挂载目录异常')
    dst.mkdir(parents=True,exist_ok=True)
    for root,dirs,names in os.walk(dst,topdown=True):
        for n in names+dirs:
            path=Path(root)/n
            if linked(path): raise ValueError('挂载副本含链接，请检查 '+str(path))
            original=src/path.relative_to(dst)
            if path.is_file() and (not original.is_file() or original.resolve()!=original):
                path.unlink()
    for root,_,_ in os.walk(dst,topdown=False):
        path=Path(root)
        if path!=dst and not any(path.iterdir()): path.rmdir()
    for p in files(src,data):
        if stop.is_set(): raise InterruptedError()
        f=dst/p.relative_to(src)
        if f.is_file():
            a,b=p.stat(),f.stat()
            if b.st_nlink!=1: raise ValueError('副本包含硬链接')
            if (a.st_size,a.st_mtime_ns)==(b.st_size,b.st_mtime_ns): continue
        f.parent.mkdir(exist_ok=True,parents=True)
        tmp=f.with_name('.ndw-'+os.urandom(8).hex())
        try:
            shutil.copy2(p,tmp)
            tmp.replace(f)
        finally: tmp.unlink(missing_ok=True)


def prepare(j,base,data,stop,write):
    cfg=j['room']
    dispatch=base/'dispatch'
    cache=base/'inputs'
    for path in (base,dispatch,cache):
        if path.resolve()!=path: raise ValueError('房间目录不能使用链接')
        path.mkdir(exist_ok=True)
    for name in ('BOARD.md','PLAN.md'):
        if not (dispatch/name).exists(): write(dispatch/name,'# '+name[:-3]+'\n')
        if linked(dispatch/name): raise ValueError('计划文件不能使用链接')
    # --add-dir can grant writes. Declare external roots as read-only sources,
    # never enumerate their contents or grant extra writable workspace roots.
    skills=[]
    for value in cfg['skills']:
        p=Path(value)
        skills.append(f'## 只读技能 {p.parent}\n'+p.read_text('utf-8-sig'))
    for value in cfg['refs']:
        skills.append('## 只读参考目录 '+value)
    write(dispatch/'SKILLS.md','\n\n'.join(skills))
    write(dispatch/'RULES.md','\n\n'.join('## '+p+'\n'+Path(p).read_text('utf-8-sig') for p in cfg['rules']))
    target=Path(j['folder'])
    reviewing=j['role']==cfg['dispatcher']
    writable=not reviewing and j['access']=='workspace-write'
    if writable and (data.is_relative_to(target) or target.is_relative_to(data)):
        raise ValueError('读写项目与 Worker 运行库必须分离')
    if not reviewing:
        # A detached dispatch prevents writable --add-dir grants to the original.
        copy=cache/'dispatch'
        mirror_dispatch(dispatch,copy,data,stop)
        dispatch=copy
    j.update(project=str(target),dispatch=str(dispatch))
    codex_dispatch=reviewing and j['role']=='codex'
    cwd=dispatch if codex_dispatch else target
    access='workspace-write' if codex_dispatch or writable else 'read-only'
    mounts=[str(dispatch)]
    if j['role']=='agy' and access=='read-only':
        mounts.extend(str(Path(f).parent) for f in cfg['skills'])
        mounts.extend(cfg['refs'])
    return str(cwd),access,list(dict.fromkeys(mounts))


def clean_room(folder):
    """Validate both owned trees before touching either one."""
    def fail(err): raise err
    trees=[]
    for name in ('dispatch','inputs'):
        root=folder/name
        try: root.lstat()
        except FileNotFoundError: continue
        if linked(root) or root.resolve()!=root or not root.is_dir():
            raise ValueError('房间子目录异常，取消删除')
        for base,dirs,names in os.walk(root,onerror=fail):
            if any(linked(Path(base)/n) for n in dirs+names):
                raise ValueError('房间包含链接，取消删除')
        trees.append(root)
    def on_error(fn,path,exc):
        # Windows copies can inherit the read-only attribute from .blend assets.
        p=Path(path)
        if (os.name!='nt' or not isinstance(exc[1],PermissionError) or
                fn not in (os.remove,os.unlink) or linked(p) or p.stat().st_nlink!=1):
            raise exc[1]
        p.chmod(stat.S_IWRITE)
        fn(path)
    for root in trees: shutil.rmtree(root,onerror=on_error)
    for name in ('context.md','summary.md','transcript.md'):
        (folder/name).unlink(missing_ok=True)
    if folder.is_dir() and not any(folder.iterdir()): folder.rmdir()


def media(j,base,value):
    if not j['id'] or base.resolve()!=base: raise ValueError()
    if value.lower().startswith('file:'):
        u=urlsplit(value)
        if u.netloc: raise ValueError()
        value=re.sub(r'^/([A-Za-z]:/)',r'\1',unquote(u.path))
    value=value.replace('\\','/')
    if not value or value.startswith('//') or '..' in value.split('/') or ':' in re.sub('^[a-zA-Z]:/','',value):
        raise ValueError('路径不合法')
    project=Path(j['folder'])
    if not project.is_absolute(): raise ValueError()
    roots=[base] if j['mode']=='demo' or value.removeprefix('./').startswith(('dispatch/generated/','dispatch/pasted/')) else [project,base]
    for root in roots:
        if root.resolve()!=root: continue
        p=(root/value).resolve()
        if p.is_relative_to(base.parent.parent) and not p.is_relative_to(base): continue
        if p.is_relative_to(root) and p.suffix.lower() in IMAGES and p.is_file():
            return p,'image/'+IMAGES[p.suffix.lower()]
    raise ValueError('图片不在房间目录中或格式不支持')




