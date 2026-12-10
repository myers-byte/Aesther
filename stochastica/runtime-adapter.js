/* Shared STOCHASTICA runtime adapter — validated telemetry and acknowledged control. */
(function(root){
 'use strict';
 const PROTOCOL='stochastica.runtime.v1', APPS=['convergence','autonomous'];
 const finite=v=>typeof v==='number'&&Number.isFinite(v);
 function validSnapshot(p){return !!p&&typeof p==='object'&&!Array.isArray(p)&&['div','grip','err','rate','pool','samples','ledger','perm'].every(k=>finite(p[k]))&&typeof p.armed==='boolean'&&typeof p.scene==='string'&&!!p.sources&&typeof p.sources==='object'&&!Array.isArray(p.sources)&&Object.entries(p.sources).every(([k,v])=>typeof k==='string'&&typeof v==='string');}
 function attach(config){
  if(!config||!APPS.includes(config.app)||typeof config.read!=='function'||typeof config.command!=='function')throw new TypeError('Invalid STOCHASTICA runtime adapter configuration');
  let seq=0;const seen=new Set();
  const post=message=>{try{root.parent.postMessage(message,root.location.origin)}catch(_){}};
  function publish(){try{const payload=config.read();if(!validSnapshot(payload))return;post({protocol:PROTOCOL,kind:'telemetry',app:config.app,seq:++seq,at:Date.now(),payload});}catch(_){}}
  root.addEventListener('message',async e=>{
   if(e.source!==root.parent||e.origin!==root.location.origin)return;
   const d=e.data;if(!d||d.protocol!==PROTOCOL||d.kind!=='command'||typeof d.id!=='string'||!d.id||d.id.length>128)return;
   if(!['arm','disarm'].includes(d.action)||seen.has(d.id))return;
   seen.add(d.id);if(seen.size>256)seen.delete(seen.values().next().value);
   let ok=true,error='';try{await config.command(d.action,d.id)}catch(err){ok=false;error=String(err&&err.message||err).slice(0,160)}
   post({protocol:PROTOCOL,kind:'command-result',app:config.app,id:d.id,action:d.action,ok,error,at:Date.now()});
  });
  publish();return root.setInterval(publish,1000);
 }
 root.StochasticaRuntime=Object.freeze({attach,protocol:PROTOCOL,validSnapshot});
})(window);
