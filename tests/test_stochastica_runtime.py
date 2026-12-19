import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aether.stochastica_runtime import StochasticaRuntime, read_host_sensors, verify_harvester_signature


def put(root, relative, value):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(value), encoding="ascii")


def test_sysfs_measurements_are_read_without_synthesizing_missing_sources(tmp_path):
    put(tmp_path, "class/thermal/thermal_zone0/temp", "42500")
    put(tmp_path, "devices/system/cpu/cpu0/cpufreq/scaling_cur_freq", "1800000")
    put(tmp_path, "class/power_supply/BAT0/type", "Battery")
    put(tmp_path, "class/power_supply/BAT0/voltage_now", "3900000")
    put(tmp_path, "class/power_supply/BAT0/current_now", "-250000")
    put(tmp_path, "class/power_supply/BAT0/power_now", "975000")
    put(tmp_path, "class/power_supply/BAT0/capacity", "77")
    put(tmp_path, "class/power_supply/BAT0/energy_now", "12000000")
    data = read_host_sensors(tmp_path)
    assert data["thermal_c"] == [42.5]
    assert data["cpu_frequency_mhz"] == [1800.0]
    assert data["battery_voltage_v"] == 3.9
    assert data["battery_current_a"] == -0.25
    assert data["battery_power_w"] == 0.975
    assert data["battery_capacity_pct"] == 77
    assert data["battery_energy_wh_signed"] is None
    assert data["battery_energy_remaining_wh"] == 12.0
    assert "not harvested-energy input" in data["battery_energy_semantics"]


def test_supervisor_runs_10hz_metrology_and_32_state_reservoir(tmp_path):
    runtime = StochasticaRuntime(sys_root=tmp_path, period_s=0.02)
    runtime.start()
    try:
        time.sleep(0.14)
        status = runtime.status()
        assert status["state"] == "LIVE"
        assert status["ticks"] >= 3
        assert status["reservoir"]["steps"] >= 3
        assert len(status["reservoir"]["state"]) == 32
        assert status["reservoir"]["entropy_credit_bits"] == 0
        assert status["temporal_model"]["method"].startswith("recursive least squares")
        assert status["energy_harvester"]["status"] == "NOT_CONNECTED"
    finally:
        runtime.stop()
    assert runtime.status()["state"] == "STOPPED"


def test_external_energy_ledger_requires_hmac_and_records_conservation_terms():
    secret = "test-hardware-key-32-bytes-minimum"
    payload = {
        "source_id": "thermoelectric-test",
        "sequence": 1,
        "observed_at_epoch_s": time.time(),
        "source_voltage_v": 1.2,
        "source_current_a": 0.01,
        "load_voltage_v": 1.0,
        "load_current_a": 0.008,
        "sample_period_s": 2.0,
        "stored_energy_delta_j": 0.001,
        "cpu_rail_power_w": 0.004,
        "measurement_point": "calibrated shunt + ADC",
        "calibration_id": "CAL-001",
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    signature = "sha256=" + hmac.new(secret.encode(), canonical, hashlib.sha256).hexdigest()
    assert verify_harvester_signature(payload, signature, secret)
    assert not verify_harvester_signature(payload, signature, "wrong")
    runtime = StochasticaRuntime()
    result = runtime.ingest_energy_sample(payload)
    assert result["source_input_power_w"] == 0.012
    assert result["source_input_energy_j"] == 0.024
    assert result["load_output_energy_j"] == 0.016
    assert abs(result["conversion_residual_j"] - 0.007) < 1e-12
    status = runtime.status()["energy_harvester"]
    assert status["status"] == "AUTHENTICATED_UNVERIFIED"
    assert status["latest"]["calibration_id_allowlisted"] is False
    assert "does not independently validate" in status["calibration_policy"]
    assert status["totals"]["input_j"] == 0.024
    assert status["net_energy_positive_computation_claim"] is False
    try:
        runtime.ingest_energy_sample(payload)
    except ValueError as error:
        assert "replayed" in str(error)
    else:
        raise AssertionError("replayed hardware measurement was accepted")


def test_energy_ledger_requires_operator_allowlist_before_calibration_state():
    payload = {
        "source_id": "calibrated-source", "sequence": 1, "observed_at_epoch_s": time.time(),
        "source_voltage_v": 1.0, "source_current_a": 0.01,
        "load_voltage_v": 0.9, "load_current_a": 0.008, "sample_period_s": 1.0,
        "calibration_id": "CAL-ALLOW-001",
    }
    runtime = StochasticaRuntime(calibration_ids={"CAL-ALLOW-001"})
    runtime.ingest_energy_sample(payload)
    status = runtime.status()["energy_harvester"]
    assert status["status"] == "CALIBRATION_ID_ALLOWLISTED"
    assert status["latest"]["calibration_id_allowlisted"] is True
    assert "does not independently validate" in status["calibration_policy"]


def test_energy_ledger_rejects_missing_invalid_and_stale_measurements():
    runtime = StochasticaRuntime()
    invalid = [
        {},
        {
            "source_id": "x", "sequence": 1, "observed_at_epoch_s": time.time(),
            "source_voltage_v": -1, "source_current_a": 1,
            "load_voltage_v": 1, "load_current_a": 1, "sample_period_s": 1,
        },
        {
            "source_id": "x", "sequence": 1, "observed_at_epoch_s": time.time() - 600,
            "source_voltage_v": 1, "source_current_a": 1,
            "load_voltage_v": 1, "load_current_a": 1, "sample_period_s": 1,
        },
    ]
    for payload in invalid:
        try:
            runtime.ingest_energy_sample(payload)
        except ValueError:
            continue
        raise AssertionError("invalid measurement was accepted")


def test_api_exposes_runtime_status_and_separate_hardware_hmac_gate():
    api = (ROOT / "src/aether/api.py").read_text(encoding="utf-8")
    assert 'path=="/stochastica/runtime-status"' in api
    assert 'path=="/stochastica/energy-sample"' in api
    assert "AETHER_HARVESTER_HMAC_KEY" in api
    assert "verify_harvester_signature" in api
    assert "Handler.runtime.start()" in api
    assert "Handler.runtime.stop()" in api
    assert "AETHER_STOCHASTICA_STATUS_PUBLIC" in api
    assert "remote runtime telemetry is disabled" in api
    assert 'path!="/stochastica/energy-sample" and not self._same_origin()' in api

def test_browser_noise_features_drive_reservoir_with_zero_entropy_credit():
    runtime = StochasticaRuntime()
    payload = {
        "schema": "stochastica.harvest.feature.batch.v1",
        "session_id": "browser-session-0001",
        "events": [
            {"schema": "stochastica.harvest.feature.v1", "source": "microphone", "sequence": 1, "wall_at": time.time() * 1000, "value": 37, "entropy_credit_bits": 0},
            {"schema": "stochastica.harvest.feature.v1", "source": "motion", "sequence": 2, "wall_at": time.time() * 1000, "value": 201, "entropy_credit_bits": 0},
        ],
    }
    result = runtime.ingest_features(payload)
    assert result["accepted"] is True
    assert result["events"] == 2
    assert result["entropy_credit_bits"] == 0
    status = runtime.status()
    assert status["reservoir"]["browser_feature_events"] == 2
    assert status["reservoir"]["browser_feature_counts"] == {"microphone": 1, "motion": 1}
    assert status["reservoir"]["steps"] == 2
    try:
        runtime.ingest_features(payload)
    except ValueError as error:
        assert "replayed" in str(error)
    else:
        raise AssertionError("replayed browser features were accepted")
