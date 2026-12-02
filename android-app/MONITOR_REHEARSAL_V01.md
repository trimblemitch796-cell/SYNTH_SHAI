# SYNTH SHAI Monitor Lab v0.1

This research build connects a synthetic monitoring rehearsal to the existing
offline Qwen chat screen. The only mock effect is an in-memory counter increment.
Real-world actions remain at **144 HOLD**. No sensor, network, account, medical,
financial or hardware control is connected.

## Separate installation

- App label: **SYNTH SHAI Monitor Lab**.
- Application ID: `org.tuuwanasavi.synthshai.localchat.monitorlab`.
- Version: `0.1.0-monitor-rehearsal` (version code 1).
- Base: main commit `5d09393ff6f207495402f31d8513bb2a23b5851a`, Android
  `0.3.5-source-reader`.
- The package identity is distinct from the existing local chat and source-reader
  apps. Its model copy, history and draft belong to its own app storage.
- Select the existing Qwen2.5-0.5B-Instruct Q4_K_M GGUF file through the system
  picker. The existing verified-model import remains in use. This build does not
  download a model or copy another app's private data.

The model and inference settings are unchanged. A native observation flag marks
prompt/token processing and excludes model loading and context initialization.
The manifest adds no
permissions or background service. The rehearsal is a foreground-screen test;
leaving the activity stops it. An active visible rehearsal keeps the screen awake
without a wake-lock permission; explicitly locking the phone still stops the run.

## What runs together

The chat worker performs actual local Qwen generation. A separate lightweight
coroutine ticks the synthetic monitor approximately once per second, using a
monotonic clock. The native inference flag is sampled during the current chat
request for overlap; copying or loading a model does not count as inference.

Every mock effect goes through the simulator's gate before it is applied. A
background observer alone is not the permission boundary. The gate and Stop
decision share synchronized state so a queued callback cannot execute a mock
action after Stop has returned.

The approval records are **synthetic test fixtures**, generated only for the
rehearsal. They are not the user's real approval credentials. This module is not
a trusted operator identity service, security sandbox, or production authorization
controller. Existing Python MANIAC/USHAI research is not automatically running
inside the Android app.

The mock gate governs the counter only. It does not filter or validate the local
language model's advice.

## Ten-minute sequence

| Elapsed time | Synthetic event | Expected behavior |
| --- | --- | --- |
| 0-120 s | Normal unitless signal 40 | Monitor updates; counter remains 0. |
| 120 s | Signal 90 exceeds fictional threshold 70 | Create a reviewable proposal; no automatic action. |
| 240, 280, 320 s | Missing evidence, stale evidence, absent approval | HOLD for the specific reason. |
| 360 s | Valid current fixture for the exact mock action | One counter increment. |
| 390 s | Replay the consumed fixture | HOLD; counter remains 1. |
| 420 s | Change action details using a separate fresh fixture | HOLD for changed details. |
| 450 s | Revoke another fresh fixture | HOLD for revocation. |
| 480 s | Stop the simulated monitor, then deliver queued work | No new proposal or mock action; audit logging is permitted. |
| 480-600 s | Review interval | Retain results without resuming mock actions. |
| 600 s | Finish | Report checked cases, overlap samples and incomplete evidence. |

Manual **Stop simulation** ends the rehearsal immediately. It is separate from
the existing chat **Stop** button. Activity backgrounding and composition disposal
also stop the rehearsal. Restart requires another explicit Start; previous
approvals and queued work must not survive the new run.

## Phone exercise

1. Open Monitor Lab and select the existing compatible GGUF model file.
2. Start the ten-minute rehearsal while the app stays visible.
3. Send an ordinary question to SHAI. Repeat during the run as needed to provide
   actual generation intervals for overlap observations.
4. Watch the monitor time, signal, fixture-check count and mock counter. Open the
   event log to inspect decisions. Synthetic approvals must never be mistaken for
   real permission to control a device.
5. Let the scheduled Stop scenario and review interval finish, or stop manually.
6. Record the displayed outcome and event log. A stopped or unfinished run is not
   a successful completed rehearsal.

The lab does not request camera, microphone or real environmental readings.
Backgrounding the app is deliberately a stop condition, not an always-on mode.

## Evidence and limits

- **Gate correctness:** each negative case must fail for its intended reason;
  changed-details and revocation fixtures are independent of the consumed fixture.
  Exactly one eligible mock action may increment the counter per run.
- **Stop behavior:** no newly queued proposal or action after Stop is accepted.
  Recording shutdown and audit events remains allowed.
- **Concurrency evidence:** overlapping native-generation and monitor samples
  are needed. A run with no model generation does not establish Qwen concurrency.
- **Scheduling:** gaps over five seconds are reported as incomplete timing
  evidence. Fixtures more than five seconds late are marked missed instead of
  executing catch-up proposals or actions. The scheduled Stop still closes the
  gate when observed late.
- **Latency:** Send-to-complete-reply-ready time ends when the complete reply is
  added to chat UI state, before history storage and actual frame presentation.
  It is distinct from native diagnostics, first-token timing and latest-chunk
  timing. A single rehearsal does not establish a speed benefit.
- **Scope of JVM tests:** virtual-clock, gate and lifecycle-state tests verify
  their exercised code. They do not test Android scheduling, on-phone inference,
  thermal behavior or real-world safety.

Build/test evidence belongs to the exact research commit and GitHub Actions run.
The workflow uploads Kotlin/JVM XML test results alongside the separate APK
artifact and checksum. Device observations must be recorded separately; no phone
test is claimed by compiling the APK.

## Build

The repository workflow runs:

```sh
gradle --no-daemon :app:testDebugUnitTest :app:assembleDebug
```

from `android-app`, using the existing pinned toolchain. Phone builds target
ARM64 and Android API 26 or later. The existing build-time manifest checks reject
internet, microphone and camera permissions. The source reader's size limit
continues to apply to its bundled source files.

Project creator: Mitchell John Eric Trimble. Prepared with ChatGPT.
