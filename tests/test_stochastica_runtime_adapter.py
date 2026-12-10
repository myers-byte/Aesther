from pathlib import Path
import subprocess
import textwrap

ROOT = Path(__file__).resolve().parents[1]


def test_shared_runtime_adapter_validates_snapshots_and_acknowledges_commands():
    adapter = ROOT / "stochastica" / "runtime-adapter.js"
    harness = textwrap.dedent(r"""
      const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
      const source=fs.readFileSync(process.argv[1],'utf8'),outbound=[];
      let receive,interval,callback;
      const parent={postMessage:(data,origin)=>outbound.push({data,origin})};
      const root={parent,location:{origin:'https://aether.test'},addEventListener:(n,cb)=>{if(n==='message')receive=cb;},setInterval:(cb,ms)=>{callback=cb;interval=ms;return 7;},Date};
      vm.runInNewContext(source,{window:root,Object,TypeError,Set,String});
      let delivered=[],reads=0;
      const payload=()=>({armed:false,div:0,grip:0,err:0,rate:0,pool:0,samples:0,ledger:0,perm:0,scene:'',sources:{imu:'IDLE'}});
      assert.equal(root.StochasticaRuntime.attach({app:'convergence',read:()=>{reads++;return payload();},command:async a=>{delivered.push(a);}}),7);
      assert.equal(interval,1000);assert.equal(outbound.length,1);assert.equal(outbound[0].data.kind,'telemetry');
      assert.equal(root.StochasticaRuntime.validSnapshot(payload()),true);
      assert.equal(root.StochasticaRuntime.validSnapshot({...payload(),div:Infinity}),false);
      callback();assert.equal(outbound.at(-1).data.seq,2);assert.equal(reads,2);
      const msg=(action,id='test-id',source=parent,origin='https://aether.test')=>({source,origin,data:{protocol:'stochastica.runtime.v1',kind:'command',id,action}});
      (async()=>{
        receive(msg('arm'));await new Promise(r=>setImmediate(r));
        assert.deepEqual(delivered,['arm']);assert.equal(outbound.at(-1).data.kind,'command-result');assert.equal(outbound.at(-1).data.ok,true);
        const count=outbound.length;receive(msg('arm'));await new Promise(r=>setImmediate(r));assert.equal(outbound.length,count);
        receive(msg('disarm','bad-origin',parent,'https://attacker.test'));receive(msg('disarm','bad-source',{},'https://aether.test'));
        receive(msg('shutdown'));receive(msg('arm',''));await new Promise(r=>setImmediate(r));assert.deepEqual(delivered,['arm']);
        receive(msg('disarm','valid-2'));await new Promise(r=>setImmediate(r));assert.deepEqual(delivered,['arm','disarm']);
        console.log('runtime contract checks passed');
      })().catch(e=>{console.error(e);process.exitCode=1});
    """)
    result = subprocess.run(["node", "-e", harness, str(adapter)], cwd=ROOT, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "runtime contract checks passed" in result.stdout
