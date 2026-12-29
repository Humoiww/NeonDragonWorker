'use strict'
function roleLabel(w){
 if(w==='user')return '群主（你）'
 if(w==='system')return '系统'
 return names[w]+(w===job.room.dispatcher?' · 调度者':' · 执行者')
}
function fields(el,cfg={},found={rules:[],skills:[]}){
 el.replaceChildren()
 const grid=make('div','grid')
 const tools=make('div','policies')
 const box=make('details','discovery')
 const values={}
 function field(parent,key,label,type,val){
  const l=make('label'),input=make(type==='select'?'select':type==='textarea'?'textarea':'input')
  input.name=key
  if(type==='select'){
   input.add(new Option('AGY 调度 · Codex 执行','agy'))
   input.add(new Option('Codex 调度 · AGY 执行','codex'))
  }else if(type!=='textarea')input.type=type
  if(type==='number')input.min=1
  if(type==='checkbox'){input.checked=val;l.append(input,label)}
  else{input.value=val;l.append(label,input)}
  parent.append(l);values[key]=input
  return input
 }
 const dispatcher=field(grid,'dispatcher','分配角色','select',cfg.dispatcher||'agy')
 dispatcher.disabled=el.id==='roomFields'||$('mode').value==='desktop'
 field(grid,'cap','自动交接上限','number',cfg.cap||12)
 field(tools,'first','首轮方案需群主确认','checkbox',cfg.first??true)
 field(tools,'milestone','里程碑暂停验图','checkbox',cfg.milestone??true)
 field(tools,'network','允许联网 / 外部工具','checkbox',cfg.network)
 const title=make('summary')
 box.append(title)
 for(const kind of ['rules','skills']){
  box.append(make('strong','',kind==='rules'?'规则文件':'挂载技能'))
  for(const x of found[kind]){
   const l=make('label','resource'),b=make('input')
   b.type='checkbox';b.name=kind;b.value=x.path
   b.checked=cfg[kind]?cfg[kind].includes(x.path):!!x.checked
   const row=make('span','',x.name||x.path+' · '+x.size+' B')
   if(x.name)row.append(make('small','',x.description+' · '+x.path))
   l.append(b,row);box.append(l)
  }
 }
 const missing=k=>(cfg[k]||[]).filter(p=>!found[k].some(x=>x.path===p))
 field(box,'manual','附加规则文件 · 每行一个绝对路径','textarea',missing('rules').join('\n'))
 field(box,'refs','只读参考 / 工具目录 · 每行一个绝对路径','textarea',(cfg.refs||[]).join('\n'))
 function list(k){return [...box.querySelectorAll('input[name='+k+']:checked')].map(b=>b.value)}
 function paths(k){return values[k].value.split('\n').map(tidy).filter(Boolean)}
 box.oninput=()=>title.textContent='规则 '+(list('rules').length+paths('manual').length)+'  ·  技能 '+list('skills').length+'  ·  参考目录 '+paths('refs').length+'　查看与挂载'
 box.oninput()
 el.append(grid,tools,box)
 el.read=()=>({dispatcher:dispatcher.value,cap:Number(values.cap.value),first:values.first.checked,milestone:values.milestone.checked,network:values.network.checked,
   rules:[...list('rules'),...paths('manual')],skills:list('skills'),refs:paths('refs')})
}
let scanned=''
fields($('roomSetup'))
function targetText(){ $('target').options[0].text=mobile.matches?'自动':'自动（交由调度者）' }
targetText();mobile.addEventListener('change',targetText)
async function discover(folder){
 if(folder===scanned)return
 const found=await api('/discover-context',{folder})
 if(folder!==tidy($('folder').value))return
 const v=$('roomSetup').read()
 delete v.rules;delete v.skills
 fields($('roomSetup'),v,found)
 scanned=folder
}
$('roomEdit').onclick=async()=>{
 try{
  const current=job
  const found=current.mode==='demo'?undefined:await api('/discover-context',{folder:current.folder})
  if(current.id!==job?.id)return
  fields($('roomFields'),job.room,found)
  $('saveRoom').disabled=running(job)||!!active
  set('saveRoom',running(job)||active?'请先暂停再编辑':'保存设置')
  $('settingsRoom').showModal()
 }catch(e){toast(e.message,true)}
}
$('closeRoom').onclick=()=>$('settingsRoom').close()
$('saveRoom').onclick=()=>{
 $('settingsRoom').close()
 act({action:'configure',id:job.id,room:$('roomFields').read()},()=>toast('房间已更新'))
}
$('approve').onclick=()=>act({action:'approve',id:job.id,settings:draft||undefined},()=>{draft=null;toast('已批复')})
$('queue').onclick=()=>sendMessage(true)
const mediaUrl=(path,id=job.id)=>'/project-media?'+new URLSearchParams({job:id,path})
let gallery=[],index=0
function light(b){
 gallery=[...(b.closest('.message')||b.closest('.md')).querySelectorAll('.picture')]
 index=gallery.indexOf(b)
 $('stage').classList.remove('actual');set('zoom','原尺寸')
 picture(0);$('lightbox').showModal()
}
function picture(step){
 index=(index+step+gallery.length)%gallery.length
 const b=gallery[index],img=b.querySelector('img')
 $('original').src=img.src
 set('pictureTitle',img.alt);set('position',(index+1)+' / '+gallery.length)
 $('prev').disabled=$('next').disabled=gallery.length<2
}
$('next').onclick=()=>picture(1)
$('prev').onclick=()=>picture(-1)
$('lightbox').onkeydown=e=>{
 if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();picture(e.key==='ArrowLeft'?-1:1)}
}
$('zoom').onclick=()=>set('zoom',$('stage').classList.toggle('actual')?'适应窗口':'原尺寸')
$('closeImage').onclick=()=>$('lightbox').close()
$('copyImage').onclick=async()=>{
 try{const data=await api(gallery[index].querySelector('img').src+'&info=1');await navigator.clipboard.writeText(data.path);set('pictureTitle','已复制 · '+data.path)}
 catch{set('pictureTitle','路径不可用')}
}
$('attach').onclick=()=>{$('imagePath').value='';set('imageError','');$('pickImage').showModal()}
$('cancelImage').onclick=()=>$('pickImage').close()
$('browseImage').onclick=async()=>{
 try{const r=await api('/pick-image',{});if(r.path)$('imagePath').value=r.path}
 catch(e){set('imageError',e.message)}
}
$('insertImage').onclick=async()=>{
 try{
  const {path}=await api(mediaUrl(tidy($('imagePath').value))+'&info=1')
  const note=$('note')
  note.setRangeText('![参考图]('+path+')',note.selectionStart,note.selectionEnd,'end')
  $('pickImage').close();note.focus();controls()
 }catch{set('imageError','请选择当前项目或房间内的有效图片')}
}
