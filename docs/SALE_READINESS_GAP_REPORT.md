# Sale-readiness gap report (Google Play)

Designed by SHAI and Mitch; written and tested by Lil Sibling (Grok Bot) for Mitch.

Date: 13 Dec 2026 (AEST). Branch: test/offline-trust-pack-20261213 (local only). Docs only: no code, no key, no account was created, nothing was bought.

**How to read this.** Facts with a link were read from that page on 13 Dec 2026. Anything marked **GUESS** is my best understanding and is *not* confirmed by a page I read. Google changes these rules often: re-check before you act. This is not legal or tax advice.

## 0. The short version for Mitch

Today the app is a good **offline research prototype**. It is not yet a product you can sell. The gaps are mostly paperwork and packaging, plus one honest product question: the app needs a 491 MB model that the user has to find and import themselves.

## 1. Top 5 blockers (plain words)

1. **The app aims at an old Android version.** The app says target 35. Google now says new apps must aim at Android 16 (API 36). Fix: raise the number, then re-test everything. (https://support.google.com/googleplay/android-developer/answer/11926878)
2. **The app's name-tag (package name) is a test name.** It is currently org.tuuwanasavi.synthshai.localchat.sourcereader. On Google Play the package name can never be changed after you publish, so choose the final one first. Also there is no release signing set up yet.
3. **The "getting started" experience is too hard for a buyer.** The app does nothing useful until the user downloads a 491,400,032-byte model file and imports it. Most buyers will not do that. Fix: either ship the model inside the app download (allowed by size rules, see section 9), or add a clear in-app guide.
4. **Google has rules for apps that make text with AI.** They must have a way for the user to report bad output from inside the app. This app has no Report button yet. (https://support.google.com/googleplay/android-developer/answer/13985936) Also the guard has known gaps (docs/OFFLINE_TRUST_TEST_PACK.md), so the store listing must not say "every reply is checked".
5. **Account hurdles for a new personal developer account:** a one-time fee, identity checks, and a closed test with at least 12 testers for at least 14 days before you can go public. (https://support.google.com/googleplay/android-developer/answer/6112435, https://support.google.com/googleplay/android-developer/answer/14151465) A paid app also needs a payments profile. (https://support.google.com/googleplay/android-developer/answer/7161426)

## 2. Developer account and fee

- Fee: **US$25, one time**. Google does not accept prepaid cards. Google may ask for a government ID and a credit card in your legal name; if those are invalid the fee is not refunded. (https://support.google.com/googleplay/android-developer/answer/6112435)
- Account types: personal or organisation. (https://support.google.com/googleplay/android-developer/answer/6112435)
- **Personal accounts created after 13 Nov 2023 must run a closed test with at least 12 testers opted in continuously for at least 14 days**, then apply for production access. (https://support.google.com/googleplay/android-developer/answer/14151465)
- I did not sign up and paid nothing. Per house rules, Mitch must do identity and payment steps himself.

## 3. Package name (applicationId)

- Now: org.tuuwanasavi.synthshai plus suffix .localchat.sourcereader (read from android-app/app/build.gradle.kts). That is a research id.
- You enter the package name when you create the app in Play Console. (https://support.google.com/googleplay/android-developer/answer/9859152) My understanding is that it cannot be changed once the app is published (**GUESS: widely stated, not re-verified this run**), so decide it before the first upload.
- A release id should be a name you own, in reverse-domain style, with no "debug", "test" or research words. Do not change it in code until Mitch decides the name. I changed nothing.
- Note: a different applicationId installs side by side with the research build and does not share its saved data.

## 4. Release signing key

- Google uses **Play App Signing**: you sign uploads with an *upload key* that you keep safe, and Google holds the key that signs what users receive. The upload key is a Java keystore with an RSA key of 2048 bits or more; if it is lost or leaked, Google can reset it. (https://support.google.com/googleplay/android-developer/answer/7384423)
- To do (by Mitch, on a machine he trusts): create the upload keystore, store it and its password in his vault, back it up offline. **Never put the keystore or its password in git, chat or this repo.** No key was generated in this job.
- The repo currently has no release signing config (build.gradle.kts shows isMinifyEnabled = false and no signingConfig). Play wants an app bundle (.aab); the project currently builds an APK (**GUESS: bundle build is not yet configured; not tested**).

## 5. Versioning

- Now on this branch: versionCode 11, versionName 0.3.5-source-reader. A version bump to 0.3.6 / 12 exists only in PR #135.
- Rule of thumb (**GUESS, standard Android practice**): versionCode is a whole number that must go up with every upload; versionName is the label people see. Pick a plain release name such as 1.0.0 for the store, with no research tags.

## 6. Target API and native-library rules

- From 31 Aug 2026, new apps and updates must target Android 16 (API 36) or higher. The page says an extension to 1 Nov 2026 could be requested; that date has now passed. (https://support.google.com/googleplay/android-developer/answer/11926878)
- Current build: compileSdk 35, targetSdk 35, minSdk 26. So this is a **blocker**; moving to 36 needs a re-test of the whole app.
- 16 KB memory pages: apps targeting Android 15+ must support 16 KB page sizes on 64-bit devices; from 1 Feb 2027, updates that do not will be blocked. (https://developer.android.com/guide/practices/page-sizes)
  - Quick check I ran: the two arm64 native libraries in the debug build (libshai_local.so and libandroidx.graphics.path.so) have segment alignment 0x4000 (16 KB). That is a good sign, but it is **not** a full Play check. Run Google's check on the release bundle before upload.

## 7. Privacy policy (draft written, see docs/PRIVACY_POLICY_DRAFT.md)

- Play wants a privacy policy link on the App content page. (https://support.google.com/googleplay/android-developer/answer/9859455) Even apps that collect no data must give one. (https://support.google.com/googleplay/android-developer/answer/10787469)
- It must be a public web page. I cannot publish it for you. You need somewhere to host it (**GUESS: a free GitHub Pages page would do; not set up**).
- I checked the draft's claims against the code. What the code shows (source search, not a security audit):
  - AndroidManifest.xml declares **no permissions** (so no INTERNET), allowBackup=false, usesCleartextTraffic=false.
  - No network, analytics, crash-report or WebView code in the Kotlin source (static check RTE-12). The only dependencies are Jetpack Compose and activity libraries.
  - The native C++ code has no socket or HTTP use and llama.cpp is built with LLAMA_CURL OFF. The compiled native library contains 3 text strings containing "http" (almost certainly text inside llama.cpp, **GUESS: not inspected line by line**).
  - llama.cpp source is downloaded from GitHub **at build time** (CMakeLists.txt). That is a build-machine download, not something the finished app does.
  - Data kept on the phone: the chat history and draft (app-private storage), a copy of the imported model (app-private), and a saved link to the file you picked.
- The claim "no telemetry" is therefore supported by the source I read. It is still only as good as the final release build. Re-run the check before every release.

## 8. Data safety form (draft answers; Mitch must enter them himself)

The form is mandatory even if you collect nothing. (https://support.google.com/googleplay/android-developer/answer/10787469)

| Question | Draft answer | Basis |
|---|---|---|
| Does the app collect or share any user data? | **No** | No permissions, no network code (section 7) |
| Is data encrypted in transit? | Not applicable (nothing is sent) | **GUESS** how the form phrases this for no-data apps |
| Can users ask to delete their data? | The user can clear the chat inside the app, or uninstall | "Clear chat" button exists in MainActivity |
| Privacy policy URL | link to the hosted page | needs hosting |
| Ads | None | no ad code |

If a Report button is added (blocker 4) that sends something to you, the answers change. Redo them then.

## 9. Content rating

- You must fill in a rating questionnaire in Play Console for every new app. Ratings come from several authorities and the answers decide the result. (https://support.google.com/googleplay/android-developer/answer/9859655)
- Because the app is a free-text AI chat, expect to answer questions about user-generated or AI-generated content honestly (**GUESS about which questions appear**). The result is not predictable from here.

## 10. Qwen model licence

- The model card for Qwen2.5-0.5B-Instruct says: license apache-2.0. (https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct) The licence file is the standard Apache License 2.0. (https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/blob/main/LICENSE) The GGUF repository says apache-2.0 as well. (https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF)
- In plain words (**not legal advice; GUESS from the Apache 2.0 terms**): Apache 2.0 generally allows commercial use, copying and redistribution, including inside a paid app, if you keep the licence text and any notices and say if you changed the files. The 0.5B model is under this licence; some other, larger Qwen2.5 models use a different licence, so do not swap models without re-checking.
- To do: add an in-app "Open-source licences" screen or file with Apache 2.0 for Qwen and MIT for llama.cpp (the llama.cpp licence in the build tree is MIT, copyright ggml authors; I read that file locally). Compose and AndroidX are also open source (**GUESS: Apache 2.0**).
- Do not call the app "Qwen" or imply Alibaba or Qwen endorse it (**GUESS: trademark caution**).

## 11. Can the model be bundled? (size)

- Model file today: 491,400,032 bytes (about 469 MiB). The app loads one specific file and checks its SHA-256.
- Play limits (compressed download size): base module 500 MB, individual asset packs 1.5 GB, total of modules and install-time asset packs 4 GB. (https://support.google.com/googleplay/android-developer/answer/9859372)
- The GGUF is already compressed, so it will not shrink much (**GUESS**). Together with the 6.6 MB native library it is close to the 500 MB base limit if put inside the base module, so the right way is a **Play Asset Delivery** pack. Install-time packs count toward the app size shown on the store; fast-follow and on-demand packs are downloaded separately and do not count. (https://developer.android.com/guide/playcore/asset-delivery)
- This needs real engineering: move the model into an asset pack, change the loader to read it, re-run the integrity check, test on a phone with low storage. Not done here.
- Alternative: keep the file-picker way and write a very clear first-run guide. That is cheaper but a much weaker product.
- Phone memory: a 0.5B Q4 model is small, but low-RAM phones still struggle (**GUESS**). The only phone tested so far is Mitch's.

## 12. Paid apps, payments profile and fees

- To manage and track app sales you create a **payments profile** in Play Console, with your legal name and address. (https://support.google.com/googleplay/android-developer/answer/7161426) My understanding is that a paid app cannot go live without one (**GUESS: the fetched page describes it for managing sales; it does not say this exact sentence**).
- A free vs paid choice is set when you create the app. (https://support.google.com/googleplay/android-developer/answer/9859152) My understanding is that a free app cannot later be turned into a paid app (**GUESS: not re-verified**), so decide first. Selling inside a free app needs Google Play Billing and extra work.
- Service fee (read 13 Dec 2026, rolling out in stages): for the initial purchase of a paid app from new installs the table shows Standard 20% plus a billing fee, 15% plus billing fee in the new programmes, and 10% plus billing fee on the first US$1M of annual earnings. The billing fee is currently set at 5% in launched markets. Australia's rollout date is 30 Sep 2026. (https://support.google.com/googleplay/android-developer/answer/16954621) The page says details for some programmes are still to come, so re-read it before pricing.
- Tax: income from sales is taxable and may need an ABN or GST registration in Australia (**GUESS; ask an accountant**).

## 13. Other store paperwork (all by Mitch)

- Store listing: name, short and long description, icon, screenshots, contact email. (https://support.google.com/googleplay/android-developer/answer/9859152)
- Target audience and ads declaration, app category. (https://support.google.com/googleplay/android-developer/answer/9859455)
- Do not use the words "SHAI is conscious", "independently certified safe" or "every reply is checked" in the listing: the pack shows those would be untrue or unproven.
- Support: a contact email and a way to answer reviews and complaints.

## 14. Honest note on revenue risk

All of this section is **opinion (GUESS)**, not data.

- A 0.5B-parameter model is very small. Its answers are often wrong or shallow. Buyers who compare it with big free chat apps may be disappointed.
- Many free apps and open-source tools already run small models offline (I did not look up specific ones this run). A buyer needs a reason to pay.
- The strongest, honest selling points are *private*, *offline*, *no account*, and the Synth Code study guide with a cautious guard. They are niche.
- Costs before the first sale: US$25 account fee, time for 14 days of closed testing with 12 people, store assets, hosting for a policy page, and the service fee on each sale.
- Realistic expectation: **a few sales, possibly none**, unless it is marketed to a specific community. Treat it as a learning project and portfolio piece first; any income is a bonus.
- Risks to avoid: promising safety you cannot prove, losing the signing key, and spending money before the closed-test route is clear.

## 15. Suggested order of work

1. Mitch decides: free or paid, final name, final package name.
2. Raise targetSdk to 36 and re-run all tests (JVM, Python, emulator, phone checklist D1 to D15).
3. Add Report button, licences screen and a first-run guide or an asset-pack model.
4. Release build: upload key, bundle, 16 KB check.
5. Host the privacy policy; complete Data safety and content rating.
6. Create the account; run the 12-tester, 14-day closed test; apply for production.

## 16. Sources read (13 Dec 2026)

- https://support.google.com/googleplay/android-developer/answer/6112435
- https://support.google.com/googleplay/android-developer/answer/14151465
- https://support.google.com/googleplay/android-developer/answer/11926878
- https://developer.android.com/guide/practices/page-sizes
- https://support.google.com/googleplay/android-developer/answer/10787469
- https://support.google.com/googleplay/android-developer/answer/9859655
- https://support.google.com/googleplay/android-developer/answer/9859455
- https://support.google.com/googleplay/android-developer/answer/9859152
- https://support.google.com/googleplay/android-developer/answer/9859372
- https://support.google.com/googleplay/android-developer/answer/7161426
- https://support.google.com/googleplay/android-developer/answer/16954621
- https://support.google.com/googleplay/android-developer/answer/7384423
- https://support.google.com/googleplay/android-developer/answer/13985936
- https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct
- https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/blob/main/LICENSE
- https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF
- https://developer.android.com/guide/playcore/asset-delivery
