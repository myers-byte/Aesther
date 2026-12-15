#include <jni.h>
#include <sys/auxv.h>
#include <unistd.h>
#include <chrono>
#include <cstdint>
#include <sstream>
#if defined(__aarch64__)
static constexpr unsigned long kHwcapAsimd = 1UL << 1;
static constexpr unsigned long kHwcapFp16 = 1UL << 10;
static constexpr unsigned long kHwcapDotprod = 1UL << 20;
#endif

static bool has_hwcap(unsigned long bit) {
#if defined(__aarch64__)
    return (getauxval(AT_HWCAP) & bit) != 0;
#else
    (void)bit;
    return false;
#endif
}

extern "C" JNIEXPORT jstring JNICALL
Java_com_aether_device_NativeDevice_profile(JNIEnv* env, jobject) {
    const long page_size = sysconf(_SC_PAGESIZE);
    const long online_cpus = sysconf(_SC_NPROCESSORS_ONLN);
    std::ostringstream out;
    out << "{\"architecture\":\""
#if defined(__aarch64__)
        << "arm64-v8a"
#elif defined(__arm__)
        << "armeabi-v7a"
#else
        << "unknown"
#endif
        << "\",\"pageSize\":" << page_size
        << ",\"onlineCpus\":" << online_cpus
        << ",\"kvmDeviceAccessible\":" << (access("/dev/kvm", R_OK | W_OK) == 0 ? "true" : "false")
#if defined(__aarch64__)
        << ",\"neon\":" << (has_hwcap(kHwcapAsimd) ? "true" : "false")
        << ",\"fp16\":" << (has_hwcap(kHwcapFp16) ? "true" : "false")
        << ",\"dotprod\":" << (has_hwcap(kHwcapDotprod) ? "true" : "false")
        << ",\"sve2\":false"
#else
        << ",\"neon\":false,\"fp16\":false,\"dotprod\":false,\"sve2\":false"
#endif
        << "}";
    return env->NewStringUTF(out.str().c_str());
}

extern "C" JNIEXPORT jstring JNICALL
Java_com_aether_device_NativeDevice_selfTest(JNIEnv* env, jobject) {
    constexpr uint64_t iterations = 2'000'000;
    volatile uint64_t accumulator = 0;
    const auto start = std::chrono::steady_clock::now();
    for (uint64_t i = 0; i < iterations; ++i) {
        accumulator = accumulator + ((i * 0x9E3779B185EBCA87ULL) ^ (i >> 3));
    }
    const auto elapsed = std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::steady_clock::now() - start).count();
    std::ostringstream out;
    out << "{\"ok\":true,\"iterations\":" << iterations
        << ",\"elapsedMicros\":" << elapsed
        << ",\"checksum\":" << static_cast<uint64_t>(accumulator)
        << ",\"scope\":\"foreground-diagnostic-only\"}";
    return env->NewStringUTF(out.str().c_str());
}
