"""Known vulnerabilities in a guest's installed packages, from the public OSV database (osv.dev)."""

import json
import re
from urllib.request import Request, urlopen

URL = "https://api.osv.dev/v1/querybatch"
LIST = r"""cat /etc/os-release; echo ====
if command -v dpkg-query >/dev/null; then dpkg-query -W -f '${db:Status-Status} ${source:Package} ${source:Version}\n' | sed -n 's/^installed //p'
elif [ -f /lib/apk/db/installed ]; then awk -F: '/^V:/{v=$2} /^o:/{print $2, v}' /lib/apk/db/installed
elif [ -f /usr/lib/apk/db/installed ]; then awk -F: '/^V:/{v=$2} /^o:/{print $2, v}' /usr/lib/apk/db/installed
elif command -v rpm >/dev/null; then rpm -qa --qf '%{NAME} %{EPOCHNUM}:%{VERSION}-%{RELEASE}\n'
fi | sort -u"""
UPGRADE = r"""if command -v apt-get >/dev/null; then export DEBIAN_FRONTEND=noninteractive; apt-get update -q && apt-get -qy upgrade
elif command -v apk >/dev/null; then apk upgrade -U
elif command -v dnf >/dev/null; then dnf -qy upgrade
elif command -v zypper >/dev/null; then zypper -nq patch || [ $? -eq 102 ] || [ $? -eq 103 ]
else echo "no known package manager" >&2; exit 1; fi"""


class ScanError(ValueError):
    pass


def ecosystem(release):
    """How OSV names a system, from its os-release file."""
    fields = {}
    for line in release.splitlines():
        name, _, value = line.partition("=")
        fields[name] = value.strip().strip("\"'")
    name, version = fields.get("ID", ""), fields.get("VERSION_ID", "")
    major = version.split(".")[0]
    if name == "debian" and version:
        return f"Debian:{major}"
    if name == "ubuntu":
        return f"Ubuntu:{version}" + (":LTS" if re.fullmatch(r"\d[02468]\.04", version) else "")
    if name == "alpine":
        return "Alpine:v" + ".".join(version.split(".")[:2])
    if name in ("rocky", "almalinux"):
        return f"{'Rocky Linux' if name == 'rocky' else 'AlmaLinux'}:{major}"
    raise ScanError(f"the OSV database does not cover {fields.get('PRETTY_NAME') or name or 'this system'}")


def parse(output):
    release, _, listed = output.partition("====\n")
    packages = [tuple(line.split(" ", 1)) for line in listed.splitlines() if " " in line.strip()]
    if not packages:
        raise ScanError("the guest did not list any packages")
    return ecosystem(release), sorted(set(packages))


def _ask(queries):
    request = Request(URL, json.dumps({"queries": queries}).encode(), {"Content-Type": "application/json"})
    with urlopen(request, timeout=60) as answer:
        return json.loads(answer.read(64 << 20))["results"]


def look_up(system, packages, ask=_ask):
    found = []
    for start in range(0, len(packages), 1000):
        part = packages[start : start + 1000]
        waiting = [{"package": {"name": name, "ecosystem": system}, "version": version} for name, version in part]
        names = list(part)
        while waiting:
            again, again_names = [], []
            for (name, version), query, result in zip(names, waiting, ask(waiting), strict=True):
                ids = [item["id"] for item in result.get("vulns", [])]
                if ids:
                    found.append({"package": name, "version": version, "known": ids})
                if result.get("next_page_token"):
                    again.append({**query, "page_token": result["next_page_token"]})
                    again_names.append((name, version))
            waiting, names = again, again_names
    merged = {}
    for item in found:
        merged.setdefault((item["package"], item["version"]), set()).update(item["known"])
    listed = [{"package": n, "version": v, "known": sorted(ids)} for (n, v), ids in merged.items()]
    return sorted(listed, key=lambda item: (-len(item["known"]), item["package"]))


def scan(run, ask=_ask):
    """``run`` executes a command in the guest and returns its result."""
    said = run(["/bin/sh", "-c", LIST])
    if said["exit_code"] != 0:
        raise ScanError("the guest could not list its packages: " + said["output"][-300:])
    system, packages = parse(said["output"])
    found = look_up(system, packages, ask)
    total = len({one for item in found for one in item["known"]})
    return {"system": system, "packages": len(packages), "vulnerabilities": total, "affected": found}
