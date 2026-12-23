# AI on your own hardware

Run a language model locally and choose what runs it: the CPU, NVIDIA CUDA, AMD ROCm, or Vulkan on almost any GPU. Nothing you type leaves the computer.

## Set up

1. Get a [llama.cpp release](https://github.com/ggml-org/llama.cpp/releases) for your hardware. The CUDA, ROCm and Vulkan builds are separate downloads.
2. Set `AETHER_LLAMA_SERVER` to the path of its `llama-server`.
3. Put one or more `.gguf` models in the model folder that Studio shows.
4. Open **Studio**, then **AI**. Choose a model and a processor, and press **Start model**.

**Fastest available** times every processor you have and uses the winner. **Compare speeds** shows the numbers.

If you choose a GPU and the model does not load onto it, the engine says so. It never quietly uses the CPU instead.

## What has been tested

The CPU and Vulkan paths ran a real model with a real llama.cpp in CI. Vulkan used a software driver there, because the test machine has no GPU. CUDA and ROCm use the same code with a different llama.cpp build. **They have not run on an NVIDIA or AMD card.**

How good the answers are depends on the model you choose. AETHER does not train one.
