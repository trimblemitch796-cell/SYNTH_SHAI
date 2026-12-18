# host_chat_runner

A desktop build of the phone's generation loop (`app/src/main/cpp/chat.cpp`), used by
`android-app/tools/persona_model_replay.py --backend native` to check persona wording against the pinned model with the
same llama.cpp commit and settings as the phone. Not part of the app or CI. Written by Lil Sibling (Grok Bot) for Mitch.

Build (any C++17 compiler with CMake 3.22+; it downloads the same pinned llama.cpp tarball as the app and checks its SHA-256):

    cmake -S android-app/native-tests/host_chat_runner -B /tmp/hcr -DCMAKE_BUILD_TYPE=Release
    cmake --build /tmp/hcr -j2

Run:

    SHAI_GGUF=/path/qwen.gguf SHAI_HOST_RUNNER=/tmp/hcr/host_chat_runner python3 -m unittest test_persona_model_replay

Limits: a host CPU build of the same commit, not the phone's arm64 build. Greedy decoding is deterministic for a given build,
but floating-point differences across CPUs can still change a reply; the phone itself has not been tested.
