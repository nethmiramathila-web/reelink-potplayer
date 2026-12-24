const fs=require('fs'),assert=require('assert'),vm=require('vm');
const html=fs.readFileSync('panel.html','utf8'),js=fs.readFileSync('panel.js','utf8');
const db={};
for(const m of html.matchAll(/id="(.*?)"/g)){
 assert(!db[m[1]]);
 db[m[1]]={hidden:false,firstChild:{},classList:{toggle(){}},style:{},getAttribute(){return ''},removeAttribute(){},focus(){},select(){}};
}
for(const m of js.matchAll(/\$\('([^']+)'\)/g))assert(db[m[1]],m[1]);
let state={live:false,status:'Waiting',config:{enabled:false,online:true,client_id:'',progress:true,episode_names:true}};
const ctx={sessionStorage:{setItem(){}},location:{hash:'#key'},history:{replaceState(){}},document:{getElementById:k=>db[k],querySelectorAll:()=>[]},setInterval(){},fetch:async (url,opt)=>{assert.equal(opt.headers['X-Reelink'],'key');if(url==='/settings') state.config=JSON.parse(opt.body);return {ok:true,json:async()=>state}}};
vm.createContext(ctx);
vm.runInContext(js,ctx);
setImmediate(async()=>{
 assert.equal(db.details.textContent,'Orbit (2025)');
 db.tv.onclick();assert.equal(db.subtitle.textContent,'S02 E04 · Open Water');
 state.config.cinema=true;await ctx.refresh();
 assert.equal(db.subtitle.textContent,'S02E04 ✦ Open Water');
 assert.equal(db.badge.src,'/play.png');
 db.demoPause.onclick();
 assert.equal(db.details.textContent,'Tides · S02E04');
 assert.equal(db.subtitle.textContent,'Paused at 18:24 ✦ 32%');
 assert.equal(db.badge.src,'/pause.png');
 assert.equal(db.time.hidden,true);
 db.demoPause.onclick();assert.equal(db.time.hidden,false);
 db.client_id.value='123456789012345678';db.connect.onsubmit({preventDefault(){}});
 await new Promise(setImmediate);
 assert.equal(db.enabled.checked,true);
 state={...state,media:{title:'Dark',season:2,episode:7},activity:{details:'Dark',state:'S02 E07',timestamps:{start:1,end:8}},position:5,duration:7,version:1};
 await ctx.refresh(); assert.equal(db.details.textContent,'Dark');
 db.edit.onclick();assert.equal(db.season.value,2);
 db.cancel.onclick();
 db.enabled.checked=false;db.enabled.onchange();
 await new Promise(setImmediate);assert.equal(state.config.enabled,false);
 console.log("Panel logic simulation passed");
});
