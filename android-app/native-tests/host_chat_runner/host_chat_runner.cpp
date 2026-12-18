// Host (desktop) runner for the phone's native generation, for replaying prompts against the pinned GGUF.
// It mirrors Java_org_tuuwanasavi_synthshai_LocalEngine_generate in app/src/main/cpp/chat.cpp line for line where it
// matters: same pinned llama.cpp commit, 928-token prompt buffer (add_special=false, parse_special=true), n_ctx 1024,
// n_batch 128, 3 threads, greedy sampler, at most 96 tokens, pieces without special rendering. The JNI, the stop flag and the
// diagnostics are left out. test_persona_model_replay.py checks these settings still match chat.cpp.
// Not part of the app or of CI. Usage: host_chat_runner MODEL.gguf PROMPT_FILE  (reply on stdout; exit 2 = context full)
#include "llama.h"
#include <algorithm>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <memory>
#include <string>
#include <vector>

static void quiet_log(ggml_log_level, const char *, void *) {}

int main(int argc, char **argv) {
    if (argc != 3) { std::fprintf(stderr, "usage: host_chat_runner MODEL.gguf PROMPT_FILE\n"); return 64; }
    std::ifstream in(argv[2], std::ios::binary);
    if (!in) { std::fprintf(stderr, "cannot read prompt file\n"); return 66; }
    std::string prompt((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    if (prompt.size() > 131072) { std::fprintf(stderr, "Prompt is too long.\n"); return 65; }
    llama_log_set(quiet_log, nullptr);
    llama_backend_init();
    auto mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    std::unique_ptr<llama_model, decltype(&llama_model_free)> model(llama_model_load_from_file(argv[1], mp), llama_model_free);
    if (!model) { std::fprintf(stderr, "Model loading failed.\n"); return 70; }
    auto vocab = llama_model_get_vocab(model.get());
    std::vector<llama_token> tokens(928);
    auto count = llama_tokenize(vocab, prompt.data(), prompt.size(), tokens.data(), tokens.size(), false, true);
    if (count <= 0) { std::fprintf(stderr, "Context is full.\n"); return 2; }
    std::fprintf(stderr, "prompt_tokens=%d\n", count);
    auto cp = llama_context_default_params();
    cp.n_ctx = 1024;
    cp.n_batch = 128;
    cp.n_threads = cp.n_threads_batch = 3;
    std::unique_ptr<llama_context, decltype(&llama_free)> ctx(llama_init_from_model(model.get(), cp), llama_free);
    if (!ctx) { std::fprintf(stderr, "Conversation initialization failed.\n"); return 70; }
    for (int offset = 0; offset < count; offset += 128) {
        if (llama_decode(ctx.get(), llama_batch_get_one(tokens.data() + offset, std::min(128, count - offset)))) {
            std::fprintf(stderr, "Prompt processing failed.\n"); return 70;
        }
    }
    std::unique_ptr<llama_sampler, decltype(&llama_sampler_free)> sampler(llama_sampler_init_greedy(), llama_sampler_free);
    std::string out;
    for (int i = 0; i < 96; ++i) {
        auto token = llama_sampler_sample(sampler.get(), ctx.get(), -1);
        if (llama_vocab_is_eog(vocab, token)) break;
        char piece[512];
        int size = llama_token_to_piece(vocab, token, piece, sizeof(piece), 0, false);
        if (size < 0 || llama_decode(ctx.get(), llama_batch_get_one(&token, 1))) { std::fprintf(stderr, "Text generation failed.\n"); return 70; }
        out.append(piece, size);
    }
    std::fwrite(out.data(), 1, out.size(), stdout);
    llama_backend_free();
    return 0;
}
