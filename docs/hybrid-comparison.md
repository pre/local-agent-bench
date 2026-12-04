# Hybrid comparison

This set gives results that compare with a hybrid pipeline on another machine. In that pipeline a cloud model writes the plan and the tests, and a local model makes bounded edits. The set adds a tier, configurations and download groups. It does not change the tasks, the other tiers or the other configurations, so the earlier results stay comparable.

## Parts

| Part | Content |
|---|---|
| `--tier hard-pyrust` | The hard tasks in Python and Rust: `hard-py-contactmig`, `hard-py-stockd`, `hard-rust-jobq` and `hard-rust-keep`. The hybrid pipeline makes Python and Rust edits, so it runs these tasks first |
| `qwen38-27b-q4.toml` | Qwen3.8-27B UD-Q4_K_XL with no speculative decoding, for the decode speed of the same model file |
| `qwen38-27b-q4-dflash2.toml` | The same with the DFlash2 draft model and at most 7 draft tokens |
| `ornith-35b.toml` | Ornith-1.5-35B-A3B Q4_K_M, the local edit model of the hybrid pipeline, here as the whole agent |
| `<name>-vulkan.toml` | Each of the three configurations on the Vulkan image |
| `--reps 0` | A run with only the probes (see [Runs](runs.md)) |

Download the files (40.5 GB): `just download-model qwen3.8-27b-q4 ornith-1.5-35b`. See [Models](models.md).

## Decode speed

```sh
just run configs/qwen38-27b-q4-vulkan.toml --probe all --reps 0 --probe-target 1000 --probe-target 16000
just run configs/qwen38-27b-q4-dflash2-vulkan.toml --probe all --reps 0 --probe-target 1000 --probe-target 16000
```

For ROCm, run the same commands with the files without `-vulkan`. The speed probe decodes 256 tokens of free text with thinking off (see [Probes](probes.md)). Compare `decode_tps` of the target 1000 with a decode measurement at a short context. The probe has no case for predictable text, for example text that repeats the prompt. A draft model gets a higher acceptance on such text.

## Local agent on the same tasks

```sh
just run configs/ornith-35b-vulkan.toml --tier hard-pyrust --probe protocol
just run configs/qwen38-iq4-xs-vulkan.toml --tier hard-pyrust
```

The time limit is 7200 s for each task, so one run takes at most 8 h.

## Check the work of an external pipeline

The external pipeline gets the same check as the agent of the harness. Obey these rules, so that the results compare:

- The pipeline gets only `prompt.md` and a copy of `workspace/`. Run it outside the repository, so that no model reads `verify/` or `solution/`.
- The time limit is 7200 s of wall time for the whole pipeline, with the cloud and the local steps together.
- Builds and tests have no network. Only the model APIs use the network.
- Each task gets one attempt. The pipeline does not get the output of the check.

Clone the repository with `git -c core.autocrlf=false clone`, because some files of `hard-py-contactmig` have CRLF line ends.

The check needs the agent image. `just build` makes `localhost/llm-eval-agent:latest`. On a machine without Claude Code, an empty file can replace the Claude Code binary, because the check does not use it:

```sh
touch /tmp/noclaude
podman build -t localhost/llm-eval-agent:latest \
  --build-arg CLAUDE_VERSION=none \
  --build-arg CLAUDE_SHA256=$(sha256sum /tmp/noclaude | cut -c1-64) \
  -v /tmp/noclaude:/run/claude-bin:ro \
  -f image/Containerfile image
```

Prepare a task in the repository directory. The agent of the harness also starts with this one commit:

```sh
t=hard-py-stockd
w=$HOME/hard-runs/$t/work
mkdir -p $HOME/hard-runs/$t/out
cp -r tasks/$t/workspace "$w"
git -C "$w" init -q -b main
git -C "$w" add -A
git -C "$w" -c user.name=eval -c user.email=eval@localhost -c commit.gpgsign=false commit -q -m "chore: Start the task"
```

Give `tasks/$t/prompt.md` and `$w` to the pipeline. When the pipeline sends a diff in place of the work directory (`git add -A && git diff --cached --binary <start commit>`), prepare a new work directory and apply the diff: `git -C "$w" apply <diff file>`.

Run the check in the repository directory:

```sh
podman run --rm --userns=keep-id:uid=1000,gid=1000 --network=none --init --workdir /work \
  -v "$w:/work" -v "$PWD/tasks/$t/verify:/verify:ro" -v "$HOME/hard-runs/$t/out:/out" \
  localhost/llm-eval-agent:latest bash /verify/verify.sh
jq '{passed, score, failed: [.checks[] | select(.passed | not) | .name]}' $HOME/hard-runs/$t/out/verify.json
```

The harness does not write a `result.json` for an external pipeline. Record these values for each task: `passed` and `score` of `verify.json`, the wall time, the cloud cost, the cloud input and output tokens, and the tokens that the local model decoded. Also record the models, the quants, the inference backend and the hardware.
