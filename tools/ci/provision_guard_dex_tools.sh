#!/usr/bin/env bash
# Stage 2 of the guard-dex skip audit: provision the pinned tools and honest APK fixtures that the
# guard-dex routing tests look for, so the strict test step can run them instead of skipping.
# Called from .github/workflows/verification.yml. Every download is checked by SHA-256 before use.
set -Eeuo pipefail
shopt -s inherit_errexit

die() { echo "guard-dex provisioning: $*" >&2; exit 1; }

# Stop before creating or installing anything if a required command is missing.
missing_tools=()
for tool in cp curl dirname find gzip id install mkdir mktemp python rm sha256sum sudo tar unzip; do
  if ! command -v "$tool" >/dev/null 2>&1; then missing_tools+=("$tool"); fi
done
if [ "${#missing_tools[@]}" -gt 0 ]; then
  die "required command(s) not found on PATH: ${missing_tools[*]}; refusing"
fi

: "${RUNNER_TEMP:?RUNNER_TEMP must be set}"

dl="${RUNNER_TEMP}/guard-dex-dl"
h="${RUNNER_TEMP}/guard-dex-honest"
lists=$(mktemp -d "$RUNNER_TEMP/guard-dex-lists.XXXXXX") || die "cannot create a temporary directory for file lists"
trap 'rm -rf -- "$lists"' EXIT

sdk=/workspace/qwen_guard/tools/sdk
jdk=/workspace/qwen_guard/tools/jdk
kotlinc_dir=/workspace/synth_shai_pr139/tools/kotlinc

# Print absent, directory, symlink or other. Walk every component with lstat so that only a
# genuinely missing component counts as absent; any other error fails closed.
probe_path() {
  python -B - "$1" <<'PY'
import os, stat, sys
p = sys.argv[1]
if not p.startswith("/"):
    sys.exit("path is not absolute: %s" % p)
parts = [part for part in p.split("/") if part]
cur = "/"
if not parts:
    print("directory")
    sys.exit(0)
for i, part in enumerate(parts):
    if part in (".", ".."):
        sys.exit("path is not normalized: %s" % p)
    cur = os.path.join(cur, part)
    try:
        st = os.lstat(cur)
    except FileNotFoundError:
        print("absent")
        sys.exit(0)
    except OSError as exc:
        sys.exit("cannot inspect %s: %s" % (cur, exc))
    last = i == len(parts) - 1
    if stat.S_ISLNK(st.st_mode):
        if last:
            print("symlink")
            sys.exit(0)
        sys.exit("parent component %s of %s is a symlink" % (cur, p))
    if not last and not stat.S_ISDIR(st.st_mode):
        sys.exit("parent component %s of %s is not a directory" % (cur, p))
if stat.S_ISDIR(st.st_mode):
    print("directory")
else:
    print("other")
PY
}

path_state() {
  # Sets STATE; called directly, so die stops the whole script.
  STATE=$(probe_path "$1") || die "cannot determine whether $1 exists; refusing"
}

require_absent() {
  path_state "$1"
  [ "$STATE" = absent ] || die "$1 already exists ($STATE); refusing"
}

require_absent_or_empty_dir() {
  local p="$1"
  local entries
  path_state "$p"
  case "$STATE" in
    absent) return 0 ;;
    directory) ;;
    symlink) die "destination $p is a symlink; refusing" ;;
    *) die "destination $p exists and is not a directory; refusing" ;;
  esac
  if [ ! -r "$p" ] || [ ! -x "$p" ]; then die "destination $p is not readable and searchable; refusing"; fi
  entries=$(find "$p" -mindepth 1 -print -quit) || die "cannot inspect destination $p; refusing"
  if [ -z "$entries" ]; then return 0; fi
  die "destination $p exists and is not empty; refusing"
}

# The only fixture APK destinations this script writes to. Three of them, and the fixture source
# below, contain the name of the committed fixture project. That name is also the root voice-app
# folder, but these paths are all under /tmp or tools/gradle/guard-routing-fixtures.
fixture_apks=(
  /tmp/b-v16/android-voice-research/app/build/outputs/apk/debug/app-debug.apk
  /tmp/b-v17b/android-voice-research/app/build/outputs/apk/debug/app-debug.apk
  /tmp/pr190-v6b/android-voice-research/app/build/outputs/apk/debug/app-debug.apk
  /tmp/v6c/app.apk
)
fixture_project=tools/gradle/guard-routing-fixtures/android-voice-research

# Fail unless the APK paths read by the routing tests are exactly the allowlist.
python -B - "${fixture_apks[@]}" <<'PY' || die "fixture APK paths in test_guard_routing_bootstrap.py do not match the allowlist"
import ast, pathlib, sys
allowed = set(sys.argv[1:])
root = pathlib.Path.cwd().resolve(strict=True)
voice_root = root / "android-voice-research"
for dest in sorted(allowed):
    parts = dest.split("/")
    resolved = pathlib.Path(dest).resolve(strict=False)
    if (not dest.startswith("/tmp/") or any(x in ("", ".", "..") for x in parts[1:])
            or str(resolved) != dest or not resolved.is_relative_to("/tmp")
            or resolved.is_relative_to(root) or resolved.is_relative_to(voice_root)
            or resolved.is_relative_to(voice_root.resolve(strict=False))):
        sys.exit("allowlisted fixture path is not an isolated /tmp destination: %s" % dest)
tree = ast.parse(pathlib.Path("test_guard_routing_bootstrap.py").read_text(encoding="utf-8"))
found = {n.value for n in ast.walk(tree)
         if isinstance(n, ast.Constant) and isinstance(n.value, str)
         and n.value.startswith("/tmp/") and n.value.endswith(".apk")}
if found != allowed:
    sys.exit("unexpected: %s; missing: %s" % (sorted(found - allowed), sorted(allowed - found)))
PY

# The staging directories must be new, so nothing left over from an earlier run is reused.
require_absent "$dl"
require_absent "$h"

# Clean destinations: refuse if any install or fixture destination already exists and is not an
# empty real directory, or if a fixture APK path already exists. Nothing is deleted or merged.
require_absent_or_empty_dir "$jdk"
require_absent_or_empty_dir "$sdk"
require_absent_or_empty_dir "$kotlinc_dir"
for p in "${fixture_apks[@]}"; do
  require_absent "$p"
  # The fixture directory is the first path component under /tmp, e.g. /tmp/<dir>/...
  fixture_rel="${p#/tmp/}"
  fixture_dir="/tmp/${fixture_rel%%/*}"
  require_absent_or_empty_dir "$fixture_dir"
done

# Copy src to dst. dst is absent or an empty real directory (checked above).
install_dir() {
  local src="$1" dst="$2"
  # sudo only creates the destination directory, owned by the job user; the copy itself is unprivileged.
  local uid gid
  uid=$(id -u) || die "cannot determine the current user id"
  gid=$(id -g) || die "cannot determine the current group id"
  require_absent_or_empty_dir "$dst"
  sudo install -d -o "$uid" -g "$gid" "$dst"
  cp -a "$src/." "$dst/"
}

mkdir -- "$dl" || die "cannot create staging directory $dl"
curl --proto '=https' --tlsv1.2 -fsSL -o "$dl/build-tools.zip" https://dl.google.com/android/repository/build-tools_r35_linux.zip
curl --proto '=https' --tlsv1.2 -fsSL -o "$dl/platform-36.zip" https://dl.google.com/android/repository/platform-36_r02.zip
curl --proto '=https' --tlsv1.2 -fsSL -o "$dl/kotlinc.zip" https://github.com/JetBrains/kotlin/releases/download/v2.0.21/kotlin-compiler-2.0.21.zip
# Temurin 17.0.21.1+2, Linux x64 JDK, from the official Adoptium release on GitHub. The SHA-256 is
# the one in Adoptium's published .sha256.txt for this archive, recomputed locally.
curl --proto '=https' --tlsv1.2 -fsSL -o "$dl/jdk.tar.gz" "https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/OpenJDK17U-jdk_x64_linux_hotspot_17.0.21.1_2.tar.gz"
(cd "$dl" && sha256sum -c - <<'SUMS'
bd3a4966912eb8b30ed0d00b0cda6b6543b949d5ffe00bea54c04c81e1561d88  build-tools.zip
37607369a28c5b640b3a7998868d45898ebcb777565a0e85f9acf36f29631d2e  platform-36.zip
0352c0a45bd22f80f6b26e485cd04da8047baa5de54865281fb9f89a4a7bcf2a  kotlinc.zip
0b0ac5eab6db6abaec68c9913bcddb31321e5da411c45073d520d9c125e6f7b4  jdk.tar.gz
SUMS
)
unzip -q "$dl/build-tools.zip" -d "$dl/bt"
unzip -q "$dl/platform-36.zip" -d "$dl/pf"
unzip -q "$dl/kotlinc.zip" -d "$dl/kt"
mkdir -- "$dl/jdk"
tar -xzf "$dl/jdk.tar.gz" -C "$dl/jdk"
find "$dl/jdk" -mindepth 1 -maxdepth 1 -type d > "$lists/jdk_tops" || die "cannot list the extracted JDK"
mapfile -t jdk_tops < "$lists/jdk_tops" || die "cannot load the extracted JDK listing"
[ "${#jdk_tops[@]}" -eq 1 ] || die "JDK archive must contain exactly one top-level directory"

install_dir "$dl/bt/android-15" "$sdk/build-tools/35.0.0"
install_dir "$dl/pf/android-36" "$sdk/platforms/android-36"
install_dir "$dl/kt/kotlinc" "$kotlinc_dir"
install_dir "${jdk_tops[0]}" "$jdk"

# The pinned dexdump must be the reviewed build: same SHA-256 as DEXDUMP_SHA256 in
# tools/gradle/verify_guard_calls.py, a regular file and not a symlink.
dexdump="$sdk/build-tools/35.0.0/dexdump"
if [ ! -f "$dexdump" ] || [ -L "$dexdump" ]; then die "$dexdump is missing, not a regular file, or a symlink"; fi
echo "ef273cb9e5a01ccbba046ea7c80d73203f0c908d2779b4c58e21091753c86049  $dexdump" | sha256sum -c -
export JAVA_HOME="$jdk"
# Also drop inherited JVM option variables, which would otherwise change how the pinned JVM runs.
# JAVA_OPTS and the KOTLIN_* selectors are read by the kotlinc launcher; drop them too.
unset JAVACMD JDK_JAVA_OPTIONS JAVA_TOOL_OPTIONS _JAVA_OPTIONS JAVA_OPTS KOTLIN_RUNNER KOTLIN_COMPILER KOTLIN_TOOL
export PATH="$JAVA_HOME/bin:$PATH"
hash -r
java_version=$("$JAVA_HOME/bin/java" -version 2>&1) || die "cannot run $JAVA_HOME/bin/java -version; refusing"
printf '%s\n' "$java_version"
case $'\n'"$java_version"$'\n' in
  *$'\n'"OpenJDK Runtime Environment Temurin-17.0.21.1+2 (build 17.0.21.1+2)"$'\n'*) ;;
  *) die "unexpected Java version; expected 17.0.21.1+2; refusing" ;;
esac

# Honest voice APK, built the same way as RealVoiceApkBytecodeTest: the committed routing fixture
# sources plus the three shared guard files. Only the pinned fixture project is accepted.
find tools/gradle/guard-routing-fixtures -mindepth 1 -maxdepth 1 \( -type d -o -type l \) > "$lists/fixture_projects" || die "cannot list tools/gradle/guard-routing-fixtures"
mapfile -t fixture_projects < "$lists/fixture_projects" || die "cannot load the fixture project listing"
[ "${#fixture_projects[@]}" -eq 1 ] || die "expected exactly one project under tools/gradle/guard-routing-fixtures"
[ "${fixture_projects[0]}" = "$fixture_project" ] || die "unexpected fixture project ${fixture_projects[0]}; expected $fixture_project"
repo_root=$(pwd -P) || die "cannot determine the repository path"
voice="$fixture_project/app/src/main/java"
path_state "$repo_root/$voice"
[ "$STATE" = directory ] || die "fixture source $voice is not a real directory; refusing"
source_links=$(find "$repo_root/$voice" -type l -print -quit) || die "cannot inspect fixture source $voice"
[ -z "$source_links" ] || die "fixture source contains a symlink: $source_links"
guards=android-app/app/src/main/java/org/tuuwanasavi/synthshai
require_absent "$h"
mkdir -- "$h" || die "cannot create staging directory $h"
mkdir -- "$h/out" "$h/dex"
cp -a "$voice" "$h/src"
for n in OutputGuard.kt VietnameseRules.kt SynthCodeRegistry.kt; do
  cp "$guards/$n" "$h/src/org/tuuwanasavi/synthshai/$n"
done
export PATH="$JAVA_HOME/bin:$PATH"
"$kotlinc_dir/bin/kotlinc" "$h/src" -classpath "$sdk/platforms/android-36/android.jar" -d "$h/out"
find "$h/out" -name '*.class' -print0 > "$lists/classes" || die "cannot collect compiled .class files from $h/out"
mapfile -d '' classes < "$lists/classes" || die "cannot load the compiled .class file list"
[ "${#classes[@]}" -gt 0 ] || die "kotlinc produced no .class files"
"$sdk/build-tools/35.0.0/d8" --output "$h/dex" "${classes[@]}"
(cd "$h" && jar cf app-debug.apk -C dex .)
ANDROID_HOME="$sdk" python -B tools/gradle/verify_guard_calls.py --apk "$h/app-debug.apk"
for p in "${fixture_apks[@]}"; do
  require_absent "$p"
  fixture_rel="${p#/tmp/}"
  fixture_dir="/tmp/${fixture_rel%%/*}"
  require_absent_or_empty_dir "$fixture_dir"
  fixture_parent=$(dirname -- "$p") || die "cannot determine the parent of fixture $p"
  mkdir -p -- "$fixture_parent"
  path_state "$fixture_parent"
  [ "$STATE" = directory ] || die "fixture directory $fixture_parent is not a real directory; refusing"
  require_absent "$p"
  cp -- "$h/app-debug.apk" "$p"
done
