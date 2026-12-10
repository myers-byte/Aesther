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
 const cryptoFrame=page.frameLocator('iframe[src*="secure-rng.html"]');
 await cryptoFrame.locator('#gen').click();
 await cryptoFrame.locator('#random').filter({hasText:'SHA-256 fingerprint:'}).waitFor({timeout:10000});
 const seedOutput=await cryptoFrame.locator('#random').textContent();
 if(!seedOutput.includes('SHA-256 fingerprint:')||!seedOutput.includes('Raw seed bytes are never displayed or copied.'))throw new Error('secure seed display regression');
 await page.locator('[data-view="harvester"]').click();
 const harvester=page.frameLocator('iframe[title="HARVESTER safe diagnostics"]');
 await harvester.locator('#credited').filter({hasText:'0 bits'}).waitFor({timeout:10000});
 await harvester.locator('#audit').click();
 await harvester.locator('#auditout').filter({hasText:'Sealed 1 events'}).waitFor({timeout:10000});
 await harvester.locator('#merkle-test').click();
 await harvester.locator('#merkle').filter({hasText:'BATCH 1'}).waitFor({timeout:30000});
 await harvester.locator('#verify').click();
 await harvester.locator('#auditout').filter({hasText:'PASS'}).waitFor({timeout:10000});
 await page.locator('[data-view="platform"]').click();
 await page.locator('#run-probes').click();
 await page.waitForFunction(()=>document.querySelector('#probe-summary')?.textContent.includes('/30 available'),null,{timeout:30000});
 console.log('Chromium E2E passed: both engines, arm/disarm acknowledgements, CSPRNG, HARVESTER audit, 30-capability matrix');
} finally {if(browser)await browser.close();server.kill('SIGTERM');}
