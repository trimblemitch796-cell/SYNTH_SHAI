# Privacy Policy (DRAFT, not yet published)

Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.

**This is a draft for Mitch to review. It is not legal advice. Do not publish it until the bracketed parts are filled in and Mitch has checked every sentence is still true for the release build.**

App: SYNTH_SHAI Android ([final app name])
Publisher: [Mitch's legal name or trading name]
Contact: [support email]
Effective date: [date]

## The short version

- The app works entirely on your phone.
- We do not collect, send, sell or share any of your data.
- The app asks for no permissions and has no internet access.

## What the app keeps on your phone

The app stores these things in its private storage on your device only:
- Your current chat and a draft of what you are typing, so the chat is still there when you reopen the app.
- A copy of the AI model file you choose to import (a Qwen2.5-0.5B-Instruct GGUF file), and a saved reference to the file you picked.

You can delete the chat with the "Clear chat" button in the app. Uninstalling the app removes everything it stored. The app does not use Android cloud backup.

## What we do not do

- We do not collect your messages, name, email, location, contacts, photos, microphone, or device identifiers.
- We do not use advertising, analytics or crash-reporting tools.
- The app does not connect to the internet. It does not request the internet permission.

## The AI model

The app runs an open-source AI model (Qwen2.5-0.5B-Instruct, Apache License 2.0) on your device. Your messages are processed on your phone and are not sent to us or to anyone else. The model can be wrong. A built-in filter holds some unsafe or risky replies, but it does not catch everything. Do not rely on answers for medical, legal, financial or safety decisions.

## Children

[Decide the target age group after the content rating. If the app is not designed for children, say so here.]

## Changes

If the app ever changes how it handles data, for example by adding online features or a Report button that sends text to us, this policy will be updated before that version is released.

## Contact

[support email]

---
Notes for Mitch (delete before publishing):
- Every claim above was checked against the source on this branch: no permissions in AndroidManifest.xml, allowBackup=false, no network/analytics code in the Kotlin source, no socket/HTTP use in the app's C++ files, LLAMA_CURL OFF. Details: docs/SALE_READINESS_GAP_REPORT.md section 7.
- If you add a Report button that sends anything off the phone, the "no internet" and "we do not collect" sentences become false. Change them first.
