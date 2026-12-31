'use strict'
const $=id=>document.getElementById(id)
const make=(tag,cls='',text='')=>{
 const el=document.createElement(tag)
 if(cls)el.className=cls
 if(text)el.textContent=text
 return el
}
function button(text,cls,fn){
 const b=make('button',cls,text)
 b.type='button';b.onclick=fn
 return b
}
function set(id,value){if($(id).textContent!==value)$(id).textContent=value}
function show(id,on){$(id).hidden=!on}
const states={running:['运行中','good'],idle:['已完工','done'],awaiting_user:['请示群主','warn'],ready:['准备中','good'],calling:['运行中','good'],waiting:['等待交接','warn'],paused:['已暂停','warn'],failed:['异常','bad'],stopped:['已停止',''],done:['已完成','done'],held:['待确认','warn']}
const names={agy:'AGY',codex:'Codex',user:'用户要求',system:'系统'}
const modes={cli:'双模型自动协作',desktop:'桌面交接',demo:'本地演示'}
const running=j=>['ready','calling','waiting','running'].includes(j?.state)
const write=j=>j.access==='workspace-write'
const tidy=s=>s.replace(/^[\s"']+|[\s"']+$/g,'')
const mobile=matchMedia('(max-width:1000px)')
let token='',selected='',job=null,active='',cursor=0,entries=[],turn=1,tab='feed',reverse=false,epoch=0
let busy=false,loading=false,again=false,online=false,toastTimer,viewKey='',cardKey='',held=false
let recent=[],turnLabel=''
try{recent=JSON.parse(localStorage.getItem('ndw-folders')||'[]').filter(x=>typeof x==='string')}catch{}
function toast(msg,error=false){
 set('toast',msg);$('toast').className=error?'err':'';show('toast',true)
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>show('toast',false),error?6000:2600)
}
async function api(url,data){
 const r=await fetch(url,data===undefined?{}:{method:'POST',headers:{'X-Worker':token,'Content-Type':'application/json'},body:JSON.stringify(data)})
 const value=await r.json()
 if(!r.ok)throw Error(value.error||'请求失败，请刷新页面重试')
 return value
}
function ask(title,body,yes){
 const d=$('confirm')
 set('question',title);set('detail',body);set('yes',yes)
 $('yes').className='danger';d.returnValue='cancel'
 return new Promise(resolve=>{d.onclose=()=>resolve(d.returnValue==='yes');d.showModal()})
}
async function copy(text,label="已复制"){
 try{await navigator.clipboard.writeText(text);toast(label)}
 catch{toast('复制失败，请选中文字后按 Ctrl+C',true)}
}
function drawer(open){
 document.body.classList.toggle('drawer',open&&mobile.matches)
 show('shade',open&&mobile.matches)
}
$('menu').onclick=()=>mobile.matches?drawer(true):document.body.classList.toggle('fold')
$('closeSide').onclick=()=>mobile.matches?drawer(false):document.body.classList.add('fold')
$('shade').onclick=()=>drawer(false)
mobile.onchange=()=>drawer(false)
document.addEventListener('keydown',e=>{if(e.key==='Escape')drawer(false)})
let catalog={models:{agy:[],codex:[]},usage:{},defaults:{}}
let loginState={},quotaVersion,fetching=false,queuedFetch=0,dirty=false,draft=null,editing=''
const levels={none:'None 关闭',minimal:'Minimal 最少',low:'Low 轻量快速',medium:'Medium 均衡',high:'High 深度推理',xhigh:'XHigh 极高推理',max:'Max 最大强度',ultra:'Ultra 超高强度'}
const agyDefaults=['low','medium','high','xhigh','max']
const poolName=name=>/gemini/i.test(name)?'Gemini':/claude/i.test(name)?'Claude/GPT':name
const windowName=(w,short=false)=>w.minutes===300?(short?'5h':'5 小时'):w.minutes===10080?(short?'周':'本周'):w.minutes?w.minutes+' 分钟':w.label
const tone=n=>n>30?'safe':n>=10?'caution':'critical'
const localTime=n=>new Date(n*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})
function quotas(){
 const details=$('usageDetails'),u=catalog.usage
 details.replaceChildren()
 for(const role of ['agy','codex']){
  const ag=role==='agy',el=$(role),login=loginState[role]||'检测中'
  const rows=ag?u.agy||[]:u.codex?.windows||[]
  const main=ag?rows.filter(w=>poolName(w.group)==='Gemini').sort((a,b)=>a.minutes-b.minutes):rows
  const led=login==='已登录'?'green':/超时|检测中/.test(login)?'':'red'
  el.replaceChildren(make('i','led '+led),make('b','',names[role]))
  el.title=login+(led==='red'?' · 请运行 '+role+' login':' · 点击查看额度详情')
  if(!main.length)el.append(make('span','',catalog.checked?'额度暂不可用':'查询中'))
  else{
   if(ag)el.append(make('span','','Gemini'))
   for(const w of main)el.append(make('span',tone(w.left),windowName(w,true)+(ag?' ':'剩余 ')+w.left+'%'))
  }
  const credits=!ag&&u.codex?.credits!=null?'Credits '+u.codex.credits:''
  if(credits)el.append(make('span','',credits))
  const section=make('section')
  section.append(make('h3','',names[role]+' · '+login+(!ag&&u.codex?.plan?' · '+u.codex.plan:'')+(credits?' · '+credits:'')))
  if(led==='red')section.append(make('code','',role+' login'))
  if(!rows.length)section.append(make('p','muted','额度暂不可用'))
  for(const w of rows){
   const line=make('div','row wrap')
   const meter=make('progress',tone(w.left))
   meter.max=100;meter.value=w.left
   const title=(ag?poolName(w.group):w.label)+' · '+windowName(w)+'剩余'
   meter.setAttribute('aria-label',title)
   line.append(make('span','',title),make('b',tone(w.left),w.left+'%'))
   section.append(line,meter,make('div','muted',w.reset?'重置时间 '+localTime(w.reset):'未提供重置时间'))
  }
  details.append(section)
 }
 details.append(make('div','muted',catalog.checked?'本地时间 · 最近查询 '+localTime(catalog.checked):'正在读取本机 CLI'))
}
for(const id of ['agy','codex'])$(id).onclick=()=>$('usagePanel').showModal()
$('dismiss').onclick=()=>$('usagePanel').close()
async function loadCatalog(force=false){
 if(fetching){queuedFetch=Math.max(queuedFetch,force?2:1);return}
 fetching=true
 try{
  const data=await api('/catalog'+(force?'?refresh=1':''))
  const changed=JSON.stringify(data.models)!==JSON.stringify(catalog.models)
  catalog=data
  if(changed||force||!$('initialModels').children.length){
   buildModels('initial',dirty?readModels('initial'):null)
   if($('modelDialog').open&&job?.id===editing){
    const saved=readModels('edit')
    buildModels('edit',saved)
   }
   updateLabels()
  }
 }catch{catalog.usage={};catalog.checked=Date.now()/1000}
 finally{
  quotas();fetching=false
  if(queuedFetch){const next=queuedFetch;queuedFetch=0;loadCatalog(next===2)}
 }
}
async function health(force=false){
 $('refresh').disabled=true
 try{
  const h=api('/health'+(force?'?refresh=1':'')).then(v=>{loginState=v;quotas()})
  await Promise.all([h,loadCatalog(force)])
  if(force)toast('已刷新登录、模型和额度')
 }catch{toast('登录状态检查失败',true)}finally{$('refresh').disabled=false}
}
$('refresh').onclick=()=>health(true)

function modelLabel(role,mid,effort){
 const ag=role==='agy'
 const model=ag?catalog.models.agy.find(m=>Object.values(m.variants).includes(mid)):catalog.models.codex.find(m=>m.id===mid)
 const name=model?.name||mid||'CLI 默认'
 const level=effort||(ag&&mid&&model?Object.keys(model.variants).find(k=>model.variants[k]===mid):'')
 return name+(level?' ('+(ag?(levels[level]?.split(' ')[0]||level):level)+')':'')
}
function fastLabel(model){
 return 'Fast'+(model?.fast?.multiplier?' · '+model.fast.multiplier+'×':'')
}
function buildModels(prefix,values=null){
 const holder=$(prefix+'Models'),cfg=values||catalog.defaults
 holder.replaceChildren()
 for(const role of ['agy','codex']){
  const ag=role==='agy',items=catalog.models[role],base=make('select'),effort=make('select')
  const group=make('div','modelGroup '+role)
  const id=prefix+role
  base.id=id+'Model';effort.id=id+'Effort'
  for(const [name,control] of [['模型',base],['思考强度',effort]]){
   const label=make('label','',names[role]+' '+name)
   label.htmlFor=control.id;label.append(control);group.append(label)
  }
  const speed=make('select'),help=make('small','speedInfo')
  if(!ag){
   speed.id=id+'Speed'
   const label=make('label','speedLabel','Codex 推理速度')
   label.htmlFor=speed.id;label.append(speed);group.append(label,help)
  }
  function syncSpeed(model,initial){
   speed.replaceChildren(new Option('标准速度','default'))
   const chosenFast=initial&&cfg.codex_service_tier==='priority'
   if(model?.fast||chosenFast)speed.add(new Option(model?.fast?fastLabel(model):'Fast · 已保存，待核实','priority',false,chosenFast))
   speed.disabled=!model?.fast&&!chosenFast
   const explain=()=>{
    help.textContent=!model?.fast?(chosenFast?'暂未确认此模型的加速支持，可切回标准速度。':!base.value?'选择具体模型后查看加速档位。':!model?'模型目录暂不可用，请刷新。':'该模型未提供加速档位。'):
     fastLabel(model)+(model.fast.increased?' · 会增加额度消耗':' · 用量以实际计费为准')
    help.classList.toggle('fastOn',speed.value==='priority')
   }
   speed.onchange=()=>{explain();if(prefix==='initial')dirty=true}
   explain()
  }
  base.add(new Option('CLI 默认设置',''))
  const chosen=cfg[role+'_model']||(!values&&!ag?items.find(m=>m.default)?.id:'')||''
  let match=false
  for(const m of items){
   const selected=ag?Object.values(m.variants).includes(chosen):chosen===m.id
   base.add(new Option(m.name,ag?m.name:m.id,false,selected))
   if(selected)match=true
  }
  if(chosen&&!match)base.add(new Option(chosen+' · 已保存',chosen,false,true))
  function sync(initial){
   effort.replaceChildren()
   const m=items.find(x=>(ag?x.name:x.id)===base.value)
   if(!ag)syncSpeed(m,initial)
   const preferred=initial?cfg[role+'_effort']:''
   let list=ag?(m?Object.keys(m.variants):agyDefaults):(m?.levels||Object.keys(levels))
   const auto=ag&&m&&list.length===1&&list[0]===''
   effort.disabled=!!auto
   if(auto)effort.add(new Option('内置自动调度',''))
   else{
    if(!m||!list.length)effort.add(new Option('CLI 默认设置',''))
   if(ag&&!m&&base.value){
     list=[];effort.disabled=true
     effort.options[0].text='使用已保存模型档位'
    }
    if(!ag&&!m&&!base.value){list=[];effort.disabled=true}
    for(const l of list)effort.add(new Option(levels[l]||l,l))
    const exact=ag&&m&&initial?list.find(l=>m.variants[l]===chosen):null
    const level=exact||preferred||m?.effort||(!m?'':list.includes('medium')?'medium':list[0])
    if(list.includes(level))effort.value=level
    else if(!m&&preferred&&base.value)effort.add(new Option(levels[preferred]||preferred,preferred,false,true))
   }
   base.resolve=()=>ag&&m?m.variants[effort.value]:base.value
  }
  sync(true)
  if(prefix==='edit'){
   base.original=cfg[role+'_model']||''
   effort.original=cfg[role+'_effort']||''
  }
  base.onchange=()=>{delete base.original;delete effort.original;sync(false);if(prefix==='initial')dirty=true}
  effort.onchange=()=>{delete effort.original;if(ag)delete base.original;if(prefix==='initial')dirty=true}
  group.hidden=ag&&(prefix==='initial'?$('mode').value:job.mode)==='desktop'
  holder.append(group)
 }
}
function readModels(prefix){
 const out={}
 for(const role of ['agy','codex']){
  const model=$(prefix+role+'Model'),effort=$(prefix+role+'Effort')
  out[role+'_model']=model.original??model.resolve()
  out[role+'_effort']=effort.original??effort.value
  if(role==='codex')out.codex_service_tier=$(prefix+'codexSpeed').value
 }
 return out
}
function modelBar(j){
 show('modelBar',j.mode!=='demo')
 const runningTurn=j.phase==='calling'&&j.turn_settings
 const actual=runningTurn||j.settings
 const labels=cfg=>['agy','codex'].map(role=>names[role]+' · '+(role==='agy'&&j.mode==='desktop'?'桌面会话':modelLabel(role,cfg[role+'_model'],cfg[role+'_effort']))+
  (role==='codex'&&cfg.codex_service_tier==='priority'?' · '+fastLabel(catalog.models.codex.find(m=>m.id===cfg.codex_model)):''))

 const parts=labels(actual)
 const bar=$('usedModels')
 if(bar.dataset.text!==parts.join()){
  const small=v=>v.replace(/gemini-4-(\w+)-\w+/i,'$1').replace('Gemini ','').replace(/gpt-/i,'').replace(/-astra/i,'').replace(' · ',': ').replace(/medium/i,'Med').replace(/ \(([^)]+)\)/,'-$1')
  bar.replaceChildren(make('span','badge good',small(parts[0])),make('span','badge done',small(parts[1])))
  $('changeModels').title=parts.join(' / ')
  bar.dataset.text=parts.join()
 }
 const target=draft||j.settings
 const pending=labels(target).join(' / ')
 show('queued',j.mode!=='demo'&&pending!==parts.join(' / '))
 set('queued',(draft?'继续时使用':'下次发言生效')+' · '+pending)
}
function updateLabels(){
 if(job)modelBar(job)
 for(const node of document.querySelectorAll('.modelTag'))node.textContent=modelLabel(node.dataset.who,node.dataset.model,node.dataset.effort)
}
$('changeModels').onclick=()=>{
 editing=job.id
 buildModels('edit',draft||job.settings)
 set('modelHelp',running(job)?'本次调用不受影响，修改从下次调用生效。只切换速度保留会话。':'只切换速度保留会话。更换 Codex 模型后需重新选择加速。')
 $('modelDialog').showModal()
}
$('cancelModels').onclick=()=>$('modelDialog').close()
$('applyModels').onclick=()=>{
 $('modelDialog').close()
 if(job?.id!==editing)return toast('任务已切换，请重新设置',true)
 const settings=readModels('edit')
 const speedOnly=!draft&&Object.keys(settings).every(k=>k==='codex_service_tier'||settings[k]===job.settings[k])
 if(speedOnly&&(!active||active===editing)){
  if(settings.codex_service_tier===(job.settings.codex_service_tier||'default'))return
  act({action:'configure',id:editing,settings:{codex_service_tier:settings.codex_service_tier}},
      ()=>toast('已保存速度，下一次 Codex 调用生效，会话保留'))
 }
 else if(running(job))act({action:'configure',id:editing,settings},()=>toast('已更新配置，下一轮发言生效'))
 else{draft=settings;modelBar(job);toast('已暂存，点击继续运行时生效')}
}
// All incoming text is untrusted. Never interpret it as markup or a URL.
function inline(el,str){
 const rx=/(!?)\[([^\]\n]*)\]\(((?:[^()\n]|\([^()\n]*\))+)\)/gi
 let match,last=0
 while((match=rx.exec(str))){
  plainInline(el,str.slice(last,match.index))
  const [,image,label,url]=match
  if(image&&!/^(?!file:)[a-z][\w+.-]+:|^[/\\]{2}/i.test(url)){
   const b=button('','picture',()=>light(b)),img=make('img')
   img.alt=label||url;img.loading='lazy';img.src=mediaUrl(url)
   b.append(img,make('span','',url.split(/[\\/]/).at(-1)))
   el.append(b);last=rx.lastIndex;continue
  }
  try{
   if(image||! /^(file:\/\/\/|https?:\/\/)/i.test(url))throw Error()
   const u=new URL(url)
   if(u.protocol==='file:'){
    const path=decodeURIComponent(u.pathname).replace(/^\/([A-Za-z]:\/)/,'$1').replace(/\//g,'\\')
    const b=button(label,'fileRef',()=>copy(path,'已复制路径'))
    b.title=path;el.append(b)
   }else{
    const a=make('a','',label);a.href=u.href;a.target='_blank';a.rel='noopener noreferrer';el.append(a)
   }
  }catch{el.append(document.createTextNode(label))}
  last=rx.lastIndex
 }
 plainInline(el,str.slice(last))
}
function plainInline(el,str){
 const parts=str.split(/(\x60[^\x60\n]+\x60|\*\*[^*\n]+\*\*)/g)
 parts.forEach((s,i)=>{
  if(!(i%2))el.append(document.createTextNode(s))
  else if(s.startsWith('*'))el.append(make('strong','',s.slice(2,-2)))
  else el.append(make('code','',s.slice(1,-1)))
 })
}
function tableCells(line){
 return line.trim().replace(/^\|/,'').replace(/\|$/,'').split(/(?<!\\)\|/).map(v=>v.trim().replace(/\\\|/g,'|'))
}
function markdown(text){
 const root=make('div','md'), lines=text.replace(/\r\n?/g,'\n').split('\n')
 let list=null
 for(let i=0;i<lines.length;i++){
  const s=lines[i]
  if(s.includes('|')&&lines[i+1]?.includes('|')){
   const columns=tableCells(s), separators=tableCells(lines[i+1])
   if(columns.length===separators.length&&separators.every(cell=>/^:?-{3,}:?$/.test(cell))){
    const wrap=make('div','tableWrap'),table=make('table'),head=make('thead'),body=make('tbody')
    function row(parent,cells,tag){
     const tr=make('tr')
     columns.forEach((_,k)=>{
      const sep=separators[k],cell=make(tag,sep.endsWith(':')?(sep.startsWith(':')?'center':'right'):'')
      inline(cell,cells[k]||'');tr.append(cell)
     })
     parent.append(tr)
    }
    row(head,columns,'th');i++
    while(lines[i+1]?.includes('|'))row(body,tableCells(lines[++i]),'td')
    table.append(head,body);wrap.append(table);root.append(wrap);list=null;continue
   }
  }
  const item=s.match(/^\s*([-*+]\s+|\d+[.)]\s+)(.*)$/)
  if(item){
   const tag=/^\d/.test(item[1])?'ol':'ul'
   if(list?.localName!==tag){list=make(tag);root.append(list)}
   const li=make('li');inline(li,item[2]);list.append(li);continue
  }
  list=null
  if(!s.trim())continue
  if(/^\s*\x60{3}/.test(s)){
   const code=[], block=make('div','code'),bar=make('div','codeHead'),pre=make('pre')
   while(++i<lines.length&&!/^\s*\x60{3}\s*$/.test(lines[i]))code.push(lines[i])
   const raw=code.join('\n')
   bar.append(make('span','',s.trim().slice(3)||'代码'),button('复制代码','link',()=>copy(raw)))
   pre.append(make('code','',raw));block.append(bar,pre);root.append(block);continue
  }
  if(/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(s)){root.append(make('hr'));continue}
  const h=s.match(/^(#{1,4})\s+(.+)$/),quote=s.match(/^>\s?(.*)$/)
  const el=make(h?'h'+h[1].length:quote?'blockquote':'p')
  inline(el,h?h[2]:quote?quote[1]:s);root.append(el)
 }
 return root
}
function traceView(steps,live=false,panel=make('details','trace')){
 if(!panel.children.length){
  panel.append(make('summary'),make('div','stepList'))
  panel.open=$('details').value==='all'||(live&&$('details').value==='auto')
 }
 const list=panel.lastElementChild
 while(list.children.length>steps.length)list.lastElementChild.remove()
 const count=k=>steps.filter(s=>s.kind===k).length
 panel.firstElementChild.textContent=(live?'执行中':'过程记录')+' · '+steps.length+' 步（查看 '+count('查看')+' 处 / 命令 '+count('命令')+' 次'+(count('生图')?' / 生图 '+count('生图')+' 次':'')+'）'
 steps.forEach((s,i)=>{
  const key=JSON.stringify(s)
  let el=list.children[i]
  if(el?.dataset.key===key)return
  if(!el){el=make('details','step');el.open=$('details').value==='all'||(live&&$('details').value==='auto');list.append(el)}
  el.dataset.key=key
  const status={started:'执行中',updated:'更新',step_update:'已收到',completed:'已完成',in_progress:'执行中',failed:'失败'}
  const label=[s.kind,s.title==='command_execution'?'终端':s.title,status[s.state?.toLowerCase()]||s.state,s.code!=null?'退出码 '+s.code:''].filter(Boolean).join(' · ')
  el.replaceChildren(make('summary','',label))
  if(s.detail)el.append(make('pre','',s.detail))
  if(s.output)el.append(make('pre','output',s.output))
 })
 return panel
}
$('details').onchange=()=>{
 for(const el of document.querySelectorAll('#log details')){
  el.open=$('details').value==='all'||($('details').value==='auto'&&!!el.closest('#stream'))
 }
}
function stream(j){
 const data=j.live
 let a=$('stream')
 if(!data||a?.dataset.turn!==String(j.turn_since)){a?.remove();a=null}
 if(!data||a?.dataset.rev===String(data.rev))return
 const log=$('log'),v=$('viewport'),follow=nearEnd()&&!held&&getSelection().isCollapsed&&tab==='feed'
 const before=v.scrollHeight
 if(!a){
  a=make('article','message '+j.role)
  a.id='stream';a.dataset.turn=j.turn_since
  const h=make('div','messageHead')
  h.append(make('span','role',roleLabel(j.role)),make('span','',turnLabel||'正在执行'),make('span','phase'))
  a.append(h,traceView([],true),make('div','md partial'))
  if(reverse)log.prepend(a);else log.append(a)
 }
 a.dataset.rev=data.rev
 a.querySelector('.phase').textContent=data.current_action
 traceView(data.steps,true,a.querySelector('.trace'))
 const partial=a.querySelector('.partial')
 if(partial.textContent!==data.text){
  if(data.text.startsWith(partial.textContent))partial.append(document.createTextNode(data.text.slice(partial.textContent.length)))
  else partial.textContent=data.text
 }
 if(follow)latest()
 else{
  if(reverse&&!nearEnd())v.scrollTop+=v.scrollHeight-before
  show('newer',true)
 }
}
function message(x){
 if(x.who==='system'&&!x.trace?.length){
  const a=make('div',x.msg.includes('告警')?'alertLog':'system')
  a.append(make('time','',x.at.slice(-8)),make('span','',x.msg))
  a.title='点击展开或收起日志'
  a.onclick=()=>a.classList.toggle('expanded')
  return a
 }
 const a=make('article','message '+x.who),head=make('div','messageHead')
 head.append(make('span','role',roleLabel(x.who)),make('span','',x.who==='user'?'':x.round),
  make('time','',x.at),button('复制','link',()=>copy(x.msg)))
 if(x.who!=='user'&&job.mode!=='demo'&&!(job.mode==='desktop'&&x.who==='agy')){
  const tag=make('span','modelTag',modelLabel(x.who,x.model,x.effort))
  Object.assign(tag.dataset,{who:x.who,model:x.model||'',effort:x.effort||''})
  tag.title=x.model||'未指定模型或旧版记录'
  head.insertBefore(tag,head.children[1])
 }
 const footer=x.msg.match(/(?:["']action["']\s*:\s*["']|\[|^)(DISPATCH|COMPLETE|ASK_USER|MILESTONE)\b[^\n]*\s*(?:`{3})?\s*$/im)
 if(footer&&['agy','codex'].includes(x.who))head.append(make('span','badge '+(footer[1]==='ASK_USER'?'warn':'good'),({DISPATCH:'派单给执行者',COMPLETE:'验收完工',ASK_USER:'请示群主',MILESTONE:'里程碑报捷'})[footer[1].toUpperCase()]))
 const content=markdown(x.msg)
 if(x.interrupted)head.append(make('span','badge warn','已截停'))
 const body=make('div','messageBody')
 if(x.trace?.length)body.append(traceView(x.trace))
 body.append(content)
 const toggle=button('收起','link',()=>{body.hidden=!body.hidden;toggle.textContent=body.hidden?'展开':'收起'})
 head.append(toggle)
 a.append(head,body)
 return a
}
function latest(){
 const v=$('viewport')
 v.scrollTop=reverse?0:v.scrollHeight
 show('newer',false)
}
function nearEnd(){
 const v=$('viewport')
 return reverse?v.scrollTop<46:v.scrollHeight-v.scrollTop-v.clientHeight<46
}
function appendEvents(rows){
 if(!rows.length)return
 const v=$('viewport'),log=$('log'),selection=getSelection()
 const reading=!!entries.length&&(!nearEnd()||!selection.isCollapsed||held||tab!=='feed')
 const anchor=reverse&&reading?[...log.children].find(a=>a.getBoundingClientRect().bottom>v.getBoundingClientRect().top):null
 const top=anchor?.getBoundingClientRect().top
 const frag=document.createDocumentFragment()
 for(const x of rows){
  const match=x.who==='system'&&x.msg.match(/^(第 \d+ 轮(?:复审)?) · (?:调用|等待)/)
  if(match)turnLabel=match[1]
  x.round=turnLabel||'第 '+turn+' 轮'
  if(['agy','codex'].includes(x.who)&&x.who!==job.room.dispatcher&&!x.interrupted)turn++
  if(x.who==='agy'||x.who==='codex')turnLabel=''
  cursor=x.seq||cursor
  entries.push(x)
  if(reverse)frag.prepend(message(x));else frag.append(message(x))
 }
 if(reverse)log.prepend(frag);else log.insertBefore(frag,$('stream'))
 if(anchor)v.scrollTop+=anchor.getBoundingClientRect().top-top
 if(!reading)latest()
 else if(rows.some(x=>x.who!=='system'))show('newer',true)
}
$('viewport').onpointerdown=()=>held=true
window.addEventListener('pointerup',()=>held=false)
$('viewport').onscroll=()=>{if(nearEnd()&&tab==='feed')show('newer',false)}
$('newer').onclick=latest
$('order').onclick=()=>{
 reverse=!reverse
 const log=$('log')
 for(const el of [...log.children])log.prepend(el)
 set('order',reverse?'↑ 倒序':'↓ 正序');set('newer',reverse?'↑ 有新回复':'↓ 有新回复')
 latest()
}
$('systems').onchange=()=>$('log').classList.toggle('noSystem',!$('systems').checked)
$('export').onclick=()=>{
 const text='# '+job.goal+'\n\n## 阶段摘要\n'+job.summary+'\n'+entries.map(x=>'\n## '+names[x.who]+' · '+x.at+'\n\n'+x.msg+'\n').join('')
 const a=make('a')
 a.href=URL.createObjectURL(new Blob([text],{type:'text/markdown;charset=utf-8'}))
 a.download='NeonDragonWorker-'+job.id+'.md';a.click()
 setTimeout(()=>URL.revokeObjectURL(a.href),2000)
}
function switchTab(name){
 tab=name
 for(const b of document.querySelectorAll('[data-tab]')){
  const on=b.dataset.tab===name
  b.classList.toggle('selected',on);b.setAttribute('aria-pressed',on)
  show(b.dataset.tab,on)
 }
}
for(const b of document.querySelectorAll('[data-tab]'))b.onclick=()=>switchTab(b.dataset.tab)
function context(j,rows,first){
 if(first||rows.some(x=>x.who==='user')){
  const goal=make('section'),notes=make('section')
  goal.append(make('h3','','原始总目标'),markdown(j.goal))
  notes.append(make('h3','','追加要求 · '+j.notes.length))
  const users=entries.filter(x=>x.who==='user').slice(1)
  j.notes.forEach((n,i)=>notes.append(make('time','muted',users[i]?.at||'要求 '+(i+1)),markdown(n)))
  if(!j.notes.length)notes.append(make('p','muted','尚未追加要求。'))
  $('requirements').replaceChildren(goal,notes)
 }
 if(first||rows.some(x=>['codex','agy'].includes(x.who))){
  const area=make('section')
  area.append(make('h3','','阶段摘要与共识'),markdown(j.summary||'等待首条回复。这里将汇总双方的判断、分歧与下一步。'))
  $('summary').replaceChildren(area)
 }
}
function badge(el,state){
 const [text,cls]=states[state]||['未知','warn']
 el.className='badge '+cls
 if(el.textContent!==text)el.textContent=text
 return el
}
function paintCards(cards){
 const key=JSON.stringify(cards)+selected
 if(key===cardKey)return
 cardKey=key
 set('total',String(cards.length));show('emptySide',!cards.length)
 const list=$('cards'),current=new Map([...list.children].map(a=>[a.dataset.id,a]))
 cards.forEach((j,i)=>{
  const a=current.get(j.id)||make('div','task')
  current.delete(j.id)
  a.dataset.id=j.id
  a.classList.toggle('current',selected===j.id)
  const sig=JSON.stringify(j)
  if(a.dataset.key!==sig){
   a.dataset.key=sig
   const b=button('','open',()=>choose(j.id))
   const meta=make('div','row')
   meta.append(badge(make('span'),j.state),make('span','badge '+(write(j)?'warn':''),write(j)?'读写':'只读'),make('span','',j.n+' 轮'))
   const time=make('time','',j.updated.length>10?j.updated.slice(5,16):j.updated||'早期记录')
   time.title=j.updated
   b.append(make('strong','',j.title),meta,time)
   a.replaceChildren(b)
   if(!running(j)){
    const del=button('×','link remove',async()=>{
     if(await ask('删除此任务？','将删除“'+j.title+'”的讨论、调度脚本、计划及全部输入副本，无法恢复。项目文件保持不变。','删除任务'))
      await act({action:'delete',id:j.id},()=>{if(j.id===selected)choose('');toast('已删除任务')})
    })
    del.title='删除任务';del.setAttribute('aria-label','删除 '+j.title);a.append(del)
   }
  }
  if(list.children[i]!==a)list.insertBefore(a,list.children[i]||null)
 })
 for(const a of current.values())a.remove()
}
function duration(seconds){
 const n=Math.max(0,Math.floor(seconds)),pad=v=>String(v).padStart(2,'0')
 return (n>=3600?pad(Math.floor(n/3600))+'h ':'')+pad(Math.floor(n/60)%60)+'m '+pad(n%60)+'s'
}
// Keep unsent images local to the browser and bind them to the current composer.
const pendingPics={goal:[],note:[]}
function renderPics(key){
 const tray=$(key+'Images'),pics=pendingPics[key]
 tray.replaceChildren()
 tray.hidden=!pics.length
 if(key==='goal')$('goal').required=!pics.length
 pics.forEach(({url},i)=>{
  const tile=make('div','pasteTile'),img=make('img')
  img.src=url;img.alt='待发送图片 '+(i+1)
  const open=button('','pasteOpen',()=>{
   $('pasteFull').src=url
   $('pastePreview').showModal()
  })
  open.append(img)
  const remove=button('×','pasteRemove',()=>{
   if(busy)return
   URL.revokeObjectURL(url)
   pics.splice(i,1)
   renderPics(key);$(key).focus()
  })
  remove.setAttribute('aria-label','移除图片 '+(i+1))
  tile.append(open,remove);tray.append(tile)
 })
 if(pics.length)tray.append(make('small','',pics.length+' 张待发送 · 点击预览'))
 controls()
}
function clearPics(key){
 for(const pic of pendingPics[key])URL.revokeObjectURL(pic.url)
 pendingPics[key]=[]
 renderPics(key)
}
$('closePaste').onclick=()=>$('pastePreview').close()
$('pastePreview').onclose=()=>$('pasteFull').removeAttribute('src')
for(const key of ['goal','note'])$(key).addEventListener('paste',ev=>{
 const files=Array.from(ev.clipboardData?.files||[])
 if(!files.length)return
 ev.preventDefault()
 if(busy)return toast('正在发送，请稍后再粘贴',true)
 const pics=pendingPics[key]
 if(files.some(f=>!/^image\/(png|jpeg|webp|gif|bmp)$/i.test(f.type)))return toast('请粘贴截图或 PNG、JPEG、WebP、GIF、BMP 图片',true)
 if(files.length+pics.length>8||[...pics.map(p=>p.file),...files].reduce((n,f)=>n+f.size,0)>16*1024*1024)
  return toast('一次最多 8 张图片，合计不超过 16 MB',true)
 for(const file of files)pics.push({file,url:URL.createObjectURL(file)})
 renderPics(key)
})
function encodePic({file}){
 return new Promise((resolve,reject)=>{
  const reader=new FileReader()
  reader.onload=()=>resolve(reader.result.split(',')[1])
  reader.onerror=()=>reject(Error('图片读取失败，请重新粘贴'))
  reader.readAsDataURL(file)
 })
}
function controls(){
 const working=running(job)
 const empty=!$('note').value.trim()&&!pendingPics.note.length
 $('start').disabled=busy||!!active||!online
 set('blocked',active?'请先暂停正在运行的任务':'')
 if(!job)return
 $('submit').disabled=busy||!online||(working?empty:!!active||(['idle','awaiting_user'].includes(job.state)&&!job.quota_closed&&empty))
 $('queue').disabled=$('submit').disabled
 $('approve').disabled=busy||!online||!!active
 $('pause').disabled=busy||!!job.pending||!online
 $('stop').disabled=busy||!online
 show('other',!working&&!!active)
}
function render(j,now,first){
 modelBar(j)
 badge($('status'),j.state)
 if(j.quota_closed)set('status','额度收尾')
 $('permission').className=write(j)?'badge warn':'badge'
 set('permission',j.mode==='demo'?'模拟':write(j)?'执行者可改文件':'只读')
 set('title',j.goal.replace(/\s+/g,' '))
 $('title').title=j.goal+'\n'+j.folder+' · '+modes[j.mode]
 const working=running(j),calling=j.phase==='calling',a=j.activity
 set('round',(working?'第 '+(j.n+1)+' 轮':'已执行 '+j.n+' 轮')+' · 交接 '+j.handoffs+'/'+j.room.cap)
 const elapsed=j.elapsed+(j.since?now-j.since:0)
 const action=a.phase==='调度者巡检中'?a.phase:j.live?.current_action||a.phase||'等待'
 const delay=Math.max(0,Math.ceil((j.retry_at||0)-now))
 const activity=delay&&j.phase==='ready'?(j.retry_kind==='rate'?'限流':'临时故障')+' · '+delay+' 秒后重试':(calling?names[j.role]+' '+action+' · '+duration(now-j.turn_since)+' / ':'')+'总 '+duration(elapsed)
 set('activity',activity);$('activity').title=activity+(a.pid?' · PID '+a.pid:'')
 $('pulse').classList.toggle('on',working)
 show('actions',working)
 show('queue',working)
 show('approval',j.state==='awaiting_user')
 set('approve',j.auto_hold?'继续收尾':'✅ 批准，按此推进')
 set('reason',j.reason||'请检阅当前成果')
 $('reason').title=j.reason
 $('target').options[2].disabled=!j.approved
 if(!j.approved&&$('target').value==='executor')$('target').value='auto'
 $('status').title=j.reason||''
 $('roomEdit').title='调度者 '+names[j.room.dispatcher]+(j.room.continuous?' · 持续模式 · 可编辑每轮提醒':' · 自动交接 '+j.handoffs+'/'+j.room.cap)
 set('roomEdit',j.room.continuous?(j.room.never_complete?'持续打磨 · 设置':'持续模式 · 设置'):'房间设置')
 set('pause',j.pending?'已预约暂停':'⏸ 本轮后暂停')
 show('relay',j.state==='waiting')
 show('failure',j.state==='failed')
 if(j.state==='failed')set('failure',entries.at(-1)?.msg||'调用失败，请检查系统日志。')
 const key=j.id+j.state+j.room.continuous
 if(key!==viewKey){
  viewKey=key
  show('extend',!working&&!j.room.continuous)
  $('note').placeholder=j.state==='awaiting_user'?'输入意见、Ctrl+V 贴图，或点击上方批准':j.quota_closed?'额度恢复后可直接继续，或补充说明':j.state==='idle'?'发送新目标，或 Ctrl+V 粘贴图片':working?'Ctrl+V 贴图，Ctrl+Enter 立即打断…':'输入补充要求或 Ctrl+V 贴图（可选）'
  set('submit',working?'⚡ 打断并立即听我的':j.state==='awaiting_user'?'发送意见':j.state==='idle'&&!j.quota_closed?'发送':'继续运行')
  if(!working){
   $('resumeRange').value=j.limit?'n':'0'
   $('extra').value=j.limit?Math.max(1,j.limit-j.n||j.batch||j.limit):3
   $('resumeRange').onchange()
  }
 }
 controls()
 context(j,j.log,first)
}
function choose(key){
 epoch++;selected=key;draft=null;drawer(false);clearPics('note')
 cursor=0;job=null;turn=1;turnLabel='';entries=[];viewKey=''
 $('target').value='auto';$('log').replaceChildren();$('note').value=''
 show('newer',false);switchTab('feed');show('desk',false)
 show('create',key==='new')
 refresh()
}
$('new').onclick=()=>{choose('new');$('goal').focus()}
async function refresh(){
 if(loading){again=true;return}
 loading=true
 const version=epoch
 try{
  const q=selected&&selected!=='new'?'?job='+encodeURIComponent(selected)+'&after='+cursor:selected==='new'?'?job=new':''
  const s=await api('/desk'+q)
  if(version!==epoch)return
  if(quotaVersion!==undefined&&quotaVersion!==s.quotaVersion)loadCatalog()
  quotaVersion=s.quotaVersion
  online=true;token=s.token
  set('connection','已连接')
  active=s.cards.find(running)?.id||''
  if(!s.job&&selected!=='new'&&s.cards.length){choose('');return}
  if(!s.job)selected='new'
  else selected=s.job.id
  paintCards(s.cards)
  show('create',!s.job);show('desk',!!s.job)
  show('crumb',!s.job);show('overview',!!s.job)
  if(!s.job){
   set('intro',s.cards.length?'新建协作任务':'开始第一次协作')
   controls();return
  }
  const first=!job
  job=s.job;job.state=job.phase||job.state
  if($('stream')&&(!job.live||$('stream').dataset.turn!==String(job.turn_since)))$('stream').remove()
  appendEvents(job.log)
  stream(job)
  render(job,s.now,first)
 }catch(err){
  if(online||!token)toast('无法更新工作台 · '+err.message,true)
  online=false;set('connection','连接中断');controls()
 }finally{
  loading=false
  if(again){again=false;refresh()}
 }
}
async function act(data,success){
 if(busy)return
 busy=true;controls()
 try{
  const key=data.action==='start'?'goal':['note','steer','resume'].includes(data.action)?'note':null
  const pics=key&&pendingPics[key]
  if(pics?.length)data.images=await Promise.all(pics.map(encodePic))
  const result=await api(data.images?'/action-images':'/action',data)
  if(data.images&&pendingPics[key]===pics)clearPics(key)
  success?.(result);refresh()
 }catch(err){toast(err.message,true)}
 finally{busy=false;controls()}
}
$('copy').onclick=()=>copy('只读审查任务 '+job.id+'。在 NeonDragonWorker 根目录运行 .\\Bridge.bat，按提示将 Markdown 写入票据并执行提交命令。若显示 calling/ready，只重新运行不带票据的 Bridge.bat。任务 ID 变化或进入其他状态即停止。')
for(const action of ['pause','stop'])$(action).onclick=()=>act({action,id:job.id})
$('note').oninput=controls
$('note').onkeydown=e=>{
 if(e.key==='Enter'&&e.ctrlKey&&!e.isComposing){e.preventDefault();$('submit').click()}
}
function rounds(range,input){
 if($(range).value==='0')return 0
 const n=Number($(input).value)
 if(!Number.isSafeInteger(n)||n<1){toast('请输入正整数轮数',true);return null}
 return n
}
$('submit').onclick=()=>sendMessage(false)
function sendMessage(queue){
 const id=job.id,text=$('note').value.trim(),working=running(job)
 const data={action:working?(queue?'note':'steer'):'resume',text,id,target:$('target').value}
 if(!working){
  if(draft)data.settings=draft
  data.limit=job.room.continuous?0:rounds('resumeRange','extra')
  if(data.limit===null)return
 }
 act(data,()=>{
  if(selected===id)draft=null
  if(selected===id&&$('note').value.trim()===text)$('note').value=''
  $('target').value='auto';toast(working?(queue?'已排队，本轮后生效':'已打断并转向'):'已发送')
 })
}
$('resumeRange').onchange=()=>show('extra',$('resumeRange').value==='n')
$('range').onchange=()=>{show('limit',$('range').value==='n');hint()}
function hint(){
 const demo=$('mode').value==='demo'
 set('hint',demo?'演示仅生成本地模拟回复，不消耗模型额度。':($('range').value==='0'?'将持续消耗账户额度，关闭网页不会停止任务。':'每轮包含双方各一次发言，由调度者复审。')+' 仅选择允许发送给模型服务的资料。')
 show('risk',$('access').value==='workspace-write')
}
$('access').onchange=hint
$('mode').onchange=()=>{
 const mode=$('mode').value
 $('roomSetup').syncRun?.()
 const d=$('roomSetup').querySelector('select')
 if(mode==='desktop')d.value='agy'
 d.disabled=mode==='desktop'
 show('paths',mode!=='demo');show('initialModels',mode!=='demo')
 $('initialModels').firstElementChild.hidden=mode==='desktop'
 $('access').disabled=mode!=='cli'
 if(mode!=='cli')$('access').value='read-only'
 hint()
}
async function validate(){
 const path=tidy($('folder').value)
 $('folder').value=path
 if(!path){set('validation','');return}
 try{
  await discover(path)
  if($('folder').value===path){set('validation','目录可用');$('validation').className=''}
 }catch(err){
  if($('folder').value===path){set('validation',err.message);$('validation').className='error'}
 }
}
$('folder').onblur=validate
$('folder').oninput=()=>set('validation','')
$('pick').onclick=async()=>{
 $('pick').disabled=true
 try{
  const r=await api('/pick-folder',{})
  if(r.folder){$('folder').value=r.folder;validate()}
 }catch(err){toast(err.message,true);$('folder').focus()}
 finally{$('pick').disabled=false}
}
function folders(){
 $('recent').replaceChildren()
 if(!recent.length)return
 $('recent').append(make('span','','最近使用'))
 for(const path of recent){
  const b=button(path.split(/[\\/]/).filter(Boolean).at(-1)||path,'',()=>{$('folder').value=path;validate()})
  b.title=path;$('recent').append(b)
 }
}
$('example').onclick=()=>{
 $('goal').value='比较两份检查记录。A 声称检查全部 49 帧，B 只保留了三张截图。请区分证据不足与漏检，并给出验证方案。'
 $('mode').value='demo';$('mode').onchange()
 $('range').value='n';$('limit').value=2;$('range').onchange()
 toast('已填入本地演示，不调用模型')
}
$('setup').onsubmit=async e=>{
 e.preventDefault()
 const data={action:'start',mode:$('mode').value,access:$('access').value,goal:$('goal').value.trim(),
  folder:tidy($('folder').value),limit:rounds('range','limit')}
 if(data.mode!=='demo')data.settings=readModels('initial')
 if(data.limit===null)return
 if(!data.goal&&!pendingPics.goal.length)return toast('请输入任务目标',true)
 if(data.mode!=='demo'&&!data.folder)return toast('请选择或粘贴项目目录',true)
 try{if(data.mode!=='demo')await discover(data.folder)}catch(err){return toast(err.message,true)}
 data.room=$('roomSetup').read()
 if(write(data)&&!await ask('允许执行者修改项目文件？',data.folder+'\n执行者可以修改此目录并执行命令。停止不会自动撤销变更，请确认有可回退的副本。','确认读写并启动'))return
 act(data,r=>{
  if(data.mode!=='demo'){
   recent=[data.folder,...recent.filter(p=>p!==data.folder)].slice(0,5)
   try{localStorage.setItem('ndw-folders',JSON.stringify(recent))}catch{}
   folders()
  }
  scanned='';$('setup').reset();fields($('roomSetup'));dirty=false;buildModels('initial');$('range').onchange();$('mode').onchange();set('validation','')
  choose(r.id)
 })
}
buildModels('initial');quotas();folders();hint();health();refresh()
setInterval(refresh,450);setInterval(health,20000)





