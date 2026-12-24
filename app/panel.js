'use strict';
const $ = id => document.getElementById(id);
const token = location.hash.slice(1) || sessionStorage.getItem("reelink");
if (token) sessionStorage.setItem('reelink',token);
history.replaceState({},'', '/');
let data, editingId=false, series=false, pausedDemo=false, editingVersion, busy=false, stopped=false, failures=0;
const keys = ['cinema','blue_badges','enabled','online','episode_names','progress','hide_paused','matched_only'];
function error(msg='') {
  $('error').textContent=msg;
  $('error').hidden=!msg;
}
async function api(path,body) {
  const req={headers:{'X-Reelink':token||'', 'Content-Type':'application/json'},cache:'no-store'};
  if(body){req.method='POST';req.body=JSON.stringify(body)}
  const res=await fetch('/'+path,req);
  const json=await res.json();
  if(!res.ok) throw Error(json.error||'Reopen Reelink from its tray icon.');
  return json;
}
function time(sec) {
  sec=Math.max(0,Math.floor(sec));
  const two=n=>String(n).padStart(2,'0');
  return (sec>=3600?two(Math.floor(sec/3600))+':':'')+two(Math.floor(sec/60)%60)+':'+two(sec%60);
}
function render(s){
  data=s;
  const c=s.config,setup=!c.client_id||editingId;
  $('saved').hidden=setup;
  $('saved').textContent='Application ID  ·  '+c.client_id;
  $('connect').hidden=!setup;
  $('change').hidden=setup;
  $('cancelid').hidden=!c.client_id;
  $('start').firstChild.textContent=c.client_id?'Save changes ':'Save & start sharing ';
  $('status').textContent=s.status;
  $('led').classList.toggle('live',s.live);
  for(const k of keys) $(k).checked=c[k];
  $('matchhint').textContent=c.online?'Hide unrecognized files until you correct them.':'With lookup off, only manually edited titles can appear.';
  $('enabled').disabled=!c.client_id;
  $('sharelabel').textContent=c.enabled?'Sharing on':'Share activity';
  const demo=!s.media;
  const paused=demo?pausedDemo:s.paused;
  $('badgeOption').hidden=!c.cinema;
  $('stage').classList.toggle('cinema',!!c.cinema);
  $('demoPause').hidden=!demo;
  $('demoPause').textContent=pausedDemo?'Resume preview':'Pause preview';
  $('tabs').hidden=!demo;
  $('edit').hidden=demo||!$('editor').hidden;
  if (demo||s.version!==editingVersion) {
    $('editor').hidden=true;
    $('edit').hidden=demo;
  }
  $('film').classList.toggle('chosen',!series);
  $('tv').classList.toggle('chosen',series);
  const sample=series?{details:'Tides',state:c.episode_names?'S02 E04 · Open Water':'TV Series · S02 E04'}:{details:'Orbit (2025)',state:'Movie'};
  const pos=demo?(series?1104:1543):s.position, dur=demo?(series?3480:6473):s.duration;
  if(c.cinema){
    if(paused){
      if(series)sample.details+=' · S02E04';
      sample.state=c.progress?'Paused at '+time(pos)+' ✦ '+Math.round(100*pos/dur)+'%':'Paused';
    }else{
      sample.state=series?(c.episode_names?'S02E04 ✦ Open Water':'TV Series ✦ S02E04'):(c.progress?'Movie ✦ 1h 47m':'Movie');
    }
  }else if(paused)sample.state='Paused · '+sample.state;
  const a=demo?sample:s.activity;
  const icon=paused?'/pause.png':'/play.png';
  $('badge').hidden=!c.cinema||(!demo&&!a.assets?.small_image);
  if(!$('badge').hidden&&$('badge').getAttribute('src')!==icon)$('badge').src=icon;
  $('badge').title=paused?'Paused':'Now playing';
  $('poster').title=a.assets?.large_text||a.details;
  $('details').textContent=$('details').title=a.details;
  $('subtitle').textContent=$('subtitle').title=a.state;
  $('print').hidden=!demo;
  $('print').classList.toggle('series',series);
  $('printTitle').textContent=series?'TIDES':'ORBIT';
  const image=a.assets?.large_image||'';
  if($('cover').getAttribute('src')!==image){
    $('cover').hidden=true;
    if(image)$('cover').src=image;
    else $('cover').removeAttribute('src');
  }
  $('time').hidden=paused||!c.progress||(!demo&&!a.timestamps);
  $('elapsed').textContent=time(pos||0);
  $('total').textContent=time(dur||0);
  $('fill').style.width=(dur?Math.min(100,100*pos/dur):0)+'%';
  $('note').textContent=demo?(paused&&c.hide_paused?'Hidden on Discord while paused':'Example only'):
    s.pending?'Searching for artwork…':s.manual?'Edited for this video':s.paused?'Paused in PotPlayer':s.media.source?'Playing in PotPlayer':'Detected from filename';
  $('source').textContent=demo?'':s.media.source;
}
$('cover').onload=()=>{$('cover').hidden=false};
$('cover').onerror=()=>{$('cover').hidden=true};
async function refresh(){
  if(busy||stopped)return;
  try{
    const s=await api('state');
    if(!busy&&!stopped&&(!data||s.config.client_id===data.config.client_id||!editingId))render(s);
    if(failures>1)error();
    failures=0;
  }catch(e){
    if(++failures>1&&!stopped){
      $('status').textContent='Disconnected';
      $('led').classList.remove('live');
      error('Reopen Reelink from the tray or run Start.cmd again.');
    }
  }
}
async function post(route,values,done=()=>{}){
  if(busy||stopped)return;
  busy=true;
  error();
  try{
    const state=await api(route,values);
    done();
    if(!stopped)render(state);
  }catch(e){if(data)render(data);error(e.message)}
  finally{busy=false}
}
$('connect').onsubmit=e=>{
  e.preventDefault();
  if(!data)return;
  post('settings',{...data.config,client_id:$('client_id').value.trim(),enabled:!data.config.client_id||data.config.enabled},()=>{editingId=false});
};
$('change').onclick=()=>{editingId=true;$('client_id').value=data.config.client_id;render(data);$('client_id').select()};
$('cancelid').onclick=()=>{editingId=false;render(data);error()};
for(const k of keys)$(k).onchange=()=>{
  if(!data)return;
  const config={...data.config,[k]:$(k).checked};

  post('settings',config);
};
$('demoPause').onclick=()=>{pausedDemo=!pausedDemo;if(data)render(data)};
$('film').onclick=()=>{series=false;if(data)render(data)};
$('tv').onclick=()=>{series=true;if(data)render(data)};
$('edit').onclick=()=>{
  const m=data.media;
  editingVersion=data.version;
  $('editor').hidden=false;
  $('edit').hidden=true;
  $('name').value=m.title==='Private video'?'':m.title;
  for(const k of ['year','season','episode'])$(k).value=m[k]??'';
  $('art').value=data.custom_art||'';
  $('name').focus();
};
function cancel(){ $('editor').hidden=true;$('edit').hidden=!data.media;error() }
$('cancel').onclick=cancel;
$('editor').onsubmit=e=>{
  e.preventDefault();
  post('correct',{version:editingVersion,title:$('name').value,year:$('year').value,season:$('season').value,episode:$('episode').value,artwork:$('art').value},cancel);
};
$('reset').onclick=()=>post('correct',{version:editingVersion,reset:true},cancel);
$('quit').onclick=()=>post('quit',{},()=>{
  stopped=true;
  $('status').textContent='Reelink closed. You can close this tab.';
  $('led').classList.remove('live');
  document.querySelectorAll('button,input').forEach(el=>el.disabled=true);
  $('enabled').checked=false;
  $('sharelabel').textContent='Stopped';
});
refresh();
setInterval(refresh,1300);
