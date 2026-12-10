#!/usr/bin/env python3
"""Minimal QMP client for local AETHER VM lifecycle controls."""
import json, os, socket, sys
sock_path = os.environ.get("AETHER_QMP_SOCKET", "build/aether-qmp.sock")
def qmp(command):
    if not os.path.exists(sock_path):
        raise SystemExit(f"QMP socket not found: {sock_path}; is the VM running?")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(5); s.connect(sock_path); f=s.makefile("rwb", buffering=0)
        greeting=json.loads(f.readline())
        if "QMP" not in greeting: raise RuntimeError("invalid QMP greeting")
        def send(obj):
            f.write((json.dumps(obj)+"\r\n").encode())
            while True:
                line=f.readline()
                if not line: raise RuntimeError("QMP connection closed")
                data=json.loads(line)
                if "return" in data: return data["return"]
                if "error" in data: raise RuntimeError(data["error"])
        send({"execute":"qmp_capabilities"})
        return send({"execute":command[0],"arguments":command[1] if len(command)>1 else {}})
def main():
    if len(sys.argv)<2: raise SystemExit("usage: vm-control.py status|pause|resume|shutdown|quit|snapshot-create NAME|snapshot-restore NAME|snapshot-list")
    op=sys.argv[1]
    if op=="status": result=qmp(("query-status",))
    elif op=="pause": result=qmp(("stop",))
    elif op=="resume": result=qmp(("cont",))
    elif op=="shutdown": result=qmp(("system_powerdown",))
    elif op=="quit": result=qmp(("quit",))
    elif op in ("snapshot-create","snapshot-restore"):
        if len(sys.argv)!=3: raise SystemExit(f"{op} requires a snapshot name")
        name=sys.argv[2]
        if not name.replace("_","").replace("-","").isalnum(): raise SystemExit("snapshot name must be alphanumeric, dash or underscore")
        verb="savevm" if op=="snapshot-create" else "loadvm"
        result=qmp(("human-monitor-command",{"command-line":f"{verb} {name}"}))
    elif op=="snapshot-list": result=qmp(("human-monitor-command",{"command-line":"info snapshots"}))
    else: raise SystemExit(f"unknown operation: {op}")
    print(json.dumps(result,indent=2) if isinstance(result,(dict,list)) else result)
if __name__=="__main__": main()
