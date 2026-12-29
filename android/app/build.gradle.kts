import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Build output, downloaded data and signing keys live outside Google Drive and git.
val work = providers.gradleProperty("pahina.work").orNull ?: System.getenv("PAHINA_BUILD")
    ?: "${System.getProperty("user.home")}/pahina-android-build"
val keyFile = File(providers.gradleProperty("pahina.keys").orNull
    ?: "${System.getProperty("user.home")}/.credentials/pahina-signing/keystore.properties")

android {
    namespace = "com.sojicreates.pahina"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.sojicreates.pahina"
        minSdk = 29
        targetSdk = 36
        versionCode = 3
        versionName = "1.0.2"
        ndk { abiFilters += "arm64-v8a" }
    }

    // The English data for scan text, kept outside Google Drive.
    sourceSets["main"].assets.srcDirs("src/main/assets", "$work/assets-ocr")

    // The office program needs its libraries unpacked on install and unpack.pak stored as is.
    androidResources {
        noCompress += listOf("pak", "traineddata")
        ignoreAssetsPattern = "unpack"
    }
    packaging {
        jniLibs {
            useLegacyPackaging = true
            pickFirsts += "**/libc++_shared.so"
        }
    }

    if (keyFile.isFile) {
        val secret = Properties().apply { keyFile.inputStream().use { load(it) } }
        signingConfigs.create("release") {
            storeFile = File(keyFile.parentFile, secret.getProperty("storeFile"))
            storePassword = secret.getProperty("password")
            keyAlias = secret.getProperty("alias")
            keyPassword = secret.getProperty("password")
        }
        buildTypes["release"].signingConfig = signingConfigs["release"]
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("com.artifex.mupdf:fitz:1.28.5")
    implementation("androidx.core:core-ktx:1.15.0")
    // Word to PDF: LibreOffice, built outside Google Drive (see the trial module).
    implementation(files("$work/vendor/office2pdf/office2pdf/build/outputs/aar/office2pdf-release.aar"))
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation("org.brotli:dec:0.1.2")
    implementation("cz.adaptech.tesseract4android:tesseract4android:4.9.0")
    testImplementation("junit:junit:4.13.2")
}
