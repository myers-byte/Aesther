plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}
android {
    namespace = "com.aether.device"
    compileSdk = 35
    ndkVersion = "27.0.12077973"
    defaultConfig {
        applicationId = "com.aether.device"
        minSdk = 29
        targetSdk = 35
        versionCode = 5
        versionName = "0.8.0"
        // Phones, and Android on Intel or AMD.
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
        externalNativeBuild { cmake { cppFlags += listOf("-std=c++20", "-O2", "-fvisibility=hidden") } }
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    buildTypes {
        debug { applicationIdSuffix = ".debug" }
        release {
            // Not shrunk, so the app that is tested is the app that is released. The release workflow
            // replaces this throwaway signature with the owner's.
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    testBuildType = "release"
    // Programs have to be files that Android itself installed, so the libraries are unpacked at the install.
    packaging { jniLibs { useLegacyPackaging = true; keepDebugSymbols += "**/libae_*.so"; keepDebugSymbols += "**/libpython3*.so" } }
    externalNativeBuild { cmake { path = file("src/main/cpp/CMakeLists.txt"); version = "3.22.1" } }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    testOptions { unitTests.isIncludeAndroidResources = true }
}
dependencies {
    implementation("androidx.webkit:webkit:1.12.1")
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
}
