import { chromium } from 'playwright';
const base=process.env.STOCHASTICA_BASE_URL||'http://127.0.0.1:8787';
const browser=await chromium.launch({headless:true,args:['--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream']});
const context=await browser.newContext();await context.grantPermissions(['microphone'],{origin:base});
const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(String(e)));
try{
 const response=await page.goto(base+'/stochastica/engineering.html',{waitUntil:'domcontentloaded'});
 if(!response?.ok())throw new Error('v19 engineering UI HTTP '+response?.status());
 if(await page.locator('#perm').isVisible())await page.locator('#pmClose').click();
 const tabs=page.locator('nav button[data-t]'),count=await tabs.count();
 if(count!==29)throw new Error('expected 29 v19 tabs including Cognition AI; found '+count);
 for(let i=0;i<count;i++){const tab=tabs.nth(i),key=await tab.getAttribute('data-t');await tab.click();const active=await page.locator('main section.on').getAttribute('id');if(active!=='t-'+key)throw new Error('tab '+key+' activated '+active);}
 const duplicates=await page.evaluate(()=>{const ids=[...document.querySelectorAll('[id]')].map(x=>x.id);return ids.filter((v,i)=>ids.indexOf(v)!==i)});
 if(duplicates.length)throw new Error('duplicate DOM ids: '+duplicates.join(','));
 // The page writes errors to its own log instead of raising them, so each measurement must show its result.
 for(const [button,output,text] of [['bESP','certOut','ESP contraction'],['bMC','certOut','MC ='],['bKQ','certOut','effective rank'],['bNarma','benchOut','NMSE'],['bTune','benchOut','auto-tune']]){
  if(button==='bTune')await page.evaluate(()=>{const o=document.createElement('option');o.value='<img src=x>';o.selected=true;document.querySelector('#tuneObj').append(o)});
  await page.evaluate(id=>document.getElementById(id).click(),button);
  await page.waitForFunction(([id,wanted])=>document.getElementById(id).textContent.includes(wanted),[output,text],{timeout:90000});
 }
 if(await page.locator('#benchOut img').count())throw new Error('a typed setting became markup');
 const safe=await page.evaluate(()=>({zero:Object.values(SRC).every(s=>s.credit===0),fortuna:window.STOCHASTICA_FORTUNA.getStatus()}));
 if(!safe.zero)throw new Error('a browser source has non-zero entropy credit');
 await page.waitForFunction(()=>window.STOCHASTICA_FORTUNA.getStatus().seeded,undefined,{timeout:15000});
 const fortuna=await page.evaluate(()=>window.STOCHASTICA_FORTUNA.getStatus());
 if((fortuna.sourceBits['os-csprng-seed']||0)<256)throw new Error('Fortuna was not seeded from the OS CSPRNG path');
 await page.waitForFunction(async()=>{const s=await(await fetch('/stochastica/runtime-status',{cache:'no-store'})).json();return(s.reservoir?.browser_feature_events||0)>0},undefined,{timeout:20000});
 await page.locator('nav button[data-t="cognition"]').click();
 await page.waitForFunction(()=>document.querySelector('#cogModel')?.textContent!=='LOADING',undefined,{timeout:10000});
 await page.waitForFunction(async()=>{const s=await(await fetch('/stochastica/cognition/status',{cache:'no-store'})).json();return s.available_training_samples>=10},undefined,{timeout:10000});
 await page.waitForFunction(async()=>{const x=await(await fetch('/stochastica/cognition/status',{cache:'no-store'})).json();return x.model.training_samples>0;},undefined,{timeout:30000});
 const model=await page.evaluate(async()=>await(await fetch('/stochastica/cognition/status',{cache:'no-store'})).json());
 if(model.model.training_samples<1||model.model.weights.length!==33||model.model.sensor_entropy_credit_bits!==0||model.model.weights_sha256.length!==64)throw new Error('trained cognition model contract failed');
 const harvester=await page.goto(base+'/stochastica/harvester.html',{waitUntil:'domcontentloaded'});
 if(!harvester?.ok())throw new Error('standalone Harvester HTTP '+harvester?.status());
 if(errors.length)throw new Error('browser page errors: '+errors.join(' | '));
 console.log('STOCHASTICA v19 acceptance passed: 29 tabs, unique ids, zero sensor entropy credit, OS-CSPRNG Fortuna seed, browser feature ingestion, temporal cognition training, persisted 33-weight readout and standalone Harvester route.');
}finally{await context.close();await browser.close();}
