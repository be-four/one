#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${ANDROID_HOME:?Set Android SDK path}"
: "${KOTLIN_LIB_DIR:?Set Kotlin compiler distribution lib directory}"
: "${ONE_KEYSTORE:?Set release signing keystore path}"
: "${ONE_KEY_PASSWORD_FILE:?Set release signing password-file path}"
OUT="${OUT_DIR:-$PWD/build/direct}"
mkdir -p "$OUT"
rm -rf "$OUT/classes" "$OUT/dex"
mkdir -p "$OUT/classes" "$OUT/dex"
BT="$ANDROID_HOME/build-tools/35.0.0"
ANDROID_JAR="$ANDROID_HOME/platforms/android-35/android.jar"
KOTLIN_STDLIB="$(find "$KOTLIN_LIB_DIR" -maxdepth 1 -name 'kotlin-stdlib-[0-9]*.jar' ! -name '*jdk*' | head -1)"
test -f "$KOTLIN_STDLIB"
java -Xmx1500m -cp "$KOTLIN_LIB_DIR/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect -jvm-target 17 -classpath "$ANDROID_JAR:$KOTLIN_STDLIB" -d "$OUT/classes" app/src/main/java/com/one/school/*.kt
# AAPT2 needs a package on the manifest when not using AGP's namespace transformation.
sed 's/<manifest xmlns:android=/<manifest package="com.one.school" xmlns:android=/' app/src/main/AndroidManifest.xml > "$OUT/AndroidManifest.xml"
"$BT/aapt2" compile --dir app/src/main/res -o "$OUT/resources.zip"
"$BT/aapt2" link -I "$ANDROID_JAR" --manifest "$OUT/AndroidManifest.xml" --min-sdk-version 26 --target-sdk-version 34 --version-code 130 --version-name 1.3.0 -A app/src/main/assets -o "$OUT/base.apk" "$OUT/resources.zip"
python - "$OUT" <<'PYCODE'
from pathlib import Path
import sys,zipfile
out=Path(sys.argv[1])
with zipfile.ZipFile(out/'code.jar','w',zipfile.ZIP_DEFLATED) as z:
    for p in (out/'classes').rglob('*'):
        if p.is_file(): z.write(p,p.relative_to(out/'classes').as_posix())
PYCODE
"$BT/d8" --release --min-api 26 --lib "$ANDROID_JAR" --output "$OUT/dex" "$OUT/code.jar" "$KOTLIN_STDLIB"
python - "$OUT" <<'PYCODE'
from pathlib import Path
import sys,zipfile
out=Path(sys.argv[1])
with zipfile.ZipFile(out/'base.apk','a',zipfile.ZIP_STORED) as z:
    for p in (out/'dex').glob('classes*.dex'): z.write(p,p.name)
PYCODE
"$BT/zipalign" -f 4 "$OUT/base.apk" "$OUT/aligned.apk"
"$BT/apksigner" sign --ks "$ONE_KEYSTORE" --ks-key-alias one-school --ks-pass "file:$ONE_KEY_PASSWORD_FILE" --key-pass "file:$ONE_KEY_PASSWORD_FILE" --out "$OUT/ONE-School-1.3.0.apk" "$OUT/aligned.apk"
"$BT/apksigner" verify --verbose --print-certs "$OUT/ONE-School-1.3.0.apk"
"$BT/aapt2" dump badging "$OUT/ONE-School-1.3.0.apk"
sha256sum "$OUT/ONE-School-1.3.0.apk"
