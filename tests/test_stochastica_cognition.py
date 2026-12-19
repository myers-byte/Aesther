import json, math
from aether.stochastica_cognition import StochasticaCognition

def samples(start=1,n=80):
 return [{"sample_id":start+i,"reservoir_state":[math.tanh(math.sin((start+i)*(j+1)*0.013)) for j in range(32)],"temporal_target":0.08+0.015*math.sin((start+i)*0.1)} for i in range(n)]

def test_train_persist_reload_and_incremental_weights(tmp_path):
 p=tmp_path/"cognition.json";m=StochasticaCognition(p);r=m.train(samples())
 assert r["training_samples"]==79 and r["rmse"] is not None
 assert len(r["weights"])==33 and len(r["weights_sha256"])==64
 assert p.exists() and p.stat().st_mode & 0o077 == 0
 assert json.loads(p.read_text())["schema"]=="stochastica.cognition.weights.v1"
 m2=StochasticaCognition(p);assert m2.status()["weights"]==r["weights"]
 try:m2.train(samples())
 except ValueError as e:assert "no new measured" in str(e)
 else:raise AssertionError("duplicate samples trained twice")
 updated=m2.train(samples(1,85));assert updated["training_samples"]==84

def test_reject_short_and_malformed_samples():
 m=StochasticaCognition()
 try:m.train(samples(1,5))
 except ValueError as e:assert "10 valid" in str(e)
 else:raise AssertionError("short training set accepted")
 bad=samples(1,12)
 for i in range(3):bad[i]["reservoir_state"]=[float("nan")]*32
 try:m.train(bad)
 except ValueError as e:assert "10 valid" in str(e)
 else:raise AssertionError("malformed state accepted")

def test_prediction_bounds_and_zero_sensor_entropy_credit():
 m=StochasticaCognition();m.train(samples())
 v=m.predict_interval_ms(samples()[0]["reservoir_state"])
 assert v is not None and 0<=v<=1000
 assert m.status()["sensor_entropy_credit_bits"]==0
 assert m.status()["qualification_state"]=="WARMING"

def test_api_exposes_local_only_cognition_routes_and_cpu_controls():
 from pathlib import Path
 api=Path(__file__).resolve().parents[1]/"src/aether/api.py";source=api.read_text(encoding="utf-8")
 assert "/stochastica/cognition/status" in source and "/stochastica/cognition/train" in source and "/stochastica/cognition/chat" in source
 assert "_stochastica_local_only" in source and "num_thread" in source and "num_ctx" in source


def test_meta_cognitive_chat_is_bounded_and_explicit():
 from pathlib import Path
 api=Path(__file__).resolve().parents[1]/"src/aether/api.py"
 source=api.read_text(encoding="utf-8")
 assert "reflect=data.get" in source
 assert "reflection_passes=2" in source
 assert "bounded evidence-first meta-cognitive cycle" in source
