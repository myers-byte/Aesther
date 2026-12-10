/* Shared STOCHASTICA runtime adapter — one implementation for all engine frames. */
(function(root){
 'use strict';
 const PROTOCOL='stochastica.runtime.v1';
 function attach(config){
  if(!config||!['convergence','autonomous'].includes(config.app)||typeof config.read!=='function'||typeof config.command!=='function')throw new TypeError('Invalid STOCHASTICA runtime adapter configuration');
  let seq=0;
  function publish(){
   try{
    const payload=config.read();
    if(!payload||typeof payload!=='object')return;
    root.parent.postMessage({protocol:PROTOCOL,kind:'telemetry',app:config.app,seq:++seq,at:Date.now(),payload},root.location.origin);
   }catch(_){}
  }
  root.addEventListener('message',e=>{
   if(e.source!==root.parent||e.origin!==root.location.origin)return;
   const d=e.data;if(!d||d.protocol!==PROTOCOL||d.kind!=='command'||typeof d.id!=='string')return;
   if(d.action==='arm'||d.action==='disarm'){try{config.command(d.action);}catch(_){}}
  });
  publish();return root.setInterval(publish,1000);
 }
 root.StochasticaRuntime=Object.freeze({attach,protocol:PROTOCOL});
})(window);
