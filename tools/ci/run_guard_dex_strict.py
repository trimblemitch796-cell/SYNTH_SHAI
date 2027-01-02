"""Run the guard-dex test modules in strict mode and require a clean, complete run.

Used by .github/workflows/verification.yml with SHAI_REQUIRE_GUARD_DEX_TOOLS=1. Plain
"python -m unittest" exits 0 when tests are skipped, so this runner fails unless:
- no test was skipped, and no test failed or errored (result.wasSuccessful());
- no test was expected to fail or unexpectedly succeeded;
- exactly EXPECTED_TESTS tests ran, so a module that silently stops being collected is caught.

EXPECTED_TESTS is the exact count on 66bde9f + 0012e (314). Adding or removing a guard-dex test
means updating it in the same reviewed change.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import unittest

# Running this file puts tools/ci, not the repository root, first on sys.path.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

# REVIEWED CONSTANTS. MODULES is the exact, pinned list of guard-dex test modules, and
# EXPECTED_TESTS is the exact number of tests in them. Any change to either one must be called
# out explicitly in the pull request and reviewed, especially dropping a module or lowering the
# count. The CI workflow repeats both values in its command line so the reviewer sees both copies.
MODULES = (
    "test_guard_routing_bootstrap",
    "test_guard_dex_require_tools",
    "test_guard_dex_verifier_bootstrap",
    "test_guard_routing_and_baseline",
)
EXPECTED_TESTS = 314
PINNED_JAVA = "/workspace/qwen_guard/tools/jdk/bin/java"


def module_test_ids(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from module_test_ids(item)
        else:
            yield item.id()


def main():
    # CI passes the expected test count followed by the exact module names. With no arguments the
    # runner uses the constants above. These checks catch accidental drift; a pull request can edit
    # both this file and the workflow, so only review can enforce them.
    if len(sys.argv) > 1:
        expected = [str(EXPECTED_TESTS), *MODULES]
        if sys.argv[1:] != expected:
            print("GUARD-DEX STRICT FAIL: workflow expects %r, runner is configured for %r"
                  % (sys.argv[1:], expected))
            return 1
    pinned_java_home = "/workspace/qwen_guard/tools/jdk"
    if os.environ.get("JAVA_HOME") != pinned_java_home:
        print("GUARD-DEX STRICT FAIL: JAVA_HOME is %r, expected %r"
              % (os.environ.get("JAVA_HOME"), pinned_java_home))
        return 1
    if os.environ.get("PATH", "").split(os.pathsep)[0] != pinned_java_home + "/bin":
        print("GUARD-DEX STRICT FAIL: expected %s/bin first on PATH" % pinned_java_home)
        return 1
    # JAVACMD and the JVM option variables must be absent, even if set to an empty string. The
    # option variables would otherwise change how the pinned JVM runs. Record which are present,
    # then remove them so no child process can inherit them, and refuse if any was present.
    # JAVA_OPTS is passed straight to java by the kotlinc launcher, and KOTLIN_RUNNER, KOTLIN_COMPILER
    # and KOTLIN_TOOL change what that launcher runs.
    java_env_vars = ("JAVACMD", "JDK_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JAVA_OPTS",
                     "KOTLIN_RUNNER", "KOTLIN_COMPILER", "KOTLIN_TOOL")
    present_java_env = [name for name in java_env_vars if name in os.environ]
    for name in java_env_vars:
        os.environ.pop(name, None)
    if present_java_env:
        print("GUARD-DEX STRICT FAIL: %s must be unset (present, even if empty); refusing"
              % ", ".join(present_java_env))
        return 1
    # The pinned java itself must exist and be executable, and the java that PATH resolves must be
    # that same file. Otherwise a missing or non-executable pinned java would let PATH fall through
    # to another java, and the version check below runs the pinned file by absolute path.
    # The pinned JDK directory must be the real directory at that path, not a symlink (and no
    # parent component may be a symlink either), so it cannot be swapped for another JDK.
    if os.path.islink(pinned_java_home) or os.path.realpath(pinned_java_home) != pinned_java_home:
        print("GUARD-DEX STRICT FAIL: pinned JDK %s is a symlink or does not resolve to itself"
              % pinned_java_home)
        return 1
    pinned_java = PINNED_JAVA
    # The pinned java must be the literal path: a symlinked java, bin directory or JDK directory
    # resolves somewhere else and is refused.
    if os.path.realpath(pinned_java) != pinned_java:
        print("GUARD-DEX STRICT FAIL: pinned java %s is a symlink or resolves through one (realpath %s)"
              % (pinned_java, os.path.realpath(pinned_java)))
        return 1
    if not os.path.isfile(pinned_java) or not os.access(pinned_java, os.X_OK):
        print("GUARD-DEX STRICT FAIL: pinned java %s is missing, not a regular file, or not executable"
              % pinned_java)
        return 1
    found_java = shutil.which("java")
    if found_java is None or os.path.realpath(found_java) != os.path.realpath(pinned_java):
        print("GUARD-DEX STRICT FAIL: java on PATH resolves to %r, expected the pinned %s"
              % (found_java, pinned_java))
        return 1
    expected_java = "OpenJDK Runtime Environment Temurin-17.0.21.1+2 (build 17.0.21.1+2)"
    try:
        version = subprocess.run([pinned_java, "-version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        print("GUARD-DEX STRICT FAIL: cannot run java -version: %s" % exc)
        return 1
    if expected_java not in version.splitlines():
        print("GUARD-DEX STRICT FAIL: unexpected Java version; expected 17.0.21.1+2:\n%s" % version)
        return 1
    suite = unittest.TestSuite()
    for module in MODULES:
        loaded = unittest.defaultTestLoader.loadTestsFromName(module)
        ids = list(module_test_ids(loaded))
        if not ids or not all(i.startswith(module + ".") for i in ids):
            print("GUARD-DEX STRICT FAIL: module %s did not load its tests: %r" % (module, ids))
            return 1
        suite.addTests(loaded)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    problems = []
    if result.skipped:
        problems.append("%d skipped: %s" % (len(result.skipped), "; ".join(
            "%s (%s)" % (test.id(), reason) for test, reason in result.skipped)))
    if not result.wasSuccessful():
        problems.append("failures=%d errors=%d" % (len(result.failures), len(result.errors)))
    if result.expectedFailures or result.unexpectedSuccesses:
        problems.append("expected failures=%d unexpected successes=%d" % (
            len(result.expectedFailures), len(result.unexpectedSuccesses)))
    if result.testsRun != EXPECTED_TESTS:
        problems.append("ran %d tests, expected exactly %d" % (result.testsRun, EXPECTED_TESTS))
    if problems:
        print("GUARD-DEX STRICT FAIL: " + " | ".join(problems))
        return 1
    print("GUARD-DEX STRICT OK: %d tests, 0 skipped" % result.testsRun)
    return 0


if __name__ == "__main__":
    sys.exit(main())
