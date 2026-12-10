import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
import { chromium } from 'playwright';
const server=spawn('python',['-m','http.server','8765','--bind','127.0.0.1'],{stdio:'ignore'});
let browser;
try {
 let ready=false;
 for(let i=0;i<40;i++){try{const r=await fetch('http://127.0.0.1:8765/stochastica/');if(r.ok){ready=true;break;}}catch{} await delay(250);}
 if(!ready)throw new Error('local HTTP server did not become ready');
 browser=await chromium.launch({headless:true});const page=await browser.newPage();
 await page.goto('http://127.0.0.1:8765/stochastica/',{waitUntil:'domcontentloaded'});
 await page.waitForFunction(()=>document.querySelector('#rt-convergence')?.textContent.includes('LIVE')&&document.querySelector('#rt-autonomous')?.textContent.includes('LIVE'),null,{timeout:30000});
 await page.locator('#rt-arm').click();
 await page.waitForFunction(()=>document.querySelector('#rt-control-status')?.textContent.includes('Command acknowledged'),null,{timeout:10000});
 await page.locator('#rt-disarm').click();
 await page.waitForFunction(()=>document.querySelector('#rt-control-status')?.textContent.includes('Command acknowledged'),null,{timeout:10000});
 await page.locator('[data-view="crypto"]').click();
 await page.waitForFunction(()=>Array.from(document.querySelectorAll('iframe')).some(f=>/secure-rng\.html/.test(f.src)),null,{timeout:10000});
 const cryptoPage=page.frame({url:/secure-rng\.html/});
 if(!cryptoPage)throw new Error('secure crypto iframe was not found after its source loaded');
 await cryptoPage.locator('#gen').click();
 await cryptoPage.waitForFunction(()=>document.querySelector('#random')?.textContent.includes('SHA-256 fingerprint:'),undefined,{timeout:10000});
 const seedOutput=await cryptoPage.locator('#random').textContent();
 if(!seedOutput.includes('Raw seed bytes are never displayed or copied.')||/^[a-f0-9]{64}/i.test(seedOutput))throw new Error('secure seed display regression');
 console.log('Chromium E2E passed: both engines, arm/disarm acknowledgements, CSPRNG lab');
} finally {if(browser)await browser.close();server.kill('SIGTERM');}
