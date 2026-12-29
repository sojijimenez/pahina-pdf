# Pahina PDF for Android

Pahina PDF by sojicreates. A PDF reader and tool set that works on the phone itself.

Needs Android 10 or newer on a 64-bit ARM phone. English only.

## What it does

- Read, search, mark, sign and fill PDF forms.
- Join, rotate, delete, reorder and split pages; turn pictures into a PDF.
- Lock or unlock with a password.
- PDF to Word, PDF to Excel, Word to PDF, scan text, make smaller.

The original file is never changed. Saving makes a copy.

## Install

1. On your phone, open the releases page: https://github.com/sojijimenez/pahina-android/releases
2. Tap the newest file ending in `.apk`.
3. Tap the downloaded file.
4. If the phone says it blocks installs from this source, tap **Settings**, switch on **Allow from this source**, then tap Back.
5. Tap **Install**.

## Privacy

The app works offline. The only time it goes online is when it opens, to check the releases page for a newer version. No file and no personal data is sent. You can switch the check off: **Settings and about**, then **Check for a new version when the app opens**. Nothing installs by itself.

## Licence and source

AGPL-3.0. It is built with MuPDF, office2pdf-libreoffice (LibreOffice) and Tesseract. Their licence notices are in the app under **Settings and about**.

## Build from source (Windows)

You need Git Bash, Python, JDK 21 and the Android SDK.

1. Choose a build folder outside any synced drive. The default is `pahina-android-build` in your user folder; set `PAHINA_BUILD` to use another.
2. Set the `JAVA_HOME` (JDK 21) and `ANDROID_HOME` (Android SDK) environment variables.
3. In Git Bash, from this folder, run `bash tools/build_office2pdf.sh`. It fetches office2pdf-libreoffice at commit `42e2ae1`, builds the Word to PDF engine, and downloads the English scan data (checked by checksum).
4. Run `./gradlew :app:assembleDebug`.

A release build is signed only if `.credentials/pahina-signing/keystore.properties` exists in your user folder (or the path given by the `pahina.keys` Gradle property).
