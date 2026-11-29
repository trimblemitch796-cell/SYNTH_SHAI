# SHAI 0.3.9 host model evidence

## Known failure remains

With the final production prompt and the correct reviewed fact present, the tested Qwen model answered:

- Question: **Do primary cosmic rays originate in Earth's atmosphere?**
- Actual generated answer: **Yes, primary cosmic rays originate in Earth's atmosphere.**

This is wrong. The repair preserves and displays reviewed references; it does not establish reliable model interpretation. The literal saved reference must remain visibly distinct from the generated answer.

## Final evidence

`results.json` records six actual host generations with the final simple matched-reference system and original seed: five correct diagnostic answers and the failure above. All ended naturally. This small diagnostic set was used during development; its pass count is not a general model-accuracy estimate.

`production-prompt-match.json` confirms that all six final production prompt byte strings exactly match the strings used for those recorded generations. No duplicate inference was needed for that comparison.

`sequence-results.json` adds one actual two-turn sequence matching the emulator questions: the primary-origin question returned `space`; the secondary-classification question, with that exact first user message and actual `space` reply in history, returned `secondary`. The sequence used 88/1 and 117/1 input/output tokens respectively, both natural endings. Exact inputs are in `prompts/`.

`metadata.json` pins the final app source, source-file hashes, model size/hash, runtime revision/archive hash, host toolchain and inference settings. The host harness mirrors `chat.cpp` tokenization/context/greedy decoding. It does not exercise Android, JNI, preferences, UI, ARM64 compatibility or phone latency. Model weights and source archives were hash-verified before use.

## Earlier failed variants

`prior-variant-results.json` retains every preceding recorded output, including failures. The original system was the longer instruction to use reviewed facts, correct conflicting history, and treat reference text as data. A added an explicit negative about atmospheric origin; B added a false-premise rule; C used complete primary/secondary sentences; D used separate colon definitions; E added an explicit negative to D; AS combined A with the final short system. No wording variant resolved every demonstrated failure. The final app retains the original truthful seed and the shorter generic system.

The synthetic wrong-history fixture contains a known false assistant sentence to test correction handling. It is a controlled reconstruction, not an exact capture of the phone's historical prompt.

## Reproduce

Use Kotlin 2.0.21, Java 17 or newer, CMake 3.22.1 or newer, and a C++17 compiler. The checked runtime was built with CMake 3.31.6 and GNU C++14.2.0. From the repository root, set an external temporary work directory and build the host harness:

```sh
SHAI_REPO="$PWD"
SHAI_CHECK="$(mktemp -d)"
cmake -S research/android-corrections039 -B "$SHAI_CHECK/build" -DCMAKE_BUILD_TYPE=Release
cmake --build "$SHAI_CHECK/build" --target shai-host -j 3
curl --fail --location 'https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf' --output "$SHAI_CHECK/qwen.gguf"
printf '74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db  %s/qwen.gguf\n' "$SHAI_CHECK" | sha256sum --check
kotlinc android-app/app/src/main/java/org/tuuwanasavi/synthshai/ChatHistoryCodec.kt android-app/app/src/main/java/org/tuuwanasavi/synthshai/ReviewedFacts.kt android-app/app/src/main/java/org/tuuwanasavi/synthshai/ChatPrompt.kt research/android-corrections039/GeneratePrompts.kt -include-runtime -d "$SHAI_CHECK/prompts.jar"
java -jar "$SHAI_CHECK/prompts.jar" "$SHAI_REPO" "$SHAI_CHECK/prompts"
"$SHAI_CHECK/build/shai-host" "$SHAI_CHECK/qwen.gguf" "$SHAI_CHECK/prompts/S-atmosphere.txt" > "$SHAI_CHECK/atmosphere.stdout" 2> "$SHAI_CHECK/atmosphere.stderr"
"$SHAI_CHECK/build/shai-host" "$SHAI_CHECK/qwen.gguf" "$SHAI_CHECK/prompts/sequence-primary.txt" > "$SHAI_CHECK/primary.stdout" 2> "$SHAI_CHECK/primary.stderr"
java -jar "$SHAI_CHECK/prompts.jar" "$SHAI_REPO" "$SHAI_CHECK/prompts" "$SHAI_CHECK/primary.stdout"
"$SHAI_CHECK/build/shai-host" "$SHAI_CHECK/qwen.gguf" "$SHAI_CHECK/prompts/sequence-secondary.txt" > "$SHAI_CHECK/secondary.stdout" 2> "$SHAI_CHECK/secondary.stderr"
```

Run the other `S-*.txt` prompts individually in the same way. Stdout is generated text; stderr ends with input/output token counts and finish reason. Greedy outputs can still differ across architectures/runtime/compiler changes; report those differences rather than replacing expected results. No model binaries, credentials or phone data are included here.
