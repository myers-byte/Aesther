/* HARVESTER v2: cryptographic bytes from crypto.getRandomValues (browser OS CSPRNG) only.
 * Sensor/timing streams remain telemetry and receive zero cryptographic entropy credit.
 * No custom PRNG, counter stream, or claimed SP 800-90B estimator is used.
 */
(function(root){
 'use strict';const MAX=65536;
 function bytes(length,provider=root.crypto){
  if(!Number.isSafeInteger(length)||length<0||length>16*1024*1024)throw new RangeError('length must be an integer from 0 to 16 MiB');
  if(!provider||typeof provider.getRandomValues!=='function')throw new Error('OS-backed WebCrypto CSPRNG unavailable');
  const out=new Uint8Array(length);
  for(let i=0;i<length;i+=MAX)provider.getRandomValues(out.subarray(i,Math.min(length,i+MAX)));
  return out;
 }
 async function deriveHkdfAes256(seed,info,provider=root.crypto){
  if(!(seed instanceof Uint8Array)||seed.byteLength<32)throw new TypeError('at least 32 bytes of CSPRNG seed required');
  const salt=bytes(32,provider),ikm=await provider.subtle.importKey('raw',seed,'HKDF',false,['deriveKey']);
  const key=await provider.subtle.deriveKey({name:'HKDF',hash:'SHA-256',salt,info:new TextEncoder().encode(String(info||'stochastica-harvester-v2'))},ikm,{name:'AES-GCM',length:256},false,['encrypt','decrypt']);
  return {key,salt};
 }
 root.StochasticaHarvester=Object.freeze({version:2,source:'WebCrypto OS CSPRNG',entropyCredit:'OS CSPRNG only; sensor/timing credit = 0',bytes,deriveHkdfAes256});
})(window);
