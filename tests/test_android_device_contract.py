import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android"


def test_the_app_reaches_only_its_own_system_and_the_device_page_reaches_nothing():
    gradle = (ANDROID / "app/build.gradle.kts").read_text()
    network = (ANDROID / "app/src/main/res/xml/network.xml").read_text()
    activity = (ANDROID / "app/src/main/java/com/aether/device/MainActivity.kt").read_text()
    assert '"arm64-v8a"' in gradle and "useLegacyPackaging = true" in gradle
    assert '<base-config cleartextTrafficPermitted="false" />' in network
    assert re.findall(r"<domain [^>]*>([^<]+)<", network) == ["127.0.0.1"]
    assert "settings.blockNetworkLoads = true" in activity  # the page that tests the phone
    assert "settings.allowFileAccess = false" in activity
    assert "settings.allowContentAccess = false" in activity
    # The bridge to the hardware is given to the packaged page only, never to the console.
    assert activity.count('"AetherDevice")') == 2 and 'console.addJavascriptInterface(App(), "AetherApp")' in activity


def test_the_app_starts_the_system_with_paths_the_system_knows():
    system = (ANDROID / "app/src/main/java/com/aether/device/AetherSystem.kt").read_text()
    source = "".join(path.read_text() for path in (ROOT / "src/aether").glob("*.py"))
    for name in set(re.findall(r'"(AETHER_[A-Z_]+)" to', system)):
        assert f'"{name}"' in source, name
    packer = (ANDROID / "runtime/build.py").read_text()
    assert "/data/data/com.aether.device/files/resolv.conf" in packer and '"resolv.conf"' in system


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
    assert "qemuPackaged = true" in bridge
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
