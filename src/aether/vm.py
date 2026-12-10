"""Local QEMU lifecycle manager. No shell interpolation; host mutations are explicit."""
import json, os, shutil, signal, subprocess, time
from pathlib import Path
from .config import VM_DIR, DEFAULT_DISK

class VMError(RuntimeError): pass

class VMManager:
    def __init__(self,vm_dir=VM_DIR,disk=DEFAULT_DISK):
        self.vm_dir,self.disk=Path(vm_dir),Path(disk); self.vm_dir.mkdir(parents=True,exist_ok=True)
    def _paths(self,vm_id):
        if vm_id!="default": raise VMError("Only the configured default VM is enabled")
        return self.vm_dir/"default.json",self.vm_dir/"default.log"
    def _write(self,state):
        path,_=self._paths("default"); tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state,indent=2)+"\n"); os.replace(tmp,path)
    def _proc_start_ticks(self,pid):
        try:
            raw=Path("/proc/{0}/stat".format(pid)).read_text()
            fields=raw[raw.rfind(")")+2:].split()
            return fields[19], fields[0]
        except (OSError,IndexError):
            return None,None

    def _read(self):
        path,_=self._paths("default")
        if not path.exists(): return {"id":"default","status":"stopped","pid":None,"disk":str(self.disk)}
        try: state=json.loads(path.read_text())
        except (OSError,json.JSONDecodeError): raise VMError("VM state file is unreadable")
        pid=state.get("pid")
        if pid:
            ticks,proc_state=self._proc_start_ticks(pid)
            if ticks is None or (state.get("proc_start_ticks") and ticks!=state["proc_start_ticks"]) or proc_state=="Z":
                try: os.waitpid(int(pid),os.WNOHANG)
                except (ChildProcessError,ProcessLookupError): pass
                state.update(status="stopped",pid=None,paused=False); self._write(state)
            else:
                try: os.kill(int(pid),0); state["status"]="paused" if state.get("paused") else "running"
                except ProcessLookupError: state.update(status="stopped",pid=None,paused=False); self._write(state)
                except PermissionError: state["status"]="unknown"
        return state
    def status(self): return self._read()
    def preflight(self):
        qemu,img=shutil.which("qemu-system-x86_64"),shutil.which("qemu-img")
        kvm=Path("/dev/kvm").exists() and os.access("/dev/kvm",os.R_OK|os.W_OK)
        return {"qemu":qemu,"qemu_img":img,"kvm_device":kvm,"disk_exists":self.disk.is_file(),
        "disk":str(self.disk),"tcg_available":bool(qemu),"kvm_available":bool(qemu and kvm),
        "ready_for_tcg":bool(qemu and self.disk.is_file()),"ready_for_kvm":bool(qemu and kvm and self.disk.is_file())}
    def create_disk(self,size_gib=16):
        if type(size_gib) is not int or not 4<=size_gib<=512: raise VMError("Disk size must be an integer from 4 to 512 GiB")
        tool=shutil.which("qemu-img")
        if not tool: raise VMError("qemu-img is not installed")
        self.disk.parent.mkdir(parents=True,exist_ok=True)
        if self.disk.exists(): raise VMError("Refusing to overwrite an existing virtual disk")
        subprocess.run([tool,"create","-f","qcow2",str(self.disk),str(size_gib)+"G"],check=True,capture_output=True,text=True,timeout=60)
        return {"disk":str(self.disk),"size_gib":size_gib,"created":True}
    def start(self,memory_mib=2048,cpus=2,accelerator="auto"):
        if self._read().get("status") in ("running","paused"): raise VMError("VM is already active")
        if not self.disk.is_file(): raise VMError("Virtual disk missing; create it first")
        if type(memory_mib) is not int or not 512<=memory_mib<=65536: raise VMError("Memory must be 512–65536 MiB")
        if type(cpus) is not int or not 1<=cpus<=64: raise VMError("CPU count must be 1–64")
        if accelerator not in ("auto","kvm","tcg"): raise VMError("Accelerator must be auto, kvm or tcg")
        qemu=shutil.which("qemu-system-x86_64")
        if not qemu: raise VMError("qemu-system-x86_64 is not installed")
        kvm=Path("/dev/kvm").exists() and os.access("/dev/kvm",os.R_OK|os.W_OK)
        if accelerator=="kvm" and not kvm: raise VMError("KVM requested but /dev/kvm is unavailable")
        selected="kvm" if accelerator=="kvm" or (accelerator=="auto" and kvm) else "tcg"
        _,log_path=self._paths("default"); log=log_path.open("ab",buffering=0)
        cmd=[qemu,"-name","aether-default","-machine","q35","-accel",selected,"-m",str(memory_mib),"-smp",str(cpus),
        "-drive","file={0},if=virtio,format=qcow2".format(self.disk),"-nic","user,model=virtio-net-pci",
        "-display","none","-serial","stdio","-monitor","none","-no-reboot"]
        try: proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True,close_fds=True)
        finally: log.close()
        time.sleep(.25)
        if proc.poll() is not None: raise VMError("QEMU exited during startup; inspect VM log")
        ticks,_=self._proc_start_ticks(proc.pid)
        if ticks is None:
            proc.terminate()
            raise VMError("Cannot verify QEMU process identity through procfs")
        state={"id":"default","status":"running","pid":proc.pid,"proc_start_ticks":ticks,"paused":False,"accelerator":selected,
        "memory_mib":memory_mib,"cpus":cpus,"disk":str(self.disk),"started_at":time.time()}
        self._write(state); return state
    def _signal(self,sig):
        state=self._read(); pid=state.get("pid")
        if not pid or state.get("status") not in ("running","paused"): raise VMError("VM is not running or process identity cannot be verified")
        try: os.kill(int(pid),sig)
        except ProcessLookupError: raise VMError("VM process has exited")
        state["paused"]=sig==signal.SIGSTOP; state["status"]="paused" if state["paused"] else "running"
        self._write(state); return state
    def pause(self): return self._signal(signal.SIGSTOP)
    def resume(self): return self._signal(signal.SIGCONT)
    def stop(self):
        state=self._read(); pid=state.get("pid")
        if not pid or state.get("status")=="stopped": return {"id":"default","status":"stopped","pid":None}
        if state.get("status") not in ("running","paused"): raise VMError("Refusing to signal an unverified VM process")
        try: os.kill(int(pid),signal.SIGTERM)
        except ProcessLookupError: pass
        deadline=time.time()+8
        while time.time()<deadline:
            try:
                waited,_=os.waitpid(int(pid),os.WNOHANG)
                if waited==int(pid): break
            except (ChildProcessError,ProcessLookupError):
                try: os.kill(int(pid),0)
                except ProcessLookupError: break
            time.sleep(.1)
        else:
            try: os.kill(int(pid),signal.SIGKILL)
            except ProcessLookupError: pass
        state.update(status="stopped",pid=None,paused=False,stopped_at=time.time()); self._write(state); return state
    def snapshot(self,name):
        if not isinstance(name,str) or not name or len(name)>48 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in name):
            raise VMError("Snapshot name may contain only letters, numbers, _ and -")
        if self._read().get("status")!="stopped": raise VMError("Stop the VM before snapshotting")
        tool=shutil.which("qemu-img")
        if not tool: raise VMError("qemu-img is not installed")
        dest=self.vm_dir/(name+".qcow2")
        if dest.exists(): raise VMError("Snapshot already exists")
        subprocess.run([tool,"convert","-O","qcow2",str(self.disk),str(dest)],check=True,capture_output=True,text=True,timeout=300)
        return {"snapshot":name,"path":str(dest),"created":True}
