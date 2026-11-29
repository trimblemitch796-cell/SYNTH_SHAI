# 0.3.9 reviewed corrections and prompt inspection

The 0.3.7 chat code saved up to twenty exchanges while sending Qwen only the last two exchanges plus the current message. A correction could remain visible in restored chat after leaving the model's recent context. This does not explain every immediate factual mistake: the current correction was included in that input path.

## Repair scope

- Keep app-local reviewed facts independently of ordinary chat history. Saving chat or clearing chat must not silently create or remove a reviewed fact. Facts remain editable and removable through their own controls.
- Include at most two relevant reviewed records selected by bounded lexical matching. The current message and a small recent history remain in the prompt; older reviewed facts can be supplied without replaying the whole transcript. Matching is limited and may miss differently worded questions.
- Provide local prompt inspection so the user can see the exact constructed input passed to the model. This is diagnostic text on the phone, not network logging or external upload.
- Preserve native inference, the existing 928-token input/1,024-token context limits, model verification, stop handling and bounded continuation. An oversized prompt still produces an explicit error rather than silently discarding evidence.
- This is persisted input context, not a training operation or a change to model weights. Supplying a reviewed correction does not guarantee that Qwen will use it correctly. Real-model checks remain necessary for semantic accuracy.

## Installation identity and data

This candidate is **SHAI 0.3.9 Corrections**, version `0.3.9-corrections`, versionCode `15`, package `org.tuuwanasavi.synthshai.localchat.corrections039`.

It installs alongside the earlier SHAI application. Its separate package does not share the previous application's private chat, preferences or model copy. Keep the earlier app installed so those records remain available. This build does not attempt an in-place update because compatibility with the earlier APK's signing key has not been established.

Select the existing Qwen2.5-0.5B-Instruct Q4_K_M GGUF from Downloads again; there is no need to download it again if the verified file is still present. Android will grant this app access to that selection and SHAI will create its own verified private model copy. Allow approximately another 491,400,032 bytes for that copy, plus app and temporary storage. An existing download and the earlier app's private copy may also occupy storage.

The app remains offline, with no Internet, microphone or camera permission. 144 HOLD remains the research status label. Installation on a physical phone and independent output safety are not established by a successful build.

## Build evidence

The existing Android PR workflow runs JVM tests, native diagnostic sanitizer checks, ARM64 APK assembly and effective native optimization validation. Before upload it verifies packaged identity, minimum SDK, launcher name, permission exclusions, ARM64 libraries and APK signature validity.

The artifact includes `BUILD_INFO.txt`, `SHA256SUMS.txt`, `APK_BADGING.txt`, `APK_SIGNATURE.txt`, `APK_NATIVE_LIBRARIES.txt` and native compile commands. A valid debug signature does not prove compatibility with any earlier installed APK. The source SHA recorded by PR CI is GitHub's tested merge commit; compare it with the specific workflow run and PR head/base.

## Phone acceptance checks

1. Review and save the cosmic-ray correction, then inspect the next prompt and confirm the reviewed text is present.
2. Ask the original question and record the generated answer separately from the stored fact. A correct generated answer is a model test result, not established by the presence of the fact alone.
3. Continue beyond two exchanges, clear ordinary chat, and restart the app. Confirm the saved correction remains and is included when the topic matches again.
4. Edit or remove the correction and confirm the next prompt reflects that change. An old prompt display may remain historical evidence and must not be mistaken for the next request.
5. Check a differently worded question, an unrelated question and prior incorrect conversation. Record matching failures and any contradiction rather than treating one correct reply as a universal fix.

This document describes the candidate's scope and acceptance checks. Build, unit-test, installation and physical-model results must be reported separately. No automatic merge or deployment is requested by this patch.
