"""Local QEMU lifecycle manager with disk-guest and Buildroot AetherOS boot modes."""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path
from .config import VM_DIR,DEFAULT_DISK,ROOT

class VMError(RuntimeError): pass

class VMManager:
    def __init__(self,vm_dir=VM_DIR,disk=DEFAULT_DISK):
        self.vm_dir,self.disk=Path(vm_dir),Path(disk)
        self.vm_dir.mkdir(parents=True,exist_ok=True)

    def _paths(self,vm_id):
        if vm_id!="default": raise VMError("Only the configured default VM is enabled")
        return self.vm_dir/"default.json",self.vm_dir/"default.log"

    def _write(self,state):
        path,_=self._paths("default")
        tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state,indent=2)+"\n")
        os.replace(tmp,path)

    def _proc_info(self,pid):
        try:
            raw=Path("/proc/{0}/stat".format(pid)).read_text()
            fields=raw[raw.rfind(")")+2:].split()
            return fields[19],fields[0]
        except (OSError,IndexError):
            return None,None

    def _read(self):
        path,_=self._paths("default")
        if not path.exists():
            return {"id":"default","status":"stopped","pid":None,"disk":str(self.disk)}
        try: state=json.loads(path.read_text())
        except (OSError,json.JSONDecodeError): raise VMError("VM state file is unreadable")
        pid=state.get("pid")
        if pid:
            ticks,proc_state=self._proc_info(pid)
            expected=state.get("proc_start_ticks")
            if ticks is None or proc_state=="Z" or (expected and ticks!=expected):
                try: os.waitpid(int(pid),os.WNOHANG)
                except (ChildProcessError,ProcessLookupError): pass
                state.update(status="stopped",pid=None,paused=False)
                self._write(state)
            elif not expected:
                try: args=Path("/proc/{0}/cmdline".format(pid)).read_bytes().split(b"\0")
                except OSError: args=[]
                if b"aether-default" in args and any(b"qemu-system-x86_64" in arg for arg in args):
                    state["proc_start_ticks"]=ticks
                    self._write(state)
                    try: os.kill(int(pid),0); state["status"]="paused" if state.get("paused") else "running"
                    except ProcessLookupError: state.update(status="stopped",pid=None,paused=False); self._write(state)
                else:
                    state.update(status="stopped",pid=None,paused=False)
                    self._write(state)
            else:
                try: os.kill(int(pid),0); state["status"]="paused" if state.get("paused") else "running"
                except ProcessLookupError: state.update(status="stopped",pid=None,paused=False); self._write(state)
                except PermissionError: state["status"]="unknown"
        return state

    def status(self): return self._read()

    def log_tail(self,max_bytes=8192):
        if type(max_bytes) is not int or not 1<=max_bytes<=65536:
            raise VMError("Log read size must be 1..65536 bytes")
        _,path=self._paths("default")
        if not path.exists(): return {"log":"","path":str(path)}
        with path.open("rb") as stream:
            stream.seek(max(0,path.stat().st_size-max_bytes))
            data=stream.read(max_bytes)
        return {"log":data.decode("utf-8",errors="replace"),"path":str(path)}

    def preflight(self):
        qemu,img=shutil.which("qemu-system-x86_64"),shutil.which("qemu-img")
        kvm=Path("/dev/kvm").exists() and os.access("/dev/kvm",os.R_OK|os.W_OK)
        kernel=Path(os.environ.get("AETHER_KERNEL",ROOT/"build/buildroot/output/images/bzImage"))
        rootfs=Path(os.environ.get("AETHER_ROOTFS",ROOT/"build/buildroot/output/images/rootfs.ext4"))
        return {"qemu":qemu,"qemu_img":img,"kvm_device":kvm,"disk_exists":self.disk.is_file(),
                "disk":str(self.disk),"tcg_available":bool(qemu),"kvm_available":bool(qemu and kvm),
                "ready_for_tcg":bool(qemu and self.disk.is_file()),
                "ready_for_kvm":bool(qemu and kvm and self.disk.is_file()),
                "aetheros_kernel":str(kernel),"aetheros_rootfs":str(rootfs),
                "aetheros_ready":bool(qemu and img and kernel.is_file() and rootfs.is_file())}

    def create_disk(self,size_gib=16):
        if type(size_gib) is not int or not 4<=size_gib<=512:
            raise VMError("Disk size must be an integer from 4 to 512 GiB")
        tool=shutil.which("qemu-img")
        if not tool: raise VMError("qemu-img is not installed")
        self.disk.parent.mkdir(parents=True,exist_ok=True)
        if self.disk.exists(): raise VMError("Refusing to overwrite an existing virtual disk")
        subprocess.run([tool,"create","-f","qcow2",str(self.disk),str(size_gib)+"G"],
                       check=True,capture_output=True,text=True,timeout=60)
        return {"disk":str(self.disk),"size_gib":size_gib,"created":True}

    def _validate_resources(self,memory_mib,cpus,accelerator):
        if type(memory_mib) is not int or not 512<=memory_mib<=65536:
            raise VMError("Memory must be 512–65536 MiB")
        if type(cpus) is not int or not 1<=cpus<=64: raise VMError("CPU count must be 1–64")
        if accelerator not in ("auto","kvm","tcg"): raise VMError("Accelerator must be auto, kvm or tcg")
        qemu=shutil.which("qemu-system-x86_64")
        if not qemu: raise VMError("qemu-system-x86_64 is not installed")
        kvm=Path("/dev/kvm").exists() and os.access("/dev/kvm",os.R_OK|os.W_OK)
        if accelerator=="kvm" and not kvm: raise VMError("KVM requested but /dev/kvm is unavailable")
        selected="kvm" if accelerator=="kvm" or (accelerator=="auto" and kvm) else "tcg"
        return qemu,selected

    def _launch(self,cmd,selected,memory_mib,cpus,disk,boot_mode,extra=None):
        state=self._read()
        if state.get("status")!="stopped":
            raise VMError("VM state is not safely stopped; inspect the recorded process first")
        _,log_path=self._paths("default")
        log=log_path.open("ab",buffering=0)
        try:
            proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                  start_new_session=True,close_fds=True)
        finally: log.close()
        time.sleep(.25)
        if proc.poll() is not None: raise VMError("QEMU exited during startup; inspect VM log")
        ticks,_=self._proc_info(proc.pid)
        if ticks is None:
            proc.terminate()
            raise VMError("Cannot verify QEMU process identity through procfs")
        record={"id":"default","status":"running","pid":proc.pid,"proc_start_ticks":ticks,
                "paused":False,"accelerator":selected,"memory_mib":memory_mib,"cpus":cpus,
                "disk":str(disk),"boot_mode":boot_mode,"started_at":time.time()}
        if extra: record.update(extra)
        self._write(record)
        return record

    def start(self,memory_mib=2048,cpus=2,accelerator="auto"):
        if not self.disk.is_file(): raise VMError("Virtual disk missing; create it first")
        qemu,selected=self._validate_resources(memory_mib,cpus,accelerator)
        cmd=[qemu,"-name","aether-default","-machine","q35","-accel",selected,
             "-m",str(memory_mib),"-smp",str(cpus),
             "-drive","file={0},if=virtio,format=qcow2".format(self.disk),
             "-nic","user,model=virtio-net-pci","-display","none",
             "-serial","stdio","-monitor","none","-no-reboot"]
        return self._launch(cmd,selected,memory_mib,cpus,self.disk,"disk")

    def start_aetheros(self,memory_mib=2048,cpus=2,accelerator="auto"):
        kernel=Path(os.environ.get("AETHER_KERNEL",ROOT/"build/buildroot/output/images/bzImage"))
        rootfs=Path(os.environ.get("AETHER_ROOTFS",ROOT/"build/buildroot/output/images/rootfs.ext4"))
        if not kernel.is_file() or not rootfs.is_file():
            raise VMError("AetherOS boot image missing; build it with make os or set AETHER_KERNEL and AETHER_ROOTFS")
        qemu,selected=self._validate_resources(memory_mib,cpus,accelerator)
        qemu_img=shutil.which("qemu-img")
        if not qemu_img: raise VMError("qemu-img is not installed")
        overlay=self.vm_dir/"aetheros-overlay.qcow2"
        if not overlay.exists():
            subprocess.run([qemu_img,"create","-f","qcow2","-F","raw","-b",str(rootfs),str(overlay)],
                           check=True,capture_output=True,text=True,timeout=60)
        cmd=[qemu,"-name","aether-default","-machine","q35","-accel",selected,
             "-m",str(memory_mib),"-smp",str(cpus),"-kernel",str(kernel),
             "-append","root=/dev/vda rootwait rw console=ttyS0",
             "-drive","file={0},if=virtio,format=qcow2".format(overlay),
             "-nic","user,model=virtio-net-pci","-display","none",
             "-serial","stdio","-monitor","none","-no-reboot"]
        return self._launch(cmd,selected,memory_mib,cpus,overlay,"aetheros-image",
                            {"kernel":str(kernel),"rootfs":str(rootfs)})

    def _signal(self,sig):
        state=self._read(); pid=state.get("pid")
        if not pid or state.get("status") not in ("running","paused"):
            raise VMError("VM is not running or process identity cannot be verified")
        try: os.kill(int(pid),sig)
        except ProcessLookupError: raise VMError("VM process has exited")
        state["paused"]=sig==signal.SIGSTOP
        state["status"]="paused" if state["paused"] else "running"
        self._write(state)
        return state

    def pause(self): return self._signal(signal.SIGSTOP)
    def resume(self): return self._signal(signal.SIGCONT)

    def stop(self):
        state=self._read(); pid=state.get("pid")
        if not pid or state.get("status")=="stopped":
            return {"id":"default","status":"stopped","pid":None}
        if state.get("status") not in ("running","paused"):
            raise VMError("Refusing to signal an unverified VM process")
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
        state.update(status="stopped",pid=None,paused=False,stopped_at=time.time())
        self._write(state)
        return state

    def snapshot(self,name):
        if not isinstance(name,str) or not name or len(name)>48 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in name):
            raise VMError("Snapshot name may contain only letters, numbers, _ and -")
        state=self._read()
        if state.get("status")!="stopped": raise VMError("Stop the VM before snapshotting")
        active_disk=Path(state.get("disk",self.disk))
        if not active_disk.is_file(): raise VMError("Virtual disk does not exist")
        disk_real=str(active_disk.resolve())
        for fd in Path("/proc").glob("[0-9]*/fd/*"):
            try:
                if os.path.realpath(str(fd))==disk_real:
                    raise VMError("Virtual disk is open by PID {0}; stop that process first".format(fd.parts[2]))
            except (FileNotFoundError,PermissionError,IndexError):
                continue
        tool=shutil.which("qemu-img")
        if not tool: raise VMError("qemu-img is not installed")
        dest=self.vm_dir/(name+".qcow2")
        sidecar=dest.with_suffix(dest.suffix+".sha256")
        tmp=self.vm_dir/("."+name+".tmp.qcow2")
        side_tmp=self.vm_dir/("."+name+".tmp.sha256")
        if dest.exists() or sidecar.exists() or tmp.exists() or side_tmp.exists():
            raise VMError("Snapshot name already exists or a prior snapshot operation needs inspection")
        try:
            subprocess.run([tool,"convert","-O","qcow2",str(active_disk),str(tmp)],
                           check=True,capture_output=True,text=True,timeout=300)
            subprocess.run([tool,"check",str(tmp)],check=True,capture_output=True,text=True,timeout=120)
            with tmp.open("rb") as stream: digest=hashlib.file_digest(stream,"sha256").hexdigest()
            os.replace(tmp,dest)
            side_tmp.write_text(digest+"  "+dest.name+"\n")
            os.replace(side_tmp,sidecar)
        except Exception:
            tmp.unlink(missing_ok=True); side_tmp.unlink(missing_ok=True)
            if dest.exists() and not sidecar.exists(): dest.unlink(missing_ok=True)
            raise
        return {"snapshot":name,"path":str(dest),"sha256":digest,"created":True}

