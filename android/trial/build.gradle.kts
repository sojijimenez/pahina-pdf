plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val buildHome = "C:/Users/Soji/pahina-android-build"

android {
    namespace = "com.sojicreates.pahina.trial"
    compileSdk = 36
    defaultConfig {
        applicationId = "com.sojicreates.pahina.trial"
        minSdk = 29
        targetSdk = 36
        versionCode = 1
        versionName = "trial"
        ndk { abiFilters += "arm64-v8a" }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    // Made-up test files and OCR data, both kept outside Google Drive.
    sourceSets["main"].assets.srcDirs("$buildHome/testfiles", "$buildHome/assets-ocr")
    // LibreOffice needs its libraries unpacked on install and unpack.pak stored as is.
    androidResources {
        noCompress += "pak"
        ignoreAssetsPattern = "unpack"
    }
    packaging {
        jniLibs {
            useLegacyPackaging = true
            pickFirsts += "**/libc++_shared.so"
        }
    }
}

dependencies {
    implementation("com.artifex.mupdf:fitz:1.28.5")
    implementation("cz.adaptech.tesseract4android:tesseract4android:4.9.0")
    // Word to PDF, built by tools/build_office2pdf.sh.
    implementation(files("$buildHome/vendor/office2pdf/office2pdf/build/outputs/aar/office2pdf-release.aar"))
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation("org.brotli:dec:0.1.2")
}
