import os, platform, shutil
def snapshot():
    memory={}
    try:
        for line in open('/proc/meminfo',encoding='ascii'):
            k,v=line.split(':',1)
            if k in ('MemTotal','MemAvailable'): memory[k]=int(v.strip().split()[0])*1024
    except OSError: pass
    try: load=list(os.getloadavg())
    except (AttributeError,OSError): load=None
    return {'platform':platform.platform(),'machine':platform.machine(),'cpu_count':os.cpu_count(),'load_average':load,'memory_bytes':memory,'qemu':shutil.which('qemu-system-x86_64'),'qemu_img':shutil.which('qemu-img'),'kvm_device':os.path.exists('/dev/kvm')}
