#include <jni.h>
#include <sched.h>
#include <sys/auxv.h>
#include <time.h>
#include <unistd.h>
#include <chrono>
#include <cstdint>
#include <sstream>
#include <fstream>
#include <string>
#include <thread>
#include <vector>
#include <atomic>
#include <algorithm>
#if defined(__aarch64__)
static constexpr unsigned long kHwcapAsimd = 1UL << 1;
static constexpr unsigned long kHwcapFp16 = 1UL << 10;
static constexpr unsigned long kHwcapDotprod = 1UL << 20;
static constexpr unsigned long kHwcap2Sve2 = 1UL << 1;
#endif

static long read_sysfs_long(const std::string& path) {
    std::ifstream input(path);
    long value = -1;
    return (input >> value) ? value : -1;
}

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
#elif defined(__x86_64__)
        << "x86_64"
#else
        << "unknown"
#endif
        << "\",\"pageSize\":" << page_size
        << ",\"onlineCpus\":" << online_cpus
        << ",\"kvmDeviceAccessible\":" << (access("/dev/kvm", R_OK | W_OK) == 0 ? "true" : "false")
        << ",\"cpuTopology\":[";
    for (long cpu = 0; cpu < std::min(online_cpus, 64L); ++cpu) {
        if (cpu) out << ",";
        const std::string base = "/sys/devices/system/cpu/cpu" + std::to_string(cpu);
        out << "{\"cpu\":" << cpu
            << ",\"capacity\":" << read_sysfs_long(base + "/cpu_capacity")
            << ",\"maxFreqKHz\":" << read_sysfs_long(base + "/cpufreq/cpuinfo_max_freq") << "}";
    }
    out << "],\"hwcap\":" << getauxval(AT_HWCAP) << ",\"hwcap2\":" << getauxval(AT_HWCAP2);
#if defined(__aarch64__)
        out << ",\"neon\":" << (has_hwcap(kHwcapAsimd) ? "true" : "false");
        out << ",\"fp16\":" << (has_hwcap(kHwcapFp16) ? "true" : "false");
        out << ",\"dotprod\":" << (has_hwcap(kHwcapDotprod) ? "true" : "false");
        out << ",\"sve2\":" << ((getauxval(AT_HWCAP2) & kHwcap2Sve2) != 0 ? "true" : "false");
#else
        out << ",\"neon\":false,\"fp16\":false,\"dotprod\":false,\"sve2\":false";
#endif
    out << "}";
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


extern "C" JNIEXPORT jstring JNICALL
Java_com_aether_device_NativeDevice_runCapsule(JNIEnv* env, jobject, jint requested_workers, jlong requested_ops) {
    const int cpu_count = static_cast<int>(std::max(1L, sysconf(_SC_NPROCESSORS_ONLN)));
    const int workers = std::clamp(static_cast<int>(requested_workers), 1, std::min(8, cpu_count));
    const uint64_t operations = static_cast<uint64_t>(std::clamp<jlong>(requested_ops, 1000, 2000000));
    std::atomic<uint64_t> checksum{0};
    std::vector<std::thread> pool;
    pool.reserve(static_cast<size_t>(workers));
    const auto start = std::chrono::steady_clock::now();
    try {
        for (int w = 0; w < workers; ++w) {
            pool.emplace_back([w, operations, &checksum]() {
                uint64_t local = static_cast<uint64_t>(w + 1);
                const uint64_t per_worker = operations;
                for (uint64_t i = 0; i < per_worker; ++i) {
                    const uint64_t n = i + static_cast<uint64_t>(w) * per_worker;
                    local = (local * 0x9E3779B185EBCA87ULL) ^ (n + (local >> 7));
                }
                checksum.fetch_xor(local, std::memory_order_relaxed);
            });
        }
    } catch (...) {
        for (auto& worker : pool) if (worker.joinable()) worker.join();
        return env->NewStringUTF("{\"ok\":false,\"reason\":\"worker_creation_failed\"}");
    }
    for (auto& worker : pool) if (worker.joinable()) worker.join();
    const auto elapsed = std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::steady_clock::now() - start).count();
    std::ostringstream out;
    out << "{\"runtime\":\"AETHER_DEVICE_CAPSULE_V1\",\"lane\":\"CPU\",\"workers\":" << workers
        << ",\"operationsPerWorker\":" << operations
        << ",\"elapsedMicros\":" << elapsed
        << ",\"checksum\":" << checksum.load(std::memory_order_relaxed)
        << ",\"hostKernelAuthority\":\"Android\",\"rootRequired\":false}";
    return env->NewStringUTF(out.str().c_str());
}

// The same integer and floating-point work on every core, one core at a time. Android may hide some cores.
extern "C" JNIEXPORT jstring JNICALL
Java_com_aether_device_NativeDevice_verifyCores(JNIEnv* env, jobject) {
    auto work = [](double& real) {
        uint64_t value = 1;
        real = 0.5;
        for (uint64_t i = 1; i <= 20'000'000; ++i) {
            value = (value ^ i) * 0x9E3779B97F4A7C15ULL;
            value ^= value >> 29;
            real = real * 3.9 * (1.0 - real);
        }
        return value;
    };
    double expected_real = 0;
    const uint64_t expected = work(expected_real);
    cpu_set_t original;
    sched_getaffinity(0, sizeof(original), &original);
    int cores = 0, wrong = 0;
    std::ostringstream detail;
    for (int cpu = 0; cpu < 64; ++cpu) {
        if (!CPU_ISSET(cpu, &original)) continue;
        cpu_set_t one;
        CPU_ZERO(&one);
        CPU_SET(cpu, &one);
        if (sched_setaffinity(0, sizeof(one), &one) != 0) continue;
        const auto start = std::chrono::steady_clock::now();
        double real = 0;
        const bool right = work(real) == expected && real == expected_real;
        const auto micros = std::chrono::duration_cast<std::chrono::microseconds>(
            std::chrono::steady_clock::now() - start).count();
        detail << (cores ? "," : "") << "{\"cpu\":" << cpu << ",\"right\":" << (right ? "true" : "false")
               << ",\"micros\":" << micros << "}";
        ++cores;
        wrong += right ? 0 : 1;
    }
    sched_setaffinity(0, sizeof(original), &original);
    std::ostringstream out;
    out << "{\"cores\":" << cores << ",\"wrong\":" << wrong << ",\"each\":[" << detail.str() << "]}";
    return env->NewStringUTF(out.str().c_str());
}

extern "C" JNIEXPORT jstring JNICALL
Java_com_aether_device_NativeDevice_verifyMemory(JNIEnv* env, jobject, jint mebibytes) {
    const size_t words = static_cast<size_t>(std::clamp(static_cast<int>(mebibytes), 1, 256)) << 17;
    std::vector<uint64_t> block(words);
    volatile uint64_t* memory = block.data();
    uint64_t errors = 0;
    const auto start = std::chrono::steady_clock::now();
    for (const uint64_t pattern : {0ULL, ~0ULL, 0xAAAAAAAAAAAAAAAAULL, 0x5555555555555555ULL}) {
        for (size_t i = 0; i < words; ++i) memory[i] = pattern ^ (i * 0x9E3779B97F4A7C15ULL);
        for (size_t i = words; i-- > 0;) errors += memory[i] != (pattern ^ (i * 0x9E3779B97F4A7C15ULL));
    }
    const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
    std::ostringstream out;
    out << "{\"errors\":" << errors << ",\"mebibytesPerSecond\":" << static_cast<long>(words / 131072.0 * 8 / seconds) << "}";
    return env->NewStringUTF(out.str().c_str());
}

// How late the kernel wakes a thread that asked for the next millisecond.
extern "C" JNIEXPORT jstring JNICALL
Java_com_aether_device_NativeDevice_wakeDelays(JNIEnv* env, jobject, jint count) {
    const int total = std::clamp(static_cast<int>(count), 100, 20000);
    std::vector<int64_t> late;
    late.reserve(total);
    timespec next{};
    clock_gettime(CLOCK_MONOTONIC, &next);
    for (int i = 0; i < total; ++i) {
        next.tv_nsec += 1'000'000;
        if (next.tv_nsec >= 1'000'000'000) { next.tv_nsec -= 1'000'000'000; ++next.tv_sec; }
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, nullptr);
        timespec now{};
        clock_gettime(CLOCK_MONOTONIC, &now);
        late.push_back((now.tv_sec - next.tv_sec) * 1'000'000 + (now.tv_nsec - next.tv_nsec) / 1000);
    }
    std::sort(late.begin(), late.end());
    std::ostringstream out;
    out << "{\"samples\":" << total << ",\"p50\":" << late[total / 2] << ",\"p99\":" << late[total * 99 / 100]
        << ",\"worst\":" << late.back() << "}";
    return env->NewStringUTF(out.str().c_str());
}
