/* safe CSS.escape polyfill */
(function(){if(!window.CSS)window.CSS={};if(typeof CSS.escape!=='function'){CSS.escape=function(s){return String(s).replace(/[^a-zA-Z0-9_-]/g,function(c){return '\\'+c;});};}})();
/* NEVZ Gantt mockup renderer - see artifacts for full source if truncated */
(function(){
'use strict';
function nvRenderGantt(){
  var board=document.getElementById('nvGanttBoard');
  if(!board)return;
  var ops=(window.allOperationsCache&&window.allOperationsCache.length)?window.allOperationsCache:((window.AdminState&&window.AdminState.operations)||[]);
  var planTasks=Array.isArray(window.aiPanel&&window.aiPanel.lastPlan&&window.aiPanel.lastPlan.tasks)?window.aiPanel.lastPlan.tasks:[];
  function ok(v){var d=new Date(v);return Number.isFinite(d.getTime());}
  var rows=[];
  if(planTasks.some(function(t){return ok(t.start||t.start_date)&&ok(t.end||t.end_date);})){
    rows=planTasks.map(function(t){return Object.assign({},t,{start_date:t.start||t.start_date,end_date:t.end||t.end_date,op_number:String(t.op_number||t.id||'').replace(/^T/i,'')});});
  } else {
    rows=ops.slice();
  }
  rows=rows.filter(function(r){return ok(r.start_date)&&ok(r.end_date);});
  if(!rows.length){board.innerHTML='<div class="nv-gantt-empty"><strong>Плановые даты пока не заданы</strong></div>';return;}
  var min=null,max=null;
  rows.forEach(function(r){var a=new Date(r.start_date),b=new Date(r.end_date);a.setHours(0,0,0,0);b.setHours(0,0,0,0);if(!min||a<min)min=a;if(!max||b>max)max=b;});
  var total=Math.max(1,Math.round((max-min)/86400000)+7);
  function pct(d){return ((new Date(d)-min)/86400000/total)*100;}
  var html='<div class="nv-gantt-board-head"><div class="nv-gantt-corner"></div><div class="nv-gantt-timehead"></div></div><div class="nv-gantt-board-body">';
  rows.forEach(function(r){
    var left=Math.max(0,pct(r.start_date));
    var right=Math.max(left+1,pct(r.end_date));
    var w=Math.min(100-left,right-left);
    var st=String(r.status||'pending');
    var bar='wait';
    if(st==='completed'||st==='done')bar='done';
    else if(st.indexOf('progress')>=0)bar='work';
    if(r.is_critical)bar='crit';
    var prog=bar==='done'?100:(Number(r.progress)||0);
    html+='<div class="nv-gantt-row" data-op="'+String(r.op_number||'')+'">';
    html+='<div class="nv-gantt-left"><div class="nv-gantt-op"><span class="nv-gantt-op-id">#'+String(r.op_number||'')+'</span><span class="nv-gantt-op-name">'+(r.name||'Операция')+'</span></div></div>';
    html+='<div class="nv-gantt-track"><div class="nv-gantt-bar-wrap" style="left:'+left+'%;width:'+w+'%"><div class="nv-gantt-bar nv-gantt-bar--'+bar+(bar==='work'?' is-striped':'')+'"><span class="nv-gantt-bar-pct">'+Math.round(prog)+'%</span></div></div></div></div>';
  });
  html+='</div>';
  board.innerHTML=html;
  var info=document.getElementById('ganttScheduleInfo');
  if(info)info.textContent='В расписании: '+rows.length+' операций';
}
function install(){
  if(window.renderGantt&&window.renderGantt.__nvCustom)return;
  var original=(window.renderGantt&&!window.renderGantt.__nvCustom)?window.renderGantt:null;
  window.__nvOriginalRenderGantt=original||window.__nvOriginalRenderGantt||null;
  window.renderGantt=function(){try{nvRenderGantt();}catch(e){console.error(e);if(typeof window.__nvOriginalRenderGantt==='function')try{window.__nvOriginalRenderGantt.apply(this,arguments);}catch(_e){}}};
  window.renderGantt.__nvCustom=true;
  window.changeGanttView=function(mode){var sel=document.getElementById('ganttViewMode');if(sel&&mode)sel.value=mode;window.renderGantt();};
  window.filterGantt=function(){window.renderGantt();};
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){setTimeout(install,0);});else setTimeout(install,0);
setTimeout(function(){if(window.renderGantt)window.renderGantt.__nvCustom=false;install();},1500);
})();
