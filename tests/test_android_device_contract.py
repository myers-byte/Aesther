from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android"


def test_android_app_is_arm64_native_and_uses_local_only_webview():
    gradle = (ANDROID / "app/build.gradle.kts").read_text()
    manifest = (ANDROID / "app/src/main/AndroidManifest.xml").read_text()
    activity = (ANDROID / "app/src/main/java/com/aether/device/MainActivity.kt").read_text()
    assert '"arm64-v8a"' in gradle
    assert 'android:hardwareAccelerated="true"' in manifest
    assert 'android:usesCleartextTraffic="false"' in manifest
    assert "settings.blockNetworkLoads = true" in activity
    assert "settings.allowFileAccess = false" in activity
    assert "settings.allowContentAccess = false" in activity
    proguard = (ANDROID / "app/proguard-rules.pro").read_text()
    assert "com.aether.device.NativeDevice" in proguard


def test_device_dashboard_checks_webgl2_and_reports_real_renderer():
    html = (ANDROID / "app/src/main/assets/index.html").read_text()
    assert "getContext('webgl2'" in html
    assert "WEBGL_debug_renderer_info" in html
    assert "getParameter(gl.RENDERER)" in html
    assert "kvmDeviceAccessible" in html
    assert "cpuTopology" in (ANDROID / "app/src/main/cpp/device_runtime.cpp").read_text()
    assert "runDeviceCapsule" in html
    assert "connect-src 'none'" in html


def test_native_runtime_does_not_claim_sve2_or_change_host_cpu_policy():
    cpp = (ANDROID / "app/src/main/cpp/device_runtime.cpp").read_text()
    policy = (ANDROID / "app/src/main/java/com/aether/device/WorkerPolicy.kt").read_text()
    assert "kHwcap2Sve2" in cpp and "AT_HWCAP2" in cpp
    assert "no-cpuset-no-root" in (ANDROID / "app/src/main/java/com/aether/device/DeviceBridge.kt").read_text()
    assert "thermal >= 4" in policy
    assert "setCpu" not in cpp


def test_adaptive_realm_fabric_is_capability_gated_and_visible():
    fabric = (ANDROID / "app/src/main/java/com/aether/device/RealmFabric.kt").read_text()
    bridge = (ANDROID / "app/src/main/java/com/aether/device/DeviceBridge.kt").read_text()
    html = (ANDROID / "app/src/main/assets/index.html").read_text()
    assert (
        "evidence.kvmAccessible && evidence.qemuPackaged && evidence.qemuKvmEnabled && evidence.guestImageReady"
        in fabric
    )
    assert "in_process_cooperative" in fabric
    assert "admission_ceiling_not_reserved" in fabric
    assert "webgl2_visualisation_only" in fabric
    assert "fun planAdaptiveRealm()" in bridge
    assert "fun runAdaptiveRealm()" in bridge
    assert "qemuPackaged = false" in bridge
    assert "ociRuntimeAvailable = false" in bridge
    assert "wasmRuntimeAvailable = false" in bridge
    assert "planRealm()" in html and "runRealm()" in html


def test_webgl_renderer_uses_live_device_resource_policy():
    html = (ANDROID / "app/src/main/assets/index.html").read_text()
    assert "uniform float pressure" in html
    assert "uniform float thermal" in html
    assert "uniform float workers" in html
    assert "devicePressure=1-" in html
    assert "deviceThermal=" in html
    assert "pressureLoc=gl.getUniformLocation(program,'pressure')" in html
    assert "gl.uniform1f(pressureLoc,devicePressure)" in html


def test_android_realm_lifecycle_is_hash_journaled():
    journal = (ANDROID / "app/src/main/java/com/aether/device/RealmJournal.kt").read_text()
    bridge = (ANDROID / "app/src/main/java/com/aether/device/DeviceBridge.kt").read_text()
    html = (ANDROID / "app/src/main/assets/index.html").read_text()
    assert "bounded_in_memory_hash_chain" in journal
    assert "fun verify(): Boolean" in journal
    assert "while (entries.size > capacity)" in journal
    assert 'realmJournal.record("realm.start"' in bridge
    assert 'if (ok) "realm.completed" else "realm.failed"' in bridge
    assert "realmJournal.summary()" in bridge
    assert "realm.journal.head.slice(0,12)" in html


def test_adaptive_realm_webview_script_has_valid_line_boundaries():
    html = (ANDROID / "app/src/main/assets/index.html").read_text()
    assert "deviceWorkers=r.workerCeiling/Math.max(1,p.logicalCores);\\n  const realm=" not in html
    assert "deviceWorkers=r.workerCeiling/Math.max(1,p.logicalCores);\n  const realm=" in html
    assert "function planRealm()" in html
    assert "function runRealm()" in html
