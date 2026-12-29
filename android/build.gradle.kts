plugins {
    id("com.android.application") version "8.10.1" apply false
    id("org.jetbrains.kotlin.android") version "2.0.21" apply false
}

// Build output stays out of Google Drive.
allprojects {
    val work = providers.gradleProperty("pahina.work").orNull ?: System.getenv("PAHINA_BUILD")
        ?: "${System.getProperty("user.home")}/pahina-android-build"
    layout.buildDirectory.set(file("$work/gradle/${project.name}"))
}
