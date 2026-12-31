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
 const continuous=field(tools,'continuous','持续模式 · 自动复审与返工','checkbox',cfg.continuous??true)
 const runHelp=make('small','imageHelp')
 const quota=make('div','weeklyFloor')
 const floor=field(quota,'quota_floor','周限额保护收尾 (%)','number',cfg.quota_floor??2)
 floor.min=0;floor.max=50;floor.step=1;floor.required=true
 quota.append(make('small','','任一方当前模型池周剩余额度 ≤ 该百分比时，停止新派单，自动汇总当前成果并 COMPLETE 安全停机（填 0 关闭）。'))
 const direction=make('div','direction')
 const polish=field(direction,'never_complete','持续打磨直至手动叫停（忽略模型 COMPLETE，自动进入下一轮自检与深化）','checkbox',cfg.never_complete??true)
 const reminder=field(direction,'agy_reminder','每轮提醒 AGY · 必要信息与攻坚方向（可选）','textarea',cfg.agy_reminder||'')
 reminder.rows=4;reminder.maxLength=1500
 reminder.placeholder='留空则不附加提醒。保存后从下一次 AGY 发言开始生效。'
 direction.append(make('small','','仅持续模式生效 · 最多 1500 字 · 清空并保存即可移除'))
 field(tools,'first','首轮方案需群主确认','checkbox',cfg.first??true)
 field(tools,'milestone','里程碑暂停验图','checkbox',cfg.milestone??true)
 field(tools,'network','允许联网 / 外部工具','checkbox',cfg.network)
 field(tools,'image_gen','允许 AGY Nano Banana 生图/改图','checkbox',cfg.image_gen??false)
 const imageHelp=make('small','imageHelp','开启后 AGY 可按需调用 image-generator 生成概念图，或基于项目截图改图。图片自动归档到 dispatch/generated/，可在群聊灯箱对比。会消耗生图额度。')
 const panel=make('section','supervision'),limits=make('div','thresholds')
 panel.append(make('strong','','工程督导'))
 const enabled=field(panel,'patrol','开启调度者活体巡检纠偏','checkbox',cfg.patrol??true)
 const settings=[
  ['patrol_mins','定时（分钟）',20,2,120],['patrol_idle','静默（分钟）',5,1,60],
  ['patrol_steps','步数阈值',100,20,1000],['patrol_redirects','自动纠偏（次）',2,0,5],
  ['patrol_rounds','续命上限（次）',3,1,10]]
 const help=make('small')
 for(const [key,label,val,min,max] of settings){
  const n=field(limits,key,label,'number',cfg[key]??val)
  n.min=min;n.max=max;n.title=min+' – '+max
 }
 function sync(){
  for(const [key] of settings.slice(2)){
   values[key].disabled=!enabled.checked
   values[key].parentElement.classList.toggle('inactive',!enabled.checked)
  }
  help.textContent=enabled.checked?'任一阈值触发独立只读巡检，使用调度者额度。冷却 45 秒。':
   '巡检已关闭。运行满 '+values.patrol_mins.value+' 分钟或静默满 '+(2*Number(values.patrol_idle.value))+' 分钟后保存进度，持续模式下自动续接。'
 }
 enabled.onchange=sync;limits.oninput=sync;sync()
 panel.append(limits,help)
 const protectedPaths=field(panel,'protected','受保护只读子路径 · 每行一项','textarea',(cfg.protected??found.protected??[]).join('\n'))
 protectedPaths.rows=3;protectedPaths.placeholder='相对项目根目录，可留空'
 panel.append(make('small','','执行前后比对快照，检测到变化会挂起，不自动回滚。'))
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
 for(const path of missing('skills')){
  const label=make('label','resource'),b=make('input')
  b.type='checkbox';b.name='skills';b.value=path;b.checked=true;label.append(b,path);box.append(label)
 }
 field(box,'manual','附加规则文件 · 每行一个绝对路径','textarea',missing('rules').join('\n'))
 field(box,'refs','只读参考 / 工具目录 · 每行一个绝对路径','textarea',(cfg.refs||[]).join('\n'))
 function list(k){return [...box.querySelectorAll('input[name='+k+']:checked')].map(b=>b.value)}
 function paths(k){return values[k].value.split('\n').map(tidy).filter(Boolean)}
 box.oninput=()=>title.textContent='规则 '+(list('rules').length+paths('manual').length)+'  ·  技能 '+list('skills').length+'  ·  参考目录 '+paths('refs').length+'　查看与挂载'
 box.oninput()
 el.syncRun=()=>{
  const creation=el.id==='roomSetup'
  const cli=(creation?$('mode').value:job.mode)==='cli'
  continuous.disabled=!cli
  quota.hidden=!cli
  const auto=cli&&continuous.checked
  direction.hidden=!auto
  for(const key of ['first','milestone','cap']){
   values[key].disabled=auto
   values[key].parentElement.classList.toggle('inactive',auto)
  }
  runHelp.textContent=auto?'持续消耗模型额度。调度者自行验收和返工，跳过首轮审批、里程碑和交接上限，超时自动续接。可随时手动停止。':cli?'按下方审批和交接设置运行。':'持续模式仅适用于双模型自动协作。'
  if(creation){
   $('range').disabled=auto
   if(auto){$('range').value='0';show('limit',false)}
   $('range').options[0].text=auto?(polish.checked?'持续打磨至手动叫停':'持续至验收完工'):'自动推进至请示或完工'
  }
 }
 continuous.onchange=polish.onchange=el.syncRun
 el.append(continuous.parentElement,runHelp,quota,direction,grid,tools,imageHelp,box,panel)
 el.syncRun()
 function ordered(k,a){return [...new Set([...(cfg[k]||[]).filter(p=>a.includes(p)),...a])]}
 el.read=()=>({quota_floor:Number(floor.value),never_complete:polish.checked,agy_reminder:reminder.value,continuous:continuous.checked&&!continuous.disabled,dispatcher:dispatcher.value,cap:Number(values.cap.value),first:values.first.checked,milestone:values.milestone.checked,network:values.network.checked,image_gen:values.image_gen.checked,
   patrol:enabled.checked,protected:paths('protected'),
   ...Object.fromEntries(settings.map(([key])=>[key,Number(values[key].value)])),
   rules:ordered('rules',[...list('rules'),...paths('manual')]),skills:ordered('skills',list('skills')),refs:paths('refs')})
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
 delete v.rules;delete v.skills;delete v.protected
 fields($('roomSetup'),v,found)
 scanned=folder
}
$('roomEdit').onclick=async()=>{
 try{
  const current=job
  const found=current.mode==='demo'||running(current)?undefined:await api('/discover-context',{folder:current.folder})
  if(current.id!==job?.id)return
  fields($('roomFields'),job.room,found)
  const live=running(job)&&job.room.continuous
  $('roomFields').dataset.live=live?'1':'0'
  if(live)for(const n of $('roomFields').querySelectorAll('input,select,textarea'))n.disabled=!['agy_reminder','never_complete','quota_floor'].includes(n.name)
  $('saveRoom').disabled=!live&&(running(job)||!!active)
  set('saveRoom',live?'保存持续设置':running(job)||active?'请先暂停再编辑':'保存设置')
  $('settingsRoom').showModal()
 }catch(e){toast(e.message,true)}
}
$('closeRoom').onclick=()=>$('settingsRoom').close()
$('saveRoom').onclick=()=>{
 for(const n of $('roomFields').querySelectorAll('input'))if(!n.reportValidity())return
 const room=$('roomFields').read()
 if($('roomFields').dataset.live==='1'){
  act({action:'reminder',id:job.id,text:room.agy_reminder,room:{never_complete:room.never_complete,quota_floor:room.quota_floor}},()=>{
   $('settingsRoom').close();toast('已保存，额度保护在下次巡检或交接时生效')
  })
  return
 }
 const runChanged=room.continuous!==job.room.continuous
 const imageChanged=room.image_gen!==Boolean(job.room.image_gen)
 const rebuild=['rules','skills','refs','network'].some(k=>JSON.stringify(room[k])!==JSON.stringify(job.room[k]))
 $('settingsRoom').close()
 act({action:'configure',id:job.id,room},()=>toast(rebuild?'挂载或网络已更新，下轮重建双端会话':imageChanged?'生图权限已更新，下轮重建 AGY 会话，保留 Codex 会话与当前角色':runChanged?(room.continuous?'持续模式已开启':'持续模式已关闭'):'督导已保存，当前角色和会话已保留'))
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

