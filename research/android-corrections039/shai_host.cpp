#include "llama.h"
#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>
#include <string>
#include <vector>
#include <algorithm>

// Host-only reproduction of chat.cpp tokenization/context/greedy decode settings.
// Does not test Android, JNI, persistence, UI or phone performance.
int main(int argc, char **argv) {
    if (argc != 3) { std::cerr << "Usage: shai-host model.gguf prompt.txt\n"; return 2; }
    std::ifstream input(argv[2], std::ios::binary);
    if (!input) { std::cerr << "Missing prompt\n"; return 2; }
    std::ostringstream buffer; buffer << input.rdbuf();
    const std::string prompt = buffer.str();
    llama_backend_init();
    auto mp = llama_model_default_params(); mp.n_gpu_layers = 0;
    std::unique_ptr<llama_model, decltype(&llama_model_free)> model(
        llama_model_load_from_file(argv[1], mp), llama_model_free);
    if (!model) return 3;
    auto vocab = llama_model_get_vocab(model.get());
    std::vector<llama_token> tokens(928);
    auto count = llama_tokenize(vocab, prompt.data(), prompt.size(), tokens.data(), tokens.size(), false, true);
    if (count <= 0) { std::cerr << "Context full: " << count << "\n"; return 4; }
    auto cp = llama_context_default_params();
    cp.n_ctx = 1024; cp.n_batch = 128; cp.n_threads = cp.n_threads_batch = 3;
    std::unique_ptr<llama_context, decltype(&llama_free)> ctx(llama_init_from_model(model.get(), cp), llama_free);
    if (!ctx) return 5;
    for (int offset = 0; offset < count; offset += 128) {
        if (llama_decode(ctx.get(), llama_batch_get_one(tokens.data()+offset, std::min(128, count-offset)))) return 6;
    }
    std::unique_ptr<llama_sampler, decltype(&llama_sampler_free)> sampler(llama_sampler_init_greedy(), llama_sampler_free);
    if (!sampler) return 7;
    int output_tokens = 0;
    std::string reason = "limit";
    for (int i = 0; i < 96; ++i) {
        auto token = llama_sampler_sample(sampler.get(), ctx.get(), -1);
        if (llama_vocab_is_eog(vocab, token)) { reason = "end"; break; }
        char piece[512];
        int size = llama_token_to_piece(vocab, token, piece, sizeof(piece), 0, false);
        if (size < 0 || llama_decode(ctx.get(), llama_batch_get_one(&token, 1))) return 8;
        std::cout.write(piece, size); ++output_tokens;
    }
    std::cerr << "\nSHAI_HOST input_tokens=" << count << " output_tokens=" << output_tokens << " reason=" << reason << "\n";
    return 0;
}
