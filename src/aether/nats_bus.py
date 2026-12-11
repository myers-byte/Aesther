"""NATS JetStream task publisher and bounded result reader."""
import asyncio
import json
import os
import uuid

STREAMS={
    "agent":("AETHER_AGENT",["aether.agent.tasks","aether.agent.results","aether.agent.approvals"]),
    "cpu":("AETHER_CPU",["aether.cpu.tasks","aether.cpu.results"]),
    "cpu-dead":("AETHER_CPU_DLQ",["aether.cpu.dead"]),
    "gpu":("AETHER_GPU",["aether.gpu.tasks","aether.gpu.results"]),
    "agent_dead":("AETHER_AGENT_DLQ",["aether.agent.dead"]),
    "cpu_dead":("AETHER_CPU_DLQ",["aether.cpu.dead"]),
    "gpu_dead":("AETHER_GPU_DLQ",["aether.gpu.dead"]),
    "gpu-dead":("AETHER_GPU_DLQ",["aether.gpu.dead"]),
}
MAX_MESSAGE=16*1024

class BusError(RuntimeError):
    def __init__(self,message,status=503):
        super().__init__(message); self.status=status

class JetStreamBus:
    def __init__(self,url=None):
        self.url=url or os.environ.get("AETHER_NATS_URL","nats://127.0.0.1:4222")

    def _run(self,coroutine):
        try: return asyncio.run(coroutine)
        except RuntimeError as error:
            coroutine.close()
            raise BusError("NATS operation cannot run inside an active event loop: "+str(error))

    async def _connect(self):
        try:
            from nats.aio.client import Client as NATS
        except ImportError:
            raise BusError("nats-py is not installed in this runtime")
        nc=NATS()
        try:
            await nc.connect(servers=[self.url],connect_timeout=2,max_reconnect_attempts=0,allow_reconnect=False)
        except Exception as error:
            raise BusError("NATS connection failed: {0}".format(error))
        return nc

    async def _ensure_stream(self,js,stream,subjects):
        try:
            info = await js.stream_info(stream)
        except Exception:
            try:
                await js.add_stream(
                    name=stream, subjects=subjects, max_msgs=50000,
                    max_bytes=256 * 1024 * 1024, max_age=7 * 24 * 3600,
                    max_msg_size=128 * 1024,
                )
            except Exception:
                try:
                    await js.stream_info(stream)
                except Exception as error:
                    raise BusError("JetStream stream {0} unavailable: {1}".format(stream, error))
            return
        config = info.config
        updates = {}
        current_subjects = set(config.subjects or [])
        if not set(subjects).issubset(current_subjects):
            updates["subjects"] = sorted(current_subjects.union(subjects))
        if config.max_msgs is None or config.max_msgs <= 0 or config.max_msgs > 50000:
            updates["max_msgs"] = 50000
        if config.max_bytes is None or config.max_bytes <= 0 or config.max_bytes > 256 * 1024 * 1024:
            updates["max_bytes"] = 256 * 1024 * 1024
        if config.max_age is None or config.max_age <= 0 or config.max_age > 7 * 24 * 3600:
            updates["max_age"] = 7 * 24 * 3600
        if config.max_msg_size is None or config.max_msg_size <= 0 or config.max_msg_size > 128 * 1024:
            updates["max_msg_size"] = 128 * 1024
        if updates:
            try:
                for key, value in updates.items():
                    setattr(config, key, value)
                await js.update_stream(config=config)
            except Exception as error:
                raise BusError("JetStream stream {0} limits unavailable: {1}".format(stream, error))

    async def _publish(self,kind,subject,message):
        stream,subjects=STREAMS[kind]
        payload=json.dumps(message,separators=(",",":"),sort_keys=True).encode()
        if len(payload)>MAX_MESSAGE: raise BusError("Task payload exceeds 16 KiB",413)
        nc=await self._connect()
        try:
            js=nc.jetstream()
            await self._ensure_stream(js,stream,subjects)
            ack=await js.publish(subject,payload,timeout=3)
            return {"status":"published","task_id":message["id"],"stream":ack.stream,"sequence":ack.seq}
        except BusError: raise
        except Exception as error: raise BusError("JetStream publish failed: {0}".format(error))
        finally:
            try: await nc.drain()
            except Exception: pass

    def publish_agent(self,tool,args):
        allowed={"host_status","memory_snapshot","sha256_text"}
        if tool not in allowed or not isinstance(args,dict):
            raise BusError("Agent tool is not in the read-only allowlist",400)
        if tool=="sha256_text" and (not isinstance(args.get("text",""),str) or len(args.get("text",""))>8192):
            raise BusError("sha256_text accepts at most 8192 characters",400)
        task={"id":uuid.uuid4().hex,"tool":tool,"args":args}
        return self._run(self._publish("agent","aether.agent.tasks",task))

    def publish_cpu(self,kind,values):
        if kind=="sha256":
            text=values.get("text","")
            if not isinstance(text,str) or len(text)>65536: raise BusError("CPU SHA-256 text is too large",400)
            payload={"text":text}
        elif kind=="sum_ints":
            items=values.get("values")
            if not isinstance(items,list) or len(items)>4000 or any(type(v) is not int for v in items):
                raise BusError("sum_ints requires at most 4000 integer values",400)
            payload={"values":items}
        else: raise BusError("CPU task kind is not allowlisted",400)
        task={"id":uuid.uuid4().hex,"kind":kind,**payload}
        return self._run(self._publish("cpu","aether.cpu.tasks",task))

    def publish_gpu(self,kind,values):
        if kind=="capability_probe":
            payload={}
        elif kind=="onnx_inference":
            model=values.get("model")
            tensor=values.get("input")
            if not isinstance(model,str) or not model.endswith(".onnx") or model.startswith("/") or ".." in model.split("/"):
                raise BusError("GPU model must be a relative .onnx path in the offline model cache",400)
            if not isinstance(tensor,list) or len(tensor)>100000 or any(type(v) not in (int,float) for v in tensor):
                raise BusError("GPU input must be a bounded numeric list",400)
            payload={"model":model,"input":tensor}
        else: raise BusError("GPU task kind is not allowlisted",400)
        task={"id":uuid.uuid4().hex,"kind":kind,**payload}
        return self._run(self._publish("gpu","aether.gpu.tasks",task))

    async def _status(self):
        nc=await self._connect()
        try:
            js=nc.jetstream(); result={}
            for kind,(stream,_subjects) in STREAMS.items():
                try:
                    info=await js.stream_info(stream)
                    result[kind]={"exists":True,"messages":info.state.messages,"last_sequence":info.state.last_seq}
                except Exception:
                    result[kind]={"exists":False,"messages":0,"last_sequence":0}
            return {"available":True,"url":self.url,"streams":result}
        finally:
            try: await nc.drain()
            except Exception: pass

    def status(self): return self._run(self._status())

    async def _results(self,limit):
        nc=await self._connect()
        try:
            js=nc.jetstream(); results=[]
            subjects={
                "agent":("AETHER_AGENT",["aether.agent.results","aether.agent.approvals"]),
                "agent-dead":("AETHER_AGENT_DLQ",["aether.agent.dead"]),
                "cpu":("AETHER_CPU",["aether.cpu.results"]),
                "cpu-dead":("AETHER_CPU_DLQ",["aether.cpu.dead"]),
                "gpu":("AETHER_GPU",["aether.gpu.results"]),
                "gpu-dead":("AETHER_GPU_DLQ",["aether.gpu.dead"]),
            }
            for kind,(stream,filters) in subjects.items():
                for subject in filters:
                    try: msg=await js.get_last_msg(stream,subject)
                    except Exception: continue
                    try: payload=json.loads(msg.data)
                    except (ValueError,TypeError): payload={"error":"invalid result JSON"}
                    results.append({"kind":kind,"subject":msg.subject,"sequence":msg.seq,"data":payload})
            results.sort(key=lambda item:item.get("sequence") or 0)
            return {"results":results[-limit:]}
        finally:
            try: await nc.drain()
            except Exception: pass

    def results(self,limit=20):
        if type(limit) is not int or not 1<=limit<=50: raise BusError("Result limit must be 1..50",400)
        return self._run(self._results(limit))
