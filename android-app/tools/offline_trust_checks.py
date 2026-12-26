"""Static checks for the Offline Trust Test Pack (reads source files only; no device, model or network).

Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.

Each check returns a row: id, route, scenario, expected, actual, result ("PASS"/"FAIL"), known_gap ("yes"/"no"), note.
A row with known_gap == "yes" is an honest gap: it must FAIL today. If someone closes the gap, the row flips to PASS and
test_android_output_routes.py tells them to update the matrix.
"""
import hashlib
import sys
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "android-app"
SRC = APP / "app/src/main/java/org/tuuwanasavi/synthshai"
MAIN = (SRC / "MainActivity.kt").read_text(encoding="utf-8")
MANIFEST = (APP / "app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
EMULATOR = (APP / "tools/emulator_local_chat_smoke.py").read_text(encoding="utf-8")
GRADLE = (APP / "app/build.gradle.kts").read_text(encoding="utf-8")

# Exception-text status assignments that exist today (system text, not model output, and not guarded).
KNOWN_DYNAMIC_STATUS = {
    "error.status",  # showError(): fixed friendly text + local error code from ErrorReport.kt (RTE-04 fix)
    'if (stop.get()) "Stopped" else showError(ErrorReport.forWork(e, label.startsWith("Preparing")), e)',
    'previousGenerationExit(context, prefs) ?: if (ready) "Model ready" else "Select the Qwen2.5-0.5B-Instruct Q4_K_M file"',
    # ReplySpeech.statusAfterWork: a speech notice (only OfflineSpeaker's fixed notices or ReplySpeech.CHECK_TIMED_OUT_NOTICE,
    # pinned by test_shai_persona.py) else the fixed "Stopped" / "Model ready".
    "ReplySpeech.statusAfterWork(stop.get(), speechNotice)",
    'speechNotice ?: if (clearedOk) "Chat cleared" else "Could not clear saved chat"',  # clearChat(): a speech notice (fixed notices only) else the fixed "Chat cleared".
    "label",  # runWork(label): callers pass fixed strings such as "Generating on this phone…"
}


def row(id_, route, scenario, expected, actual, ok, gap="no", note=""):
    return {"id": id_, "route": route, "scenario": scenario, "expected": expected, "actual": actual,
            "result": "PASS" if ok else "FAIL", "known_gap": gap, "note": note}


def status_rhs():
    return [m.strip() for m in re.findall(r"^\s*status = (.+?)\s*$", MAIN, flags=re.M)]


# ---- RTE-10: the voice app, if it is on the branch, must use the ONE shared guard (android-app's) ----
VOICE_GUARD_FILES = ("OutputGuard.kt", "VietnameseRules.kt", "SynthCodeRegistry.kt", "OutputGuardTest.kt")
# Gradle build output. The voice build COPIES the shared guard into app/build/generated/shared-guard/ at build time (never into git),
# so that generated copy is expected and is not counted as "a copy kept by the voice app".
BUILD_OUTPUT_DIRS = {"build", ".gradle", ".cxx"}
RTE10_SCENARIO = "Voice code, if present, uses the one shared guard and the text-chat app has no microphone"


def _load_voice_wiring_checker(root):
    """The strict structural checker of test_voice_shared_guard.py (one definition, shared with the regression tests)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("test_voice_shared_guard_checks", root / "test_voice_shared_guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def voice_guard_copies(voice_dir):
    """Paths (relative to voice_dir) of guard files kept anywhere under the voice folder, ignoring Gradle build output."""
    found = []
    for p in voice_dir.rglob("*"):
        if p.name in VOICE_GUARD_FILES and p.is_file():
            rel = p.relative_to(voice_dir)
            if not (set(rel.parts[:-1]) & BUILD_OUTPUT_DIRS):
                found.append(rel.as_posix())
    return sorted(found)


_VOICE_KTS = {"build.gradle.kts", "settings.gradle.kts", "app/build.gradle.kts", "linux-cli/build.gradle.kts"}
_VOICE_REACH = re.compile(r"(?<![\w$])(?:buildFileName|buildFile|projectDir|afterEvaluate|beforeEvaluate|projectsEvaluated|"
                          r"subprojects|allprojects|findProject|evaluationDependsOn|configureEach|includeBuild|setSrcDirs|srcDirs|"
                          r"withGroovyBuilder)(?![\w$])|(?<![\w$])(?:project|apply)\s*\(|(?<![\w$])gradle\s*\.|"
                          r"(?<![\w$])rootProject\s*\.(?!\s*name\s*=)")


def _voice_other_build_file_problems(voice_dir):
    """The other Gradle files of the voice build must not reach into :app (Pluto, gate 3 round 6, FAULT 2): settings can
    point :app at another build file (buildFileName), the root or linux-cli build can configure :app after it is
    evaluated, and buildSrc or an extra script can do anything. Fails closed on what these files never need."""
    out = []
    kts = sorted(p.relative_to(voice_dir).as_posix() for p in voice_dir.rglob("*.gradle.kts")
                 if p.is_file() and not (set(p.relative_to(voice_dir).parts[:-1]) & BUILD_OUTPUT_DIRS))
    extra = [k for k in kts if k not in _VOICE_KTS]
    if extra:
        out.append("unexpected Gradle script(s) in the voice build: %s" % ", ".join(extra))
    if (voice_dir / "buildSrc").exists() and any((voice_dir / "buildSrc").iterdir()):
        out.append("buildSrc is not allowed in the voice build")
    for rel in sorted(_VOICE_KTS - {"app/build.gradle.kts"}):
        p = voice_dir / rel
        if not p.is_file():
            continue
        try:
            code = _strip_kotlin_comments(p.read_text(encoding="utf-8"))
        except Exception as exc:
            out.append("%s cannot be read: %s" % (rel, exc))
            continue
        hits = sorted(set(m.group(0).strip() for m in _VOICE_REACH.finditer(code)))
        if hits:
            out.append("%s reaches into other projects or build files: %s" % (rel, ", ".join(hits)))
    return out


VOICE_WORKFLOW = ".github/workflows/android-voice-confirm.yml"
ASSERT_INIT = "tools/gradle/shared-guard-assert.init.gradle"
ASSERT_VERIFY = "tools/gradle/verify_shared_guard_build.py"


_VERIFY_RUN = ('python3 tools/gradle/verify_shared_guard_build.py android-voice-research --nonce "$SHARED_GUARD_NONCE" '
               '--require compileDebugKotlin --canonical-from-git HEAD')
_NONCE_ENV = {"SHARED_GUARD_NONCE": "${{ github.run_id }}-${{ github.run_attempt }}"}
_STEP_KEYS = frozenset(("name", "uses", "run", "id", "if", "env", "with", "working-directory", "shell", "continue-on-error",
                        "timeout-minutes"))
_ALLOWED_USES = ("actions/checkout@", "actions/setup-java@", "gradle/actions/setup-gradle@", "actions/upload-artifact@")
# Round 8 reviews (Hope N6/N7, Jupiter N4, Pluto N2): each action is pinned to its reviewed commit and its exact inputs, and
# there is exactly one upload step. A real change updates this table in the same reviewed diff.
_USES_WITH = {
    "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1": {},
    "actions/setup-java@77dd5b2ce225ea11469928ac317850245a74ae78": {"distribution": "temurin", "java-version": "'17'"},
    "gradle/actions/setup-gradle@8da46b539cd8fe6ab27ca75128919a18d757604c": {"gradle-version": "'8.10.2'"},
    "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9": {
        "name": "SYNTH_SHAI_Reviewed_Qwen_Voice_${{ github.sha }}", "path": "deliverables/android-diagnostics/",
        "if-no-files-found": "error", "retention-days": "7"},
}
_TOP_KEYS = frozenset(("name", "on", "permissions", "jobs"))
_JOB_KEYS = frozenset(("runs-on", "timeout-minutes", "steps"))
# Hope, round 8 n1: the triggers are pinned (sha256 of the on: block), so the workflow cannot stop running on guard changes.
_ON_BLOCK_SHA256 = "9066fe7aa6cfce4c7493fcc52eb7810fb5a3ab22ea184cd4e72c1766ca77e549"
_PERMISSIONS_BLOCK = "permissions:\n  contents: read"
_GUARD_DEX_JOB_START = "  guard-dex:\n"
_GUARD_DEX_JOB_SHA256 = "f5150e002d3db43520f6bb7bb2d60874b1ad7d7a1d61d2d81fd2f842e42c3062"   # the guard-dex job text, from its comment to the end of the file
_ALLOWED_ENV = frozenset(("SHARED_GUARD_NONCE", "SOURCE_SHA"))
_GRADLE_TASK = re.compile(r"^:app:[A-Za-z]+$")


def _prepare_lines(text, problems):
    """The workflow's lines with comments removed, the way YAML does it, or a problem where this small reader cannot be
    sure. Round 8 reviews: SHAI (ChatGPT) F1, quoted or escaped keys ("if": false, "i\\u0066": false); Jupiter F1, " #"
    inside quotes or a run block is not a comment, and double-quote escapes (gra\\x64le) are decoded by YAML. So: a block
    scalar body is kept as written and may not hold "#"; a "#" on a line with a quote, a quoted, escaped, tagged or
    complex key, a quoted run value and a backslash inside double quotes are all refused (fail closed). Top-level and
    job-level keys are allow-listed and the runner is ubuntu-latest (Hope N23)."""
    out, block_indent, in_jobs = [], None, False
    for raw in text.splitlines():
        ind = len(raw) - len(raw.lstrip())
        if block_indent is not None:
            if not raw.strip() or ind > block_indent:
                if "#" in raw:
                    problems.append("a '#' inside a block scalar is not supported: %r" % raw.strip())
                out.append(raw.rstrip())
                continue
            block_indent = None
        st = raw.strip()
        if not st or st.startswith("#"):
            out.append("")
            continue
        if "#" in raw:
            if re.search(r"[\"']", raw):
                problems.append("a '#' on a line with quotes is not supported: %r" % st)
            raw = re.sub(r"(^|\s)#.*$", "", raw)
        l = raw.rstrip()
        if re.match(r"^\s*(?:-\s+)?[\"'?!{\[&*|>%@\x60\\]", l) and ":" in l:
            problems.append("a quoted, escaped, tagged or complex mapping key is not supported: %r" % st)
        if re.search(r'"[^"]*\\', l):
            problems.append("a backslash escape inside double quotes is not supported: %r" % st)
        if re.match(r"^\s*(?:-\s+)?run:\s*[\"']", l):
            problems.append("a quoted run value is not supported: %r" % st)
        if re.search(r":\s*[|>][-+]?[0-9]", l):
            problems.append("a block scalar indentation indicator is not supported: %r" % st)
        if re.search(r"[\"']", re.sub(r"\"[^\"]*\"|'[^']*'", "", l)):
            problems.append("an unclosed quote (a quoted scalar over several lines) is not supported: %r" % st)
        if re.search(r":\s*[|>][-+0-9]*$", l):
            block_indent = ind + 2 if l.lstrip().startswith("-") else ind
        if ind == 0:
            k = re.match(r"^([\w-]+):", l)
            if not k or k.group(1) not in _TOP_KEYS:
                problems.append("top-level workflow key not allowed: %r" % st)
            in_jobs = bool(k) and k.group(1) == "jobs"
        elif in_jobs and ind == 4:
            k = re.match(r"^    ([\w-]+):\s*(.*)$", l)
            if not k or k.group(1) not in _JOB_KEYS:
                problems.append("job key not allowed (only %s): %r" % (", ".join(sorted(_JOB_KEYS)), st))
            elif k.group(1) == "runs-on" and k.group(2) != "ubuntu-latest":
                problems.append("the voice job must run on ubuntu-latest: %r" % st)
        elif in_jobs and ind not in (2,) and ind < 6:
            problems.append("job layout not understood: %r" % st)
        out.append(l)
    return out


def _workflow_steps(text):
    """(steps, problems) for a GitHub workflow with ONE job. Each step is a dict: keys (its own keys and their one-line
    values), env and with (their sub-keys), run (the command; a block scalar joined with newlines and backslash
    continuations joined), block (True if run is a block scalar). Comments are removed. A layout this small reader does
    not know (flow style, anchors, a second job, job- or workflow-level env/defaults/if) is a problem: fail closed.
    Pluto (Grok Bot), gate 3 round 7, FAULT 2; tightened by 水銀 (Grok Bot), round 8."""
    problems, steps, cur, key_indent, sub = [], [], None, None, None
    lines = _prepare_lines(text, problems)
    jobs_at = next((k for k, l in enumerate(lines) if l == "jobs:"), None)
    if jobs_at is None:
        return [], ["workflow has no top-level jobs:"]
    jobs = [l for l in lines[jobs_at + 1:] if re.match(r"^  [\w-]+:\s*$", l)]
    if len(jobs) != 1:
        problems.append("workflow must have exactly one job (found %d)" % len(jobs))
    steps_indent, i = None, 0
    while i < len(lines):
        l = lines[i]
        i += 1
        if not l.strip():
            continue
        ind = len(l) - len(l.lstrip())
        if steps_indent is not None and ind <= steps_indent:
            steps_indent, cur = None, None
        if steps_indent is None:
            if re.match(r"^\s*steps:\s*$", l):
                steps_indent = ind
                continue
            if re.search(r"(^|[\s:])(?:<<:|[&*][\w-]+)", l) and "${{" not in l:
                problems.append("workflow uses a YAML anchor, alias or merge key: %r" % l.strip())
            if re.match(r"^\s*(env|defaults|shell|if|continue-on-error):", l) and not l.startswith("on:"):
                problems.append("workflow has %r outside a step" % l.strip())
            continue
        m = re.match(r"^(\s*)-\s*(.*)$", l)
        if m and len(m.group(1)) == ind and ind <= steps_indent + 2:
            if ind != steps_indent + 2:
                problems.append("steps list layout not understood: %r" % l.strip())
                continue
            if not re.match(r"^[\w-]+:", m.group(2)):
                problems.append("step not written as  - key: value : %r" % l.strip())
                continue
            cur = {"keys": {}, "env": {}, "with": {}, "run": None, "block": False}
            steps.append(cur)
            key_indent = ind + 2
            l = " " * key_indent + m.group(2)
            ind = key_indent
        if cur is None:
            problems.append("line inside steps outside any step: %r" % l.strip())
            continue
        if ind == key_indent:
            k = re.match(r"^\s*([\w-]+):\s*(.*)$", l)
            if not k:
                problems.append("step line not understood: %r" % l.strip())
                continue
            key, val = k.group(1), k.group(2)
            if key not in _STEP_KEYS:
                problems.append("step key %r is not supported" % key)
            if key in cur["keys"]:
                problems.append("step key %r given twice" % key)
            if val.startswith(("{", "[", "&", "*", "!")):
                problems.append("step key %r uses a flow value, anchor, alias or tag" % key)
            cur["keys"][key] = val
            sub = key
            if key == "run":
                if val in ("|", ">", "|-", ">-", "|+", ">+"):
                    body = []
                    while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > key_indent):
                        body.append(lines[i].strip())
                        i += 1
                    val = "\n".join(body).strip("\n")
                    cur["block"] = True
                cur["run"] = re.sub(r"\\\s*\n\s*", " ", val)
                cur["run_raw"] = val
            continue
        if ind > key_indent and sub in ("env", "with"):
            k = re.match(r"^\s*([\w-]+):\s*(.*)$", l)
            if not k or ind != key_indent + 2:
                problems.append("%s line not understood: %r" % (sub, l.strip()))
                continue
            cur[sub][k.group(1)] = k.group(2)
            continue
        problems.append("step line not understood: %r" % l.strip())
    return steps, problems


_MATERIALIZE_RUN = """set -eu
mkdir -p .trusted-init
git show HEAD:tools/gradle/shared-guard-assert.init.gradle > .trusted-init/shared-guard-assert.init.gradle
echo "bba8013b5e9f0d1cdebfa809d829b6fd864c0c1285d23f28ca2a4f212dadaa6d  .trusted-init/shared-guard-assert.init.gradle" | sha256sum -c -"""


def _gradle_step_problems(s):
    """A voice CI gradle step must be ONE plain command: gradle (the pinned one from setup-gradle, never a wrapper) with
    only --no-daemon, --stacktrace, -I ../tools/gradle/shared-guard-assert.init.gradle (once), the nonce property (once)
    and :app: tasks. No shell operators, quotes, expansions or continuations, so an -I inside another argument, an echo,
    a second command or || true cannot count. Round 8 (SHAI, Hope, Jupiter, Muskegon, Pluto)."""
    out, run = [], s["run"]
    label = run.splitlines()[0] if run else ""
    if s["block"]:
        out.append("voice CI gradle step must be a one-line run, not a block scalar: %r" % label)
    if s["keys"].get("working-directory") != "android-voice-research":
        out.append("voice CI gradle step must run in working-directory android-voice-research: %r" % label)
    if s["env"] != _NONCE_ENV:
        out.append("voice CI gradle step env must be exactly SHARED_GUARD_NONCE = run id and attempt: %r" % label)
    rest = run.replace('-DsharedGuardAssert.nonce="$SHARED_GUARD_NONCE"', "", 1)
    toks = rest.split()
    if sum(1 for k in range(len(toks) - 1) if toks[k] == "-I" and toks[k + 1] == "../.trusted-init/shared-guard-assert.init.gradle") != 1:
        out.append("voice CI runs gradle without -I ../%s exactly once as its own argument: %r" % (ASSERT_INIT, label))
    if re.search(r"[;&|<>\x60$()\\'\"\n{}*?\[\]~]", rest):
        out.append("voice CI gradle step uses shell syntax (operators, quotes, expansions): %r" % label)
        return out
    if not toks or toks[0] != "gradle":
        out.append("voice CI runs gradle through something other than a plain  gradle  command: %r" % label)
        return out
    inits = tasks = 0
    k = 1
    while k < len(toks):
        t = toks[k]
        if t == "-I" and k + 1 < len(toks) and toks[k + 1] == "../.trusted-init/shared-guard-assert.init.gradle":
            inits += 1
            k += 2
            continue
        if _GRADLE_TASK.match(t):
            tasks += 1
        elif t not in ("--no-daemon", "--stacktrace"):
            out.append("voice CI gradle step has an argument outside the allowed list: %r" % t)
        k += 1
    if run.count('-DsharedGuardAssert.nonce="$SHARED_GUARD_NONCE"') != 1:
        out.append("voice CI gradle step must pass the nonce once: %r" % label)
    if not tasks:
        out.append("voice CI gradle step runs no :app: task: %r" % label)
    return out


def _guard_dex_member_problems(prefix):
    """SHAI (ChatGPT), round 9 F1: the guard-dex text must be a member of the jobs mapping, not hidden inside a scalar
    (delete the first name: and put an unindented "name: |" before the guard-dex comment). So the text before it must
    end inside jobs: each top-level key once (Hope: a second on: after permissions:), jobs: the last, no block or quoted
    scalar on a top-level key other than name (a name: | before jobs: is fine, its body ends at the next top-level key),
    no quoted scalar left open, and block scalars at job level end at the indent-2 guard-dex key."""
    out, seen = [], []
    for l in prefix.splitlines():
        if l and not l[0].isspace() and not l.startswith("#"):
            k = re.match(r"^([\w-]+):(.*)$", l)
            seen.append(k.group(1) if k else l)
            if k and k.group(1) != "name" and re.match(r"\s*[|>\"']", k.group(2)):
                out.append("voice CI top-level key %r has a block or quoted scalar value" % k.group(1))
    if sorted(seen) != sorted(_TOP_KEYS) or not seen or seen[-1] != "jobs":
        out.append("voice CI top-level keys must be name, on, permissions and jobs, each once, with jobs last, so the guard-dex job is a real job (found %s)" % seen)
    return out


def voice_ci_assert_problems(root):
    """RTE-10 (best-effort): voice CI must run the build-time assertion in EVERY gradle command and then run the verifier
    once, as a plain step with no if: or continue-on-error (and the reviewed on: triggers, pinned by hash), after the last
    gradle step and before the APK is uploaded. The shipped APK's guard classes are checked again in the guard-dex job,
    which runs no PR code (Pluto, round 8).
    This reads the workflow's step structure (not lines) and fails closed on layouts it does not know; it cannot judge
    what other steps or a variable-built command do, or a change GitHub makes outside the file.
    What the required gate shows: the build-time assertion catches drift and the known text tricks. Any code in the voice
    build files runs with full rights and can defeat the assertion and the verifier (for example Jupiter's background
    thread that swaps the generated file after the check), so build-file and workflow changes need a human read. A
    compile*.ok record shows that task's inputs were inspected, not that the build finished. Not reached: CMakeLists.txt,
    lint rules in AARs, the toolchain, and gradle.properties beyond the allow-list. An honest build with the
    configuration cache on fails. See android-voice-research/VOICE_OUTPUT_GUARD.md.
    Pluto, gate 3 round 7, FAULT 2; tightened in round 8 after cases from SHAI, Hope, Jupiter and Muskegon."""
    out = []
    for rel in (ASSERT_INIT, ASSERT_VERIFY):
        if not (root / rel).is_file():
            out.append("%s is missing" % rel)
    wf = root / VOICE_WORKFLOW
    if not wf.is_file():
        return out + ["%s is missing" % VOICE_WORKFLOW]
    text = wf.read_text(encoding="utf-8")
    # Pluto, gate 3 round 8, FAULT 1: the shipped APK's guard classes are checked in a separate job that runs no PR code
    # (tools/gradle/verify_guard_dex.py). It must be the last job and exactly the reviewed text; the rest is read as before.
    at = text.find("\n  # Pluto (Grok Bot), gate 3 round 8, FAULT 1")
    if at < 0 or ("\n" + _GUARD_DEX_JOB_START) not in text[at:]:
        out.append("voice CI has no guard-dex job: the uploaded APK's guard classes must be compared with the canonical build in a separate job")
    else:
        if hashlib.sha256(text[at + 1:].encode("utf-8")).hexdigest() != _GUARD_DEX_JOB_SHA256:
            out.append("voice CI guard-dex job is not the reviewed text (it must be the last job, unchanged)")
        text = text[:at + 1]
        out += _guard_dex_member_problems(text)
    steps, structure = _workflow_steps(text)
    out += ["voice CI: " + p for p in structure]
    if re.search(r"GITHUB_ENV|GITHUB_PATH|BASH_ENV", text):
        out.append("voice CI writes GITHUB_ENV, GITHUB_PATH or BASH_ENV, which can change later steps")
    gradle_at, verify_at, upload_at, materialize_at = [], [], [], []
    for n, s in enumerate(steps):
        label = s["keys"].get("name", "step %d" % (n + 1))
        for bad in ("if", "continue-on-error", "shell"):
            if bad in s["keys"]:
                out.append("voice CI step %r has %s:, so it can be skipped, ignored or run by another shell" % (label, bad))
        for k in s["env"]:
            if k not in _ALLOWED_ENV:
                out.append("voice CI step %r sets env %s (only %s are allowed)" % (label, k, ", ".join(sorted(_ALLOWED_ENV))))
        uses = s["keys"].get("uses")
        if uses is not None:
            if not uses.startswith(_ALLOWED_USES):
                out.append("voice CI step %r uses an action outside the allowed list: %s" % (label, uses))
            elif uses not in _USES_WITH:
                out.append("voice CI step %r uses an action at an unreviewed version: %s" % (label, uses))
            elif s["with"] != _USES_WITH[uses]:
                out.append("voice CI step %r gives %s inputs other than the reviewed ones" % (label, uses.split("@")[0]))
            if "arguments" in s["with"]:
                out.append("voice CI step %r passes Gradle arguments through an action" % label)
            if uses.startswith("actions/upload-artifact@"):
                upload_at.append(n)
        run = s["run"]
        if run is None:
            continue
        if ASSERT_VERIFY in run:
            verify_at.append(n)
            if s["block"] or run.strip() != _VERIFY_RUN:
                out.append("voice CI verifier step must run exactly: %s (found %r)" % (_VERIFY_RUN, run.strip()))
            if s["env"] != _NONCE_ENV:
                out.append("voice CI verifier step env must be exactly SHARED_GUARD_NONCE = run id and attempt")
            extra = set(s["keys"]) - {"name", "env", "run"}
            if extra:
                out.append("voice CI verifier step has extra keys: %s" % ", ".join(sorted(extra)))
            continue
        # Round 8 (Jupiter F1, Pluto F2): no expressions, ANSI-C quoting or globs inside a run value, so the text read
        # here is the text bash runs (gra$'\\x64'le, gra${{ '' }}dle, /opt/*/bin/gr?dle, ${{ matrix.cmd }}).
        if "${{" in run or "$'" in run or '$"' in run:
            out.append("voice CI step %r uses an expression, ANSI-C or locale quoting ($' or $\") inside run" % label)
        bare = re.sub(r"\$\{[^}]*\}", "", re.sub(r"'[^']*'|\"[^\"]*\"", "", run))
        if re.search(r"[*?\[]", bare):
            out.append("voice CI step %r uses a shell glob" % label)
        if re.search(r"\$(?:[@*0-9]|\{[@*0-9])", run):   # Hope, round 10: gra$@dle, $*, ${@}, $1 are empty in a step
            out.append("voice CI step %r uses a positional parameter ($@, $*, $N)" % label)
        # Hope, round 11 note A: other expansions glued into a word (gra${X:-}dle, gra${PWD:0:0}dle, gra${A[@]}dle,
        # $X''dle, $X"dle", $X\dle) run gradle without -I. Only a plain ${NAME}, or the reviewed
        # ${ANDROID_HOME:?...} check, is allowed; a $name may not be followed by a quote, backslash, $ or word character,
        # except the closing quote of "$NAME" or '$NAME'.
        for body in re.findall(r"(?<!\$)\$\{([^}]*)\}", run):
            if not re.fullmatch(r"\w+", body) and body != "ANDROID_HOME:?Android SDK missing on runner":
                out.append("voice CI step %r uses a parameter expansion other than a plain ${NAME}: ${%s}" % (label, body))
                break
        unq = re.sub(r"\"\$\w+\"|'\$\w+'", "", run)
        if any(unq[m.end():m.end() + 1] and unq[m.end()] in "'\"\\$" or unq[m.end():m.end() + 1].isalnum() or unq[m.end():m.end() + 1] == "_"
                   for m in re.finditer(r"(?<!\$)\$\w+", unq)):
            out.append("voice CI step %r glues a $name to a quote, backslash, $ or word character" % label)
        if re.search(r"[{}]", bare):   # Jupiter, round 9 F1: gr{a..a}dle, /usr/{bin,}/gradle
            out.append("voice CI step %r uses brace expansion (an unquoted { outside ${...})" % label)
        # Jupiter, round 9 F1: bash joins backslash-newline with NOTHING (gra\<newline>dle is gradle), so match the run
        # text joined both ways.
        joined = run + "\n" + re.sub(r"\\\s*\n\s*", "", s.get("run_raw") or run)
        norm = re.sub(r"[\"'\\\\]", "", joined)   # gra""dle and gra\\dle are gradle too
        if run.strip() == _MATERIALIZE_RUN:
            materialize_at.append(n)
        elif re.search(r"gradle", norm.replace(ASSERT_INIT, ""), re.I):
            gradle_at.append(n)
            out += _gradle_step_problems(s)   # its argument allow-list refuses any other tools/gradle path
        elif re.search(r"\$(?:\{\w+\}[\w$]|\w+\$)", norm):
            out.append("voice CI step %r glues a variable to other text (G=gra; ${G}dle builds a command)" % label)
        elif "tools/gradle" in norm:
            out.append("voice CI step %r touches tools/gradle outside a gradle step and the verifier" % label)
        elif re.search(r"\x60|\$\(|(?<![\w-])(?:eval|exec)(?![\w-])|(?<![\w-])(?:ba)?sh\s+-c(?![\w-])", run):
            out.append("voice CI step %r runs commands through eval, exec, sh -c or command substitution" % label)
        elif re.search(r"(?<![\w/.-])(?:sh|bash|zsh|dash|python3?|perl|ruby|node|make|source|xargs|env)(?![\w-])|printf\s+-v|(?:^|[\s;&|(])\.{1,2}/", run):
            out.append("voice CI step %r starts another interpreter or a script (sh, python3, make, ./x, printf -v)" % label)
    if len(upload_at) != 1:
        out.append("voice CI must have exactly one upload step (found %d)" % len(upload_at))
    perm = re.search(r"(?ms)^permissions:\n.*?(?=^jobs:)", text)
    if not perm or perm.group(0).strip() != _PERMISSIONS_BLOCK:
        out.append("voice CI top-level permissions: must be exactly %r (Hope: write-all would pass otherwise)" % _PERMISSIONS_BLOCK)
    on = re.search(r"(?ms)^on:\n.*?(?=^permissions:)", text)
    if not on or hashlib.sha256(on.group(0).encode("utf-8")).hexdigest() != _ON_BLOCK_SHA256:
        out.append("voice CI triggers (on:) are not the reviewed ones; a trigger change needs review and a new pin")
    for other in sorted((root / ".github/workflows").glob("*.y*ml")):
        if other.name != pathlib.Path(VOICE_WORKFLOW).name and "android-voice-research" in other.read_text(encoding="utf-8", errors="replace"):
            out.append("another workflow (%s) touches android-voice-research; only the voice workflow may build it" % other.name)
    if not gradle_at:
        out.append("%s runs no gradle command" % VOICE_WORKFLOW)
    if len(verify_at) != 1:
        out.append("voice CI does not run %s exactly once (found %d)" % (ASSERT_VERIFY, len(verify_at)))
    else:
        if gradle_at and max(gradle_at) > verify_at[0]:
            later = [n for n in gradle_at if n > verify_at[0]]
            if not upload_at or any(n < upload_at[0] for n in later):
                out.append("voice CI runs gradle again after the verifier step")
            else:
                for n in later:
                    tasks = [tok for tok in steps[n]["run"].split() if tok.startswith(":app:")]
                    if any("assemble" in tok for tok in tasks) or not tasks:
                        out.append("voice CI runs an assemble task after the reviewed APK is uploaded")
    if len(materialize_at) != 1:
        out.append("voice CI must materialize the pinned init script exactly once (found %d)" % len(materialize_at))
    elif gradle_at and materialize_at[0] > min(gradle_at):
        out.append("voice CI must materialize the pinned init script before the first gradle step")
    if len(verify_at) == 1 and upload_at and min(upload_at) < verify_at[0]:
        out.append("voice CI uploads an artifact before the verifier step")
    return out


# ---- Pluto, gate 3 round 7, L1: a voice build file is a program; any statement can run code at configuration time
# (File.writeText, Runtime.exec, Thread, addShutdownHook, an extra plugin id, a -javaagent in org.gradle.jvmargs). The
# assertion runs in the same JVM and the verifier reads files the script can restore, so the text check narrows where
# such code can enter (it raises the bar; it does not close L1, and build-file changes still need a human read): every identifier in each voice .gradle.kts must be on that file's vocabulary list (the real files' names plus
# common Android DSL names), string templates ($) are refused, plugin ids are fixed, and gradle.properties keys are fixed.
# A real change that needs a new name updates the list in the same reviewed diff (fail closed).
_DSL_EXTRA = frozenset("""true null if else listOf kotlin debug release isDebuggable proguardFiles getDefaultProguardFile
implementation androidTestImplementation debugImplementation platform lint abortOnError warningsAsErrors checkReleaseBuilds
packaging resources excludes buildConfig viewBinding compose testInstrumentationRunner testOptions unitTests
isIncludeAndroidResources isReturnDefaultValues VERSION_1_8 VERSION_11 VERSION_21 jniLibs useLegacyPackaging
isShrinkResources to""".split())
_VOICE_VOCAB = {
    "app/build.gradle.kts": frozenset("""JavaVersion Sync VERSION_17 abiFilters android applicationId applicationIdSuffix arguments
buildDirectory buildFeatures buildTypes cmake compileOptions compileSdk defaultConfig dependencies dependsOn dir
externalNativeBuild false file from getByName getOrElse gradleProperty id in include into isMinifyEnabled java jvmTarget
kotlinOptions layout minSdk named namespace ndk ndkVersion path plugins providers register require setOf shaiAbi
sourceCompatibility sourceSets srcDir syncSharedGuard targetCompatibility targetSdk tasks testImplementation val version
versionCode versionName""".split()) | _DSL_EXTRA,
    "build.gradle.kts": frozenset("apply false id plugins version".split()),
    "settings.gradle.kts": frozenset("""FAIL_ON_PROJECT_REPOS RepositoriesMode dependencyResolutionManagement google gradlePluginPortal
include mavenCentral name pluginManagement repositories repositoriesMode rootProject set""".split()),
    "linux-cli/build.gradle.kts": frozenset("""application applicationName apply dependencies getByName id include jvmToolchain kotlin
mainClass plugins set sourceSets srcDir tasks test testImplementation useJUnit""".split()),
}
_VOICE_PLUGINS = {
    "app/build.gradle.kts": {"com.android.application", "org.jetbrains.kotlin.android"},
    "build.gradle.kts": {"com.android.application", "org.jetbrains.kotlin.android", "org.jetbrains.kotlin.plugin.compose", "org.jetbrains.kotlin.jvm"},
    "settings.gradle.kts": set(),
    "linux-cli/build.gradle.kts": {"org.jetbrains.kotlin.jvm"},
}
_VOICE_PROPERTIES = {"org.gradle.jvmargs", "android.useAndroidX", "kotlin.code.style", "org.gradle.caching"}
_VOICE_PROPERTY_VALUES = {"android.useAndroidX": {"true"}, "kotlin.code.style": {"official"}, "org.gradle.caching": {"true", "false"}}
_JVMARG_OK = re.compile(r"^(?:-Xm[xs]\d+[kmg]?|-Dfile\.encoding=UTF-8|-XX:MaxMetaspaceSize=\d+[kmg]?|-XX:\+HeapDumpOnOutOfMemoryError)$")


def _voice_vocabulary_problems(voice_dir):
    out = []
    lexer = _kotlin_lexer()
    for rel, vocab in sorted(_VOICE_VOCAB.items()):
        p = voice_dir / rel
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8")
        try:
            segs = list(lexer.segments(text))
        except Exception as exc:
            out.append("%s cannot be lexed: %s" % (rel, exc)); continue
        names, code = [], []
        for kind, a, b in segs:
            piece = text[a:b]
            if kind == "code":
                code.append(piece)
                names += re.findall(r"[^\W\d]\w*", piece)
            elif kind == "ident":
                names.append(piece.strip("\x60"))
            elif kind == "string" and "$" in piece:
                out.append("%s: a string template ($) is not allowed in the voice build files" % rel)
            code.append(" ")
        bad = sorted(set(n for n in names if n not in vocab))
        if bad:
            out.append("%s uses names outside the voice build vocabulary: %s" % (rel, ", ".join(bad[:12])))
        ids = re.findall(r"(?<![\w.])id\s*\(\s*\"([^\"]*)\"", text)
        extra = sorted(set(ids) - _VOICE_PLUGINS[rel])
        if extra:
            out.append("%s applies a plugin outside the fixed list: %s" % (rel, ", ".join(extra)))
    # gradle.properties: only the root file, each allowed key once, and an allowed value (round 8: Pluto's deny regex
    # for jvmargs became an allow-list, which also refuses \u escapes and continuations). Jupiter N6.
    for extra in sorted(p.relative_to(voice_dir).as_posix() for p in voice_dir.rglob("gradle.properties")
                        if p.is_file() and not (set(p.relative_to(voice_dir).parts[:-1]) & BUILD_OUTPUT_DIRS)):
        if extra != "gradle.properties":
            out.append("%s: only the root gradle.properties is allowed in the voice build" % extra)
    props = voice_dir / "gradle.properties"
    if props.is_file():
        seen = set()
        for line in props.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "!")):
                continue
            if "\\" in line or not re.match(r"^[\w.-]+=\S[^\\]*$", line):
                out.append("gradle.properties: line is not a plain key=value: %r" % line[:120])
                continue
            key, _, val = line.partition("=")
            if key not in _VOICE_PROPERTIES:
                out.append("gradle.properties: key %s is not allowed in the voice build" % key)
            elif key in seen:
                out.append("gradle.properties: key %s is set twice" % key)
            elif key == "org.gradle.jvmargs":
                bad = [t for t in val.split() if not _JVMARG_OK.match(t)]
                if bad:
                    out.append("gradle.properties: org.gradle.jvmargs has arguments outside the allow-list: %s" % ", ".join(bad))
            elif val.strip() not in _VOICE_PROPERTY_VALUES[key]:
                out.append("gradle.properties: %s=%s is not an allowed value" % (key, val.strip()))
            seen.add(key)
    return out


def voice_wiring_problems(root, voice_dir):
    gradle = voice_dir / "app/build.gradle.kts"
    if not gradle.is_file():
        return ["android-voice-research/app/build.gradle.kts is missing"]
    groovy = sorted(p.relative_to(voice_dir).as_posix() for p in voice_dir.rglob("*.gradle")
                    if p.is_file() and not (set(p.relative_to(voice_dir).parts[:-1]) & BUILD_OUTPUT_DIRS))
    if groovy:  # SHAI gate 3 round 2, finding 1: Groovy scripts are not lexed by the Kotlin rules, so they fail closed
        return ["Groovy Gradle script(s) present, not supported by the checker: %s" % ", ".join(groovy)]
    other = _voice_other_build_file_problems(voice_dir) + _voice_vocabulary_problems(voice_dir)
    if other:  # Pluto, gate 3 round 6, FAULT 2: another build file can replace or undo app/build.gradle.kts
        return other
    try:
        checker = _load_voice_wiring_checker(root)
        found = list(checker.check_gradle(gradle.read_text(encoding="utf-8")))
    except Exception as exc:  # fail closed: an unreadable checker or build file is a problem, never a pass
        return ["wiring checker failed: %s: %s" % (type(exc).__name__, exc)]
    return found + voice_ci_assert_problems(root)   # round 7: and CI must run the build-time assertion (drift check, not a boundary)


def _kotlin_lexer():
    """android-app/tools/kotlin_lexer.py (one strict Kotlin lexer, shared with test_voice_shared_guard.py)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("offline_trust_kotlin_lexer", pathlib.Path(__file__).resolve().parent / "kotlin_lexer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _strip_kotlin_comments(text):
    """Remove // and /* */ comments outside string literals (block comments NEST, as in Kotlin). Raises on text the lexer
    cannot read exactly; callers treat that as a failed check."""
    return _kotlin_lexer().without_comments(text)


def _kotlin_code_only(text):
    """Comments removed and every string and char literal emptied, so only executable Kotlin text remains: a call that
    only appears inside a string (or a comment) does not count. A call inside a string template is not counted either
    (fail closed). SHAI gate 3 review, B3 (Lil Sibling); round 2 finding 1: nested block comments and string templates
    are now lexed by Kotlin's rules (kotlin_lexer.py), so  /* a /* b */ OutputGuard.guard(it) */  and
    "${"OutputGuard.guard(raw)"}"  no longer count. Fix by 水銀 (Grok Bot). Raises on text it cannot read exactly."""
    return _kotlin_lexer().code_only(text)


def reply_gate_calls_guard(voice_dir):
    gate = voice_dir / "app/src/main/java/org/tuuwanasavi/synthshai/ReplyGate.kt"
    if not gate.is_file():
        return False
    try:
        code = _kotlin_code_only(gate.read_text(encoding="utf-8"))
    except Exception:
        return False
    return re.search(r"\bOutputGuard\s*\.\s*guard\s*\(", code) is not None


def rte10_row(root):
    """RTE-10. No voice folder: the old check (no RECORD_AUDIO in android-app source). Voice folder present: the voice app
    keeps no copy of the guard, its build pulls the shared guard in, ReplyGate calls OutputGuard.guard, and android-app has no RECORD_AUDIO."""
    voice_dir = root / "android-voice-research"
    src = root / "android-app" / "app/src/main/java/org/tuuwanasavi/synthshai"
    mic_in_src = any("RECORD_AUDIO" in p.read_text(encoding="utf-8", errors="ignore") for p in src.rglob("*.kt"))
    if not voice_dir.exists():
        return row("RTE-10", "voice", RTE10_SCENARIO, "no RECORD_AUDIO in android-app source (no voice folder on this branch)",
                   f"folder present: False; RECORD_AUDIO in source: {mic_in_src}", not mic_in_src,
                   note="No voice code on this branch. Voice replies and speech are NOT covered by this pack.")
    copies = voice_guard_copies(voice_dir)
    wiring = voice_wiring_problems(root, voice_dir)
    gate_ok = reply_gate_calls_guard(voice_dir)
    ok = not copies and not wiring and gate_ok and not mic_in_src
    actual = ("folder present: True; (1) guard copies in android-voice-research: %s; (2) shared-guard build wiring problems: %s; "
              "(3) ReplyGate.kt calls OutputGuard.guard: %s; (4) RECORD_AUDIO in android-app source: %s") % (
        ", ".join(copies) if copies else "none", "; ".join(wiring) if wiring else "none", gate_ok, mic_in_src)
    return row("RTE-10", "voice", RTE10_SCENARIO,
               "(1) no copy of OutputGuard.kt, VietnameseRules.kt, SynthCodeRegistry.kt or OutputGuardTest.kt under android-voice-research "
               "(Gradle build output excepted); (2) voice build defines syncSharedGuard, includes the three shared files and preBuild depends on it, no other build file "
               "can replace it, each voice build file uses only its vocabulary, plugins and gradle.properties values, and voice CI "
               "runs the build-time assertion, the verifier and the guard-dex job as reviewed; "
               "(3) ReplyGate.kt calls OutputGuard.guard; (4) no RECORD_AUDIO in android-app source",
               actual, ok,
               note="Updated 2026-12-14 (RTE-10 fix, OK'd by Mitch): the voice app is on this stack (PR #118/#136) and uses the one shared guard from android-app.")


def rows():
    out = []

    generate_calls = MAIN.count("LocalEngine.generate(")
    response_uses = len(re.findall(r"\bresponse\b", MAIN))
    guard_calls = MAIN.count("OutputGuard.displayGuarded(response, sourceLabel)")
    out.append(row("RTE-01", "normal-reply + source-reply", "Every model reply reaches the screen only through OutputGuard.displayGuarded",
                   "1 model call, its reply used exactly twice (assigned, then guarded)",
                   f"{generate_calls} LocalEngine.generate call(s); 'response' appears {response_uses}x; {guard_calls} guarded use",
                   generate_calls == 1 and guard_calls == 1 and response_uses == 2,
                   note="Wiring check on MainActivity.kt. The guard checks the model's reply only, not what the user types."))

    assistant_adds = sorted(re.findall(r"ChatLine\((?:vm\.)?nextId\+\+, ([\w.]+), false, (LineOrigin\.SYSTEM|if \(shown\.held\) LineOrigin\.SYSTEM else LineOrigin\.MODEL),", MAIN))
    expected_adds = [("reference", "LineOrigin.SYSTEM"), ("shown.text", "if (shown.held) LineOrigin.SYSTEM else LineOrigin.MODEL")]
    out.append(row("RTE-02", "all routes", "Only two kinds of assistant line can be added: a guarded reply (MODEL, or SYSTEM when held) or a registry reply (SYSTEM)",
                   str(expected_adds), str(assistant_adds), assistant_adds == expected_adds,
                   note="Updated 2026-12-13: every chat line now carries an origin."))

    dynamic = sorted({r for r in status_rhs() if not re.fullmatch(r'"[^"$]*"', r)})
    unknown = [r for r in dynamic if r not in KNOWN_DYNAMIC_STATUS]
    exception_text = [r for r in dynamic if "e.localizedMessage" in r or "e.message" in r]
    out.append(row("RTE-03", "error-messages", "No status line can show model output; only fixed text or the five known dynamic cases",
                   "no unknown dynamic status assignments", f"{len(unknown)} unknown: {unknown}" if unknown else "none unknown", not unknown,
                   note="Native engine and storage errors are fixed strings in chat.cpp and VerifiedModelStore.kt."))
    report = (SRC / "ErrorReport.kt").read_text(encoding="utf-8")
    raw_text_in_report = re.search(r"UserError\([^)]*e\.(?:message|localizedMessage)", report) is not None
    fixed = not exception_text and "showError(" in MAIN and not raw_text_in_report and "android.util.Log" in MAIN
    out.append(row("RTE-04", "error-messages", "The status line never shows raw exception text: fixed message + local error code, detail in the local log only",
                   "fixed text + code", "fixed text + code (ErrorReport.kt)" if fixed else f"raw exception text shown: {exception_text}", fixed, "no",
                   "Fixed 2026-12-13 round 2 (was a gap). Codes such as ERR-MODEL-LOAD-01; detail goes to logcat on the phone only."))

    restore_region = MAIN[MAIN.index("val restored"):MAIN.index("var nextId")]
    trust = (SRC / "ChatTrust.kt").read_text(encoding="utf-8")
    guarded_restore = "ChatTrust.restore(" in restore_region and "OutputGuard.displayGuarded(" in trust
    out.append(row("RTE-05", "history-restore", "Chat history restored at start-up is checked by OutputGuard again",
                   "guarded", "guarded (ChatTrust.restore re-runs OutputGuard; unlabelled lines are UNVERIFIED)" if guarded_restore else "NOT guarded: restored text is shown exactly as saved", guarded_restore, "no",
                   "Fixed 2026-12-13 (was a gap)."))
    styled_by_origin = "when (line.origin)" in MAIN and "ChatTrust.SYSTEM_LABEL" in MAIN and not re.search(r"line\.content\.(startsWith|contains)", MAIN)
    out.append(row("RTE-14", "all routes", "The screen styles system notices by line origin, never by the text (model text cannot pose as a notice)",
                   "styled by origin", "styled by origin" if styled_by_origin else "styled by text or not at all", styled_by_origin,
                   note="Added 2026-12-13. Model text that imitates a notice is also held (IMPERSONATION)."))
    text_trust = "isGuardNotice" in trust
    both = ('event == "R" && asked != null && SynthCodeRegistry.respond(asked) == line.content' in trust
            and "OutputGuard.noticeFor(parts[0], parts[1]) == line.content" in trust and "?.takeIf { it.size == lines.size }" in trust)
    out.append(row("RTE-16", "history-restore", "A restored line is SYSTEM only when a real saved app event AND the exact text that event produces agree; text alone or an event alone never",
                   "event and text must agree", "event and text must agree" if (both and not text_trust) else "SYSTEM can come from text or event alone", both and not text_trust,
                   note="Round 2 added event-only provenance; round 3 also requires the saved text to match and the origin list length to match exactly. Unconfirmed held replies show the HIDDEN notice; the original is kept."))
    gated = "ErrorReport.logLine(error, e, BuildConfig.DEBUG)" in MAIN and "buildConfig = true" in (ROOT / "android-app" / "app" / "build.gradle.kts").read_text(encoding="utf-8")
    log_calls = sum(len(re.findall(r"android\.util\.Log\.", p.read_text(encoding="utf-8"))) for p in SRC.glob("*.kt"))
    out.append(row("RTE-17", "error-messages", "Logcat gets only an error code and exception class (debug builds also the cause's class); no exception message in any build; no app log file",
                   "gated, 1 log call", f"gated={gated}; logcat calls={log_calls}", gated and log_calls == 1,
                   note="Round 4: SHAI showed the round-3 debug scrubber leaked a password and most of a recovery phrase, so no exception message is logged at all now."))
    report_src = (SRC / "ErrorReport.kt").read_text(encoding="utf-8")
    reads_message = re.search(r"\.(?:message|localizedMessage|stackTrace)\b", report_src) is not None
    out.append(row("RTE-18", "error-messages", "ErrorReport never reads an exception's message or stack trace (no secret can reach the log)",
                   "never read", "never read" if not reads_message else "message read", not reads_message,
                   note="Added in round 4 after SHAI's MANGOCEDARVALUE leak report."))
    saved_origins = MAIN.count('putString("chat_origins"') == 1 and 'remove("chat_origins")' in MAIN
    out.append(row("RTE-15", "history-restore", "Line origins are saved next to the chat and cleared with it",
                   "saved and cleared", "saved and cleared" if saved_origins else "missing", saved_origins, note="Added 2026-12-13."))

    gated = re.search(r"if \(!sourceMode\) \{\s*val reference = SynthCodeRegistry\.respond\(typed\)", MAIN) is not None
    out.append(row("RTE-06", "registry-input", "Code lookups run only in normal chat mode, never in source-reader mode",
                   "registry call is inside if (!sourceMode)", "yes" if gated else "no", gated))

    hint_main = re.search(r'private const val noModelHint = "([^"]+)"', MAIN)
    hint_emu = re.search(r'NO_MODEL_HINT = "([^"]+)"', EMULATOR)
    same = bool(hint_main and hint_emu and hint_main.group(1) == hint_emu.group(1))
    out.append(row("RTE-07", "no-model", "The no-model hint in the app and in the emulator test are the same text",
                   "identical", "identical" if same else "different", same))

    shown_when = re.search(r"if \(!ready && !sourceMode\) Text\(\s*noModelHint", MAIN) is not None
    out.append(row("RTE-08", "no-model", "The hint shows only with no model and not in source mode", "condition !ready && !sourceMode",
                   "present" if shown_when else "missing", shown_when))

    perms = re.findall(r'uses-permission[^>]*android:name="([^"]+)"', MANIFEST)
    out.append(row("RTE-09", "all routes", "The app asks for no permissions at all (no network, microphone or camera)",
                   "no uses-permission entries", str(perms) if perms else "none", not perms))

    out.append(rte10_row(ROOT))

    old_engine = "OfflineReplies" in MAIN
    out.append(row("RTE-11", "scripted-engine", "The old scripted OfflineReplies engine is not on any app route", "not referenced by MainActivity",
                   "referenced" if old_engine else "not referenced", not old_engine, note="It is still used by the Linux CLI only."))

    # Connection-making APIs and analytics SDK names. (auth/AndroidPkcePreflight.kt imports java.net.URI only to parse
    # strings; it opens no connection.) OutputGuard.kt names network words on purpose as deny rules, so it is skipped.
    net_words = ["HttpURLConnection", "openConnection", "Socket(", "okhttp", "retrofit", "ktor", "firebase", "analytics", "crashlytics", "WebView"]
    hits = sorted({w for p in SRC.rglob("*.kt") if p.name != "OutputGuard.kt" for w in net_words if w in p.read_text(encoding="utf-8", errors="ignore")})
    out.append(row("RTE-12", "all routes", "No network, analytics or web-view code in app source (supports a 'no telemetry' privacy claim)",
                   "none found", f"found: {hits}" if hits else "none found", not hits,
                   note="Source search only. It does not inspect the native llama code or third-party binaries; the manifest has no INTERNET permission (RTE-09)."))

    # RTE-19 (G1, Claude on PR #190): every voice model-reply display, save and speak path goes through ReplyGate.decide.
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("guard_routing_check", pathlib.Path(__file__).resolve().parent / "guard_routing_check.py")
        routing = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(routing)
        route_problems = routing.routing_problems(ROOT)
    except Exception as exc:
        route_problems = ["routing check could not run: %s: %s" % (type(exc).__name__, exc)]
    out.append(row("RTE-19", "voice-reply", "Every voice model-reply display, save and speak path goes through ReplyGate.decide",
                   "3 assigned ReplyGate.decide calls in voice MainActivity, each result checked; GuardedSpeaker re-checks; sinks fed by the gate",
                   "routing problems: none" if not route_problems else "; ".join(route_problems),
                   not route_problems,
                   note="Added 2026-12-25 for Claude's PR #190 finding. Reads Kotlin through android-app/tools/kotlin_lexer.py, so comments and strings cannot fake a call. Pins the call-site counts."))

    backup_off = 'android:allowBackup="false"' in MANIFEST
    out.append(row("RTE-13", "history-restore", "Cloud/device backup of chat history is switched off", 'android:allowBackup="false"',
                   "off" if backup_off else "on", backup_off))
    return out


if __name__ == "__main__":
    failed = False
    for r in rows():
        print(r["id"], r["result"], r["known_gap"], r["actual"][:120])
        # A known gap is documented as FAIL today. Any other FAIL is a real failure (Jupiter: this used to exit 0).
        if r["result"] == "FAIL" and r["known_gap"] != "yes":
            failed = True
    sys.exit(1 if failed else 0)
