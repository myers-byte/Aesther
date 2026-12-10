"""Verify local model artifacts against the repository's model manifest."""
import argparse, hashlib, json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; MANIFEST=ROOT/"ai/model-registry.json"
def verify(manifest=MANIFEST,root=ROOT):
 data=json.loads(Path(manifest).read_text())
 if data.get("schema_version")!=1: raise ValueError("unsupported registry schema")
 policy=data.get("policy",{})
 if policy.get("allow_remote_downloads") is not False: raise ValueError("remote downloads must be disabled")
 model_root=(Path(root)/policy.get("root","ai/models")).resolve(); seen=set(); results=[]
 for item in data.get("models",[]):
  name,rel,digest=item.get("name"),item.get("path"),item.get("sha256","")
  if not name or not rel or name in seen: raise ValueError("unique model name and relative path required")
  seen.add(name); path=(model_root/rel).resolve()
  if model_root not in path.parents or path.suffix.lstrip(".") not in policy.get("allowed_formats",[]): raise ValueError(f"model path/format rejected: {rel}")
  if len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest.lower()): raise ValueError(f"SHA-256 required for {name}")
  if not path.is_file(): results.append({"name":name,"status":"missing"}); continue
  actual=hashlib.sha256(path.read_bytes()).hexdigest()
  results.append({"name":name,"status":"verified" if actual==digest.lower() else "digest_mismatch","sha256":actual})
 return results
def main():
 p=argparse.ArgumentParser(); p.add_argument("--manifest",default=str(MANIFEST)); a=p.parse_args()
 try: result=verify(a.manifest)
 except (OSError,ValueError,json.JSONDecodeError) as e: p.error(str(e))
 print(json.dumps({"models":result,"all_verified":all(x["status"]=="verified" for x in result)},indent=2))
 return 0 if all(x["status"]=="verified" for x in result) else 1
if __name__=="__main__": raise SystemExit(main())
