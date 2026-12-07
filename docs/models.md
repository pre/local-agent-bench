# Models

| File | Model, quant | Files | Expected GTT | License | Known caveat |
|---|---|---|---|---|---|
| `qwen38-base.toml` | Qwen3.8-Flash-Next, UD-Q4_K_XL, MTP head | 4 parts and a draft file | 88017 MiB GTT used with the desktop (measured) | Qwen Community License | Needs the patched chat template and `-lzm on` |
| `gpt-oss-120b.toml` | gpt-oss-120b, F16 of unsloth (MXFP4 experts) | 1 file, 65.4 GB | about 68 GiB (estimate) | Apache 2.0 | The embedded template drops each system message after the first message, thus also the environment block of Claude Code |
| `gpt-oss-120b-sysmsg.toml` | The same as `gpt-oss-120b.toml` | 1 file, 65.4 GB | about 68 GiB (estimate) | Apache 2.0 | Only the chat template is different: `templates/gpt-oss-120b.jinja` writes a system message after the first message at its position as a harmony developer message. Without such a message the prompt is the same as with the embedded template. A unit test compares the template with the embedded template (`tests/gpt-oss-120b-embedded-template.jinja`) |
| `qwen3-coder-next.toml` | Qwen3-Coder-Next 80B-A3B, UD-Q8_K_XL | 3 parts, 86.3 GB | about 85 to 87 GiB (estimate) | Apache 2.0, card metadata only (the LICENSE link gives HTTP 404) | No thinking mode |
| `qwen38-27b.toml` | Qwen3.8-27B dense, Q8_0, MTP layer inside (not verified) | 1 file, 29.0 GB | about 37 GiB (estimate) | Apache 2.0 | Needs the patched chat template of Flash-Next. MTP with no draft file. Check at the first start that the file has the MTP layer |
| `glm-53-flash.toml` | GLM-5.3 Flash 320.8B-A18B, UD-IQ2_XXS, no MTP | 4 parts, 101.8 GB | about 93 to 95 GiB (estimate) | MIT | At the memory limit: starts only when GTT used is 6000 MiB or less. Published top-1 agreement 76 %. Reports of reasoning that collapses in long sessions |
| `qwen38-27b-q4.toml` | Qwen3.8-27B dense, UD-Q4_K_XL, no speculative decoding | 1 file, 17.7 GB | 26343 MiB GTT used with the desktop (measured, probe run) | Apache 2.0 | Part of the [hybrid comparison](hybrid-comparison.md). Needs the patched chat template of Flash-Next |
| `qwen38-27b-q4-dflash2.toml` | The same, with the DFlash2 draft model of z-lab (Q4_K_M) and at most 7 draft tokens | 2 files, 18.8 GB | 29339 MiB GTT used with the desktop (measured, probe run) | Apache 2.0 | Part of the hybrid comparison. The download group `qwen3.8-27b-q4` has both files. Its `source.txt` names only the repository of the first row, `download/models.tsv` names both |
| `ornith-35b.toml` | Ornith-1.5-35B-A3B (qwen35moe, about 3B active parameters), Q4_K_M | 1 file, 21.7 GB | 24007 MiB GTT used with the desktop (measured, probe run) | MIT | Part of the hybrid comparison. Needs `templates/ornith-1.5-35b.jinja`: the embedded template drops a system message after the first messages. A unit test compares the two templates (`tests/ornith-1.5-35b-embedded-template.jinja`) |
| `qwen4-35b-a3b-q4.toml` | Qwen4-35B-A3B (qwen4, 3B active parameters), UD-Q4_K_XL, MTP head inside | 2 parts, 36.2 GB (the second part is the n-gram table, IQ4_NL) | not measured | Apache 2.0 | Needs llama.cpp build 13058 or later (PR 33626), thus its own image. Needs `templates/qwen4-35b-a3b.jinja`: the embedded template raises an error for the effort values max, medium and minimal. A unit test compares the two templates (`tests/qwen4-35b-a3b-embedded-template.jinja`) |
| `qwen4-35b-a3b-q8.toml` | The same, UD-Q8_K_XL | 2 parts, 62.3 GB (the n-gram table is Q8_0) | not measured | Apache 2.0 | The download group `qwen4-35b-a3b` has the two quants |
| `qwen38-iq4-xs-vulkan-b13058.toml` | `qwen38-iq4-xs-vulkan.toml` on the image of the Qwen4 configurations | | | | The llama.cpp build is the only difference. It separates the effect of the build from the effect of the model |

The new configurations use `-lm none` (resident load, recommended on Strix Halo), port 8090, context 131072 and the image of `qwen38-base.toml`. The Qwen4 configurations are different: they use the Vulkan image `vulkan-radv_20261207T072107` (llama.cpp build 13058, commit f10ff3b6a) and `-lzm on`, as Qwen3.8-Flash-Next, because the second part of the model is an n-gram table. The comments of each file give the source of each value. A unit test checks that each flag of each configuration is in the help text of llama-server build 12531 (`tests/llama-server-help-build12531.txt`). When the help text names the values of a flag (for example `-fa`, `-lm`, `-ctk`, `--reasoning-effort`, `--spec-type`), the value must be one of them. A flag with the placeholder `N` also accepts a number. The test also checks that the `model_file` of each new configuration is a file of `download/models.tsv`.

A file `<name>-vulkan.toml` runs `<name>.toml` on the Vulkan (RADV) image `vulkan-radv_20261119T014907`. This image comes from the same build run as the ROCm image (llama.cpp build 12531, commit e4b620af1). A unit test checks that the image is the only difference. Vulkan variants: `qwen38-base-vulkan.toml`, `qwen38-iq4-xs-vulkan.toml`, `qwen3-coder-next-vulkan.toml`, `qwen38-27b-q4-vulkan.toml`, `qwen38-27b-q4-dflash2-vulkan.toml` and `ornith-35b-vulkan.toml`.

## Download

```sh
just download-model gpt-oss-120b qwen3-coder-next   # detached container "model-download"
podman logs -f model-download                       # progress, "VERIFIED <model>" or "FAILED <model>"
just verify-model gpt-oss-120b                      # SHA-256 check on the host, downloads nothing
```

`download/models.tsv` has one line for each file: model (the directory below `~/models`), repository, revision, date of the revision, path, size and SHA-256 (from the tree API of Hugging Face). The URL has the pinned revision, not `main`.

`download/download.sh` runs in an Alpine container (pinned by digest) with the CA bundle of the host. It does the models one after the other. For each model it writes `expected-sha256.tsv` and `source.txt` in the model directory and downloads the missing files with aria2 (16 connections for each file, `.part` files, a second run continues them). `RATE` (default `28M`, aria2 unit MiB/s) is the limit for all connections together. When the TLS proxy breaks connections, aria2 stops. The script then starts it again, at most `ATTEMPTS` times (default 5), `RETRY_WAIT` seconds apart (default 60). The status lines (start, downloaded, VERIFIED, FAILED) also go to `download.log` in the model directory, because `podman logs` can lose lines of a long log.

When a `.part` file is complete, the script checks it with SHA-256 at low CPU and I/O priority. Only a file that matches gets its final name. The harness and the server use only the final name, so they cannot load a file that is not verified. A file that does not match becomes `<file>.bad` and is downloaded again once. The next download of that file removes `<file>.bad`. At the end the script checks all files of the model with their final names and prints `VERIFIED <model>` or `FAILED <model>`.

`just verify-model <model>...` (`download.sh --verify <model>...` with `TSV` and `MODELS` set to the paths on the host) checks the files with their final names against `download/models.tsv`. It downloads nothing. The exit code is 1 when a file is missing (also a file that is only a `.part` file) or when its SHA-256 does not match. Use it before a run with a model that a download changed.

`just download-model` stops with a message when the container `model-download` runs, so a second command cannot stop a running download. A stopped container of that name is replaced.
