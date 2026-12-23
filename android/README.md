# AETHER Device OS — Android companion runtime

Target: ARM64 Android devices, initially the Snapdragon 4 Gen 1 / Redmi Note 12 5G. It also runs on x86_64 Android.

## Architecture
- Android remains the host kernel and owns drivers, memory protection, scheduling, power and thermal policy.
- The app is a dedicated AETHER shell with an in-process JNI ARM64 runtime probe. It requires no root and changes no host settings.
- WebView loads packaged local assets through WebViewAssetLoader; external navigation, file access, content access and mixed content are disabled.
- WebGL 2 is exercised in a real canvas. The UI reports the renderer string and context version instead of assuming a GPU path is active.
- Native code reports runtime CPU features (NEON, FP16, DotProd) and runs bounded foreground work. It does not pin cores or change CPU governors.
- AETHER Adaptive Realm Fabric negotiates KVM/TCG/OCI/WASM only when each runtime and its required artifacts are actually present; otherwise it uses an explicitly labelled in-process native capsule. Thermal and available-memory evidence bounds worker admission.
- Adaptive worker ceilings are advisory and based on available memory and Android thermal status. Android's scheduler retains authority.

## Run a Linux guest on this device

The app does not contain a virtual machine. The Control Center does, and it runs beside the app in Termux. Follow [the Android steps](../README.md#android-and-other-arm64-devices), then press **Open Control Center** in the app. The app itself stays offline: it only asks the browser to open `http://127.0.0.1:8787`.

Android asks you to allow installs from your browser or file manager. If the release was not signed with the owner's key, a later version may need the old one uninstalled first. See [signed releases](../docs/SECURITY-REVIEW.md#signed-releases).

## Test the hardware

**Test this phone** checks the real processor, memory, GPU, sensors, battery and security chip, and saves a report signed by the phone. [Test your phone](../docs/PHONE-TEST.md) explains each check. The app has no internet permission; you choose where the report goes.

## Build
Requires JDK 17, Android SDK platform 35, NDK 27.0.12077973 and CMake 3.22.1.

    cd android
    gradle assembleRelease

APK: android/app/build/outputs/apk/release/app-release.apk

## Device install and checks
    adb install -r android/app/build/outputs/apk/release/app-release.apk
    adb shell am start -n com.aether.device/com.aether.device.MainActivity

Open the Device OS dashboard, verify WebGL 2 reports an active context and renderer, refresh telemetry, then run the native CPU self-test. Record the Android build, WebView provider/version, GPU renderer and test result for each target device.

## Scope boundary
This app is not a replacement Android kernel, not a bootable AetherOS image, and not itself a KVM hypervisor. Its current native capsule is cooperative in-process execution, not a kernel-isolated container or VM. Running a separate Linux guest requires a device-supported virtualization path and a packaged guest runtime; those are separate release gates. A bootable dedicated OS on this handset requires device-specific boot-chain, kernel, vendor and recovery work. No bootloader, partition, root, or firmware changes are attempted by this app.
