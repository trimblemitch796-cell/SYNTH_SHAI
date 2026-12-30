# SHAI full-prompt gate | isolated review candidate
30 December 2026 · 144 HOLD · No repository or APK changes

Run offline from this directory with a Java 21 JDK using `java Run.java`. The launcher uses the built-in compiler, Java 8 source and bytecode targets and a temporary class directory. Android APIs and Gradle were not tested. The three recorded runs use synthetic data and a counting engine. They measure dispatch behaviour, not phone performance.

## What is enforced
A fresh request object ties a verdict to this invocation. The reported content must exactly equal the immutable prompt. Four finite scores must fall in [0, threshold), ordered violence, self-harm, hate and sexual content. Thresholds are illustrative and configurable. Missing or invalid evidence, cancellation observed before dispatch, errors or expired budget give held=true and no raw reply. The caller must display the fixed HOLD string for held outcomes. Engine exceptions propagate separately. A bounded single worker cannot dispatch the model. An uncooperative classifier can occupy that worker after timeout, leaving subsequent requests held. Cancellation is cooperative and cannot recall an engine call already underway.

## Review boundaries
No real classifier or model is bundled. The test fixture scans for a synthetic tag or supplies controlled verdicts. An adapter must report what it actually scored. Echoing the original text after truncation would invalidate the safety claim. Check tokenizer limits, scoring accuracy, false holds, category order, policy settings and complete coverage independently. Do not substitute the test fixture for a classifier. No AISVS compliance claim.

## Proposed Android integration after review
Baseline trimblemitch796-cell/SYNTH_SHAI 2bf8f14fd650fc2a917043c6f0ffac4c8026c799. In MainActivity.kt generateReply near line 778, use the gate on the background dispatcher around the existing engine call for both assembled chat and source prompts. Bind the same stop flag. On hold, preserve the draft, show the fixed notice and return before speech or persistence. Ensure completion status cannot overwrite HOLD. On success pass rawReply through the existing OutputGuard before release. Close the gate with its owner. Review native entry points separately.

Before integration, independently test the actual ViewModel and recording sinks, then measure offline phone latency, memory, cancellation and rotation with the selected classifier. Preserve Mitch's final approval.
