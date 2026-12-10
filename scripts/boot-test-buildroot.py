#!/usr/bin/env python3
"""Boot Buildroot kernel/rootfs under QEMU TCG and verify the AETHER service starts."""
import argparse,shutil,subprocess,tempfile,time
from pathlib import Path
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("kernel",nargs="?",default="build/buildroot/output/images/bzImage")
    parser.add_argument("rootfs",nargs="?",default="build/buildroot/output/images/rootfs.ext4")
    parser.add_argument("--timeout",type=int,default=180)
    args=parser.parse_args()
    kernel,rootfs=Path(args.kernel),Path(args.rootfs)
    if not kernel.is_file() or not rootfs.is_file(): parser.error("kernel and rootfs.ext4 must both exist")
    qemu=shutil.which("qemu-system-x86_64")
    if not qemu: parser.error("qemu-system-x86_64 is required for the TCG boot test")
    with tempfile.TemporaryDirectory(prefix="aether-boot-") as temp:
        log=Path(temp)/"serial.log"
        cmd=[qemu,"-name","aether-buildroot-boot-test","-machine","q35","-accel","tcg",
             "-m","1024","-smp","2","-kernel",str(kernel.resolve()),
             "-append","root=/dev/vda rootwait rw console=ttyS0 loglevel=4",
             "-drive","file={0},if=virtio,format=raw".format(rootfs.resolve()),
             "-nic","none","-display","none","-serial","file:{0}".format(log),
             "-monitor","none","-no-reboot"]
        process=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                 stderr=subprocess.STDOUT,start_new_session=True)
        deadline=time.monotonic()+max(30,min(args.timeout,600))
        success=False
        try:
            while time.monotonic()<deadline:
                if log.exists() and "AETHER control plane at http://127.0.0.1:8787" in log.read_text(errors="replace"):
                    success=True; break
                if process.poll() is not None: break
                time.sleep(.5)
            if not success:
                tail=log.read_text(errors="replace")[-12000:] if log.exists() else "(no serial output)"
                raise SystemExit("AetherOS TCG boot/service acceptance failed. Serial log tail:\n"+tail)
            print("PASS: Buildroot kernel booted and AETHER control service announced its loopback API.")
        finally:
            if process.poll() is None:
                process.terminate()
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=5)
    return 0
if __name__=="__main__": raise SystemExit(main())
