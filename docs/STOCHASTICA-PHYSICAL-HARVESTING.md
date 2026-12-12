# STOCHASTICA physical-signal and energy-harvesting boundary

## What runs in software

The STOCHASTICA browser Harvester captures user-authorized signals (microphone, motion, camera luminance, magnetometer where supported), browser timing, pointer/touch events, and Linux host telemetry exposed by the AETHER runtime. It quantizes those measurements into bounded feature values, routes them through diagnostic SHA-256 hash lanes, and publishes the feature events over the same-origin `BroadcastChannel` to the Temporal Observatory. The Temporal page updates a per-source recursive-least-squares predictor from those events.

The AETHER supervisor independently samples Linux sysfs at 10 Hz by default, updates a 32-state deterministic nonlinear reservoir, and maintains a recursive-least-squares model of monotonic scheduler intervals. This is actual computation over measured host inputs. It is not evidence that the sensor or noise source supplies the CPU's energy.

All browser/host sensor features receive **zero cryptographic entropy credit**. WebCrypto's OS-backed CSPRNG remains authoritative. The diagnostic hash lanes are not Fortuna pools or a DRBG. No NIST SP 800-90B validation or certification is claimed.

## Runtime endpoints

- `GET /stochastica/runtime-status` returns supervisor liveness, monotonic interval model, reservoir state, actual Linux sysfs readings, browser-feature counts and external-harvester ledger state.
- `POST /stochastica/features` accepts same-origin, bounded browser sensor-feature batches. The Harvester sends measured feature bytes to the 32-state server reservoir as computational inputs; this route never assigns entropy credit.
- `POST /stochastica/energy-sample` accepts a signed measurement frame from an external physical harvesting circuit. It is disabled until `AETHER_HARVESTER_HMAC_KEY` is configured with at least 32 random bytes. A valid HMAC authenticates the report; it does not validate the instrument or its calibration.
- The endpoint is authenticated separately from operator actions with HMAC-SHA256. The signature header is `X-Harvester-Signature: sha256=<hex>`.

The signed body is canonical UTF-8 JSON: sort object keys, use compact separators (comma and colon), preserve the exact numeric values, and encode without ASCII escaping. The signature is HMAC-SHA256 over those canonical bytes. Each source must send a monotonically increasing integer `sequence` and a fresh `observed_at_epoch_s` timestamp (within five minutes of server time); stale and replayed frames are rejected.

## Required hardware measurement frame

```json
{
  "source_id": "thermoelectric-channel-0",
  "sequence": 1,
  "observed_at_epoch_s": 1797012345.25,
  "source_voltage_v": 0.82,
  "source_current_a": 0.0031,
  "load_voltage_v": 0.76,
  "load_current_a": 0.0024,
  "sample_period_s": 1.0,
  "stored_energy_delta_j": 0.0004,
  "cpu_rail_power_w": 0.0018,
  "measurement_point": "calibrated source shunt, load shunt and capacitor monitor",
  "calibration_id": "CAL-2026-001"
}
```

Required measurements are source-side voltage/current, load-side voltage/current, sampling interval, source identifier, sequence and timestamp. `stored_energy_delta_j` must be measured independently by the storage monitor; it is not inferred from the source voltage. `cpu_rail_power_w` is optional and must be measured at the actual CPU rail if supplied. Replace the example timestamp with the current Unix epoch time in seconds before signing. The example values are illustrative only and are not a claim of measured performance.

For each frame the ledger computes:

- source input power = source voltage × source current;
- source input energy = source input power × sample interval;
- load output power = load voltage × load current;
- load output energy = load output power × sample interval;
- conversion residual = input energy − load output energy − measured storage-energy change (only when storage delta is supplied);
- optional CPU-rail energy = measured CPU-rail power × sample interval.

A fresh signed report is labelled `AUTHENTICATED_UNVERIFIED` by default. Configure `AETHER_HARVESTER_CALIBRATION_IDS` as a comma-separated operator-managed allowlist to label a matching report `CALIBRATION_ID_ALLOWLISTED`. This is only an allowlist match, not independent certificate validation or proof of instrument accuracy. A positive residual is a loss only if the measurement boundaries account for all energy paths. A negative residual is a measurement-boundary/calibration inconsistency, not a gain. The service deliberately does not claim net-energy-positive computation: that requires calibrated, synchronized measurement of every input, storage change, conversion path, and compute rail over the same interval, plus uncertainty analysis.

## Physical equipment still required

Software cannot create a thermionic, piezoelectric, photovoltaic, RF, or PMIC noise harvester. A real experiment needs a physical transducer/source, a characterized power-management/conversion stage, calibrated voltage and current sensing on both sides, a storage element with measured energy delta, and (for a computation-energy claim) a calibrated CPU-rail power measurement. Record instrument model, calibration date, bandwidth, sample rate, shunt resistance, ADC reference, uncertainty, wiring losses and grounding/isolation.

The web browser's microphone/camera/motion APIs measure signals; they are not energy-harvesting circuits. Microphone permission and a visible signal do not establish acoustic energy capture or a net power contribution. Near-ultrasonic operation additionally requires a transducer, microphone and analog path with measured frequency response at the actual carrier.

## Deployment

1. Configure `AETHER_HARVESTER_HMAC_KEY` with a randomly generated secret of at least 32 bytes; never commit it.
2. Keep the API loopback-bound unless a remote hardware gateway is required. For remote hardware, configure TLS, an explicit `AETHER_ALLOWED_HOSTS` allowlist and network firewall rules. Remote runtime telemetry is denied by default; set `AETHER_STOCHASTICA_STATUS_PUBLIC=1` only behind a private TLS/firewall boundary. Do not expose it to the public internet.
3. Serve the browser UI from the AETHER same-origin `/stochastica/` route or another secure context. Microphone/camera and sensor APIs require HTTPS or localhost and explicit browser permission.
4. Connect the external circuit and begin sending signed frames. Fresh signed frames without an allowlisted calibration ID are `AUTHENTICATED_UNVERIFIED`; matching IDs are `CALIBRATION_ID_ALLOWLISTED`; no frames are `NOT_CONNECTED`; reports older than five seconds are `STALE`. The allowlist is an operator assertion, not independent calibration verification.
5. Export the ledger and independently compare the energy balance against instrument logs before making any energy-harvesting or computation-energy claim.

## Qualification status

The runtime module has unit tests for sysfs unit conversion, supervisor liveness, RLS/reservoir updates, HMAC validation, replay rejection, timestamp freshness and energy-balance arithmetic. These software tests do not validate a physical transducer, ADC calibration, battery/CPU rail energy, browser sensor permission on a target phone, or SP 800-90B entropy. Those remain separate hardware and independent-assessment gates.
