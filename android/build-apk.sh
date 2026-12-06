#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SDK_DIR="${ANDROID_HOME:-$HOME/.local/share/android-sdk}"
BUILD_TOOLS="${SDK_DIR}/build-tools/34.0.0"
PLATFORM_JAR="${SDK_DIR}/platforms/android-34/android.jar"
BUILD_DIR="${ROOT_DIR}/build"
DIST_DIR="${ROOT_DIR}/dist"
KEYSTORE="${BUILD_DIR}/release.keystore"
APK_OUT="${DIST_DIR}/btplay-companion.apk"

if [[ ! -f "${PLATFORM_JAR}" ]] || [[ ! -x "${BUILD_TOOLS}/aapt2" ]]; then
    echo "Android SDK API 34 / build-tools 34.0.0 not found at ${SDK_DIR}" >&2
    exit 1
fi

rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}/gen" "${BUILD_DIR}/obj" "${BUILD_DIR}/dex" "${DIST_DIR}"

"${BUILD_TOOLS}/aapt2" compile --dir "${ROOT_DIR}/res" -o "${BUILD_DIR}/res.zip"

"${BUILD_TOOLS}/aapt2" link \
    -I "${PLATFORM_JAR}" \
    --manifest "${ROOT_DIR}/AndroidManifest.xml" \
    --java "${BUILD_DIR}/gen" \
    -o "${BUILD_DIR}/base.apk" \
    "${BUILD_DIR}/res.zip"

find "${ROOT_DIR}/src" "${BUILD_DIR}/gen" -name "*.java" > "${BUILD_DIR}/sources.txt"

javac --release 17 -cp "${PLATFORM_JAR}" -d "${BUILD_DIR}/obj" @"${BUILD_DIR}/sources.txt"

find "${BUILD_DIR}/obj" -name "*.class" > "${BUILD_DIR}/classes.txt"
"${BUILD_TOOLS}/d8" --min-api 26 --lib "${PLATFORM_JAR}" --output "${BUILD_DIR}/dex" @"${BUILD_DIR}/classes.txt"

cp "${BUILD_DIR}/base.apk" "${BUILD_DIR}/unaligned.apk"
(cd "${BUILD_DIR}/dex" && zip -q -u "${BUILD_DIR}/unaligned.apk" classes.dex)

"${BUILD_TOOLS}/zipalign" -f 4 "${BUILD_DIR}/unaligned.apk" "${BUILD_DIR}/aligned.apk"

KS_PASS="${ANDROID_KEYSTORE_PASS:-btplaydebug}"
KEY_PASS="${ANDROID_KEY_PASS:-btplaydebug}"
KEY_ALIAS="${ANDROID_KEY_ALIAS:-btplay}"

if [[ -n "${ANDROID_KEYSTORE_BASE64:-}" ]]; then
    echo "${ANDROID_KEYSTORE_BASE64}" | base64 -d > "${KEYSTORE}"
else
    keytool -genkeypair -noprompt \
        -keystore "${KEYSTORE}" \
        -storepass "${KS_PASS}" \
        -keypass "${KEY_PASS}" \
        -alias "${KEY_ALIAS}" \
        -keyalg RSA \
        -keysize 2048 \
        -validity 10000 \
        -dname "CN=BTPlay Companion,O=BTPlay,C=US" >/dev/null 2>&1
fi

"${BUILD_TOOLS}/apksigner" sign \
    --ks "${KEYSTORE}" \
    --ks-pass "pass:${KS_PASS}" \
    --key-pass "pass:${KEY_PASS}" \
    --ks-key-alias "${KEY_ALIAS}" \
    --out "${APK_OUT}" \
    "${BUILD_DIR}/aligned.apk"

rm -f "${APK_OUT}.idsig" "${KEYSTORE}"
echo "Built signed APK: ${APK_OUT}"
