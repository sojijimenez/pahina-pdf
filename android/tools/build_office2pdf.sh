#!/usr/bin/env bash
# Builds the Word-to-PDF engine (office2pdf + LibreOffice) on this Windows laptop.
# Run in Git Bash. Output stays in C:/Users/Soji/pahina-android-build.
set -euo pipefail
HOME_DIR="${PAHINA_BUILD:-$HOME/pahina-android-build}"
REPO="$HOME_DIR/vendor/office2pdf"
export JAVA_HOME="${JAVA_HOME:?set JAVA_HOME to a JDK 21 folder}"
export ANDROID_HOME="${ANDROID_HOME:?set ANDROID_HOME to the Android SDK folder}"

[ -d "$REPO" ] || git clone https://github.com/ibrahimGhailani/office2pdf-libreoffice "$REPO"
cd "$REPO"
git checkout -q 42e2ae1

# Windows fixes: this unzip's "*" stops at "/", and "python3" is a Store stub.
sed -i -E 's#"assets/(program|share|unpack/program|unpack/etc|unpack/user)/\*"#"assets/\1/**"#' native/scripts/fetch-payload.sh
mkdir -p "$HOME_DIR/shim"
printf '#!/bin/sh\nexec python "$@"\n' > "$HOME_DIR/shim/python3"
chmod +x "$HOME_DIR/shim/python3"
export PATH="$HOME_DIR/shim:$PATH:/ucrt64/bin"

bash native/scripts/fetch-payload.sh --abi arm64-v8a
bash native/scripts/install-payload.sh --abi arm64-v8a --clean
./gradlew :office2pdf:assembleRelease -Pkotlin.jvm.target.validation.mode=warning -q
ls -l office2pdf/build/outputs/aar/

# The English data for scan text (checked against the copy the app was tested with).
DATA="$HOME_DIR/assets-ocr/tessdata/eng.traineddata"
mkdir -p "$(dirname "$DATA")"
[ -f "$DATA" ] || curl -fsSL -o "$DATA" https://github.com/tesseract-ocr/tessdata_fast/raw/main/eng.traineddata
echo "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2 *$DATA" | sha256sum -c -
