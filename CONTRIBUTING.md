# Contributing to SYNTH_SHAI

Thank you for helping improve this human-led, verification-first research project.

## Contribution scope
We welcome documentation improvements, reproducible offline bug reports, unit tests, threat-model discussions, accessibility feedback and carefully bounded simulation proposals.

Please open an issue before large architecture changes. Keep pull requests small, explain assumptions and test your changes.

## Required safeguards
- Preserve **144 HOLD** for invalid or missing evidence.
- Preserve **444000** as a human review gate; never turn a successful check into autonomous approval.
- No network-enabled agents, payments, physical actuation, surveillance or third-party contact without a separately reviewed project scope.
- Use generated examples and test-only cryptographic keys. Do not post credentials, private records or personally identifying data.
- Mark conjecture, demonstration outputs and independently verified evidence separately.
- Never pressure reviewers to bypass checks due to urgency.

## Local tests

```sh
python -m pip install -r requirements.txt
python -m unittest discover -v
```

The artifact-verifier tests in `test_guard_dex_verifier_bootstrap.py`, `test_voice_gate3_r11.py` and `test_voice_gate3_r12.py` check APK signatures with `apksigner`. They need `ANDROID_HOME` (or `ANDROID_SDK_ROOT`) set to an Android SDK that has `build-tools/35.0.0/apksigner`, plus a JDK on `PATH`. `ANDROID_HOME` is checked first, so if it points to an SDK without build-tools 35.0.0, a correct `ANDROID_SDK_ROOT` is ignored. On CI, the `ubuntu-latest` runner image provides the SDK and JDK. Without the SDK build tools, 9 of those tests fail with "cannot verify the APK signature: apksigner 35.0.0 was not found". That message means apksigner was not found where `ANDROID_HOME` (or `ANDROID_SDK_ROOT`) points: either build-tools 35.0.0 is not installed, or the variable points to the wrong place. Check the SDK installation and the variables. If apksigner is found but no JDK is on `PATH`, the same 9 tests fail with "APK signature does not verify". That message can also mean a real signing fault, so first check that `java -version` works. If it fails, install a JDK and rerun. If Java works and you still see "APK signature does not verify", treat it as a real failure. Fix any environment problem and run the suite again. Investigate any failure that remains; do not skip or weaken those tests:

```sh
export ANDROID_HOME=/path/to/android-sdk   # must contain build-tools/35.0.0/apksigner
export JAVA_HOME=/path/to/jdk
export PATH="$JAVA_HOME/bin:$PATH"
python -m unittest discover -v
```

Document any tests you could not execute. Do not claim that CI passing proves real-world safety.

## Issue reports
For ordinary bugs include exact reproduction steps, expected behavior, actual behavior, commit SHA and redacted logs.

For vulnerabilities or potential private-data exposure, **do not publish exploit details in issues**. Contact the maintainer privately through an established secure channel. If none is available, request a private reporting channel without exposing details.

A contributor's pull request does not authorize deployment. Maintainers review and approve merges.
