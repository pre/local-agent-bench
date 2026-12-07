"""The chat templates in templates/."""

import difflib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# tokenizer.chat_template of gpt-oss-120b-F16.gguf (unsloth/gpt-oss-120b-GGUF, revision ff1a82da).
GPT_OSS_EMBEDDED = Path(__file__).parent / "gpt-oss-120b-embedded-template.jinja"

# A system or developer message that is not the first message becomes a developer
# message at its position. The embedded template drops it.
GPT_OSS_ADDED = [
    "    {%- elif message.role == 'system' or message.role == 'developer' -%}\n",
    '        {{- "<|start|>developer<|message|># Instructions\\n\\n" + message.content + "<|end|>" }}\n',
]
USER_BRANCH = "        {{- \"<|start|>user<|message|>\" + message.content + \"<|end|>\" }}\n"


# tokenizer.chat_template of Ornith-1.5-35B-Q4_K_M.gguf (ornith-ai/Ornith-1.5-35B-A3B-GGUF, revision 12393612).
ORNITH_EMBEDDED = Path(__file__).parent / "ornith-1.5-35b-embedded-template.jinja"

# A system or developer message after the first messages becomes a system message at
# its position, as in templates/qwen38-flash-next.jinja. The embedded template drops it.
ORNITH_REMOVED = [
    '    {%- if loop.index0 >= num_sys and message.role != "system" and message.role != "developer" %}\n',
    '    {%- if message.role == "user" %}\n',
]
ORNITH_ADDED = [
    "    {%- if loop.index0 >= num_sys %}\n",
    '    {%- if message.role == "system" or message.role == "developer" %}\n',
    "        {{- '<|im_start|>system\\n' + content + '<|im_end|>' + '\\n' }}\n",
    '    {%- elif message.role == "user" %}\n',
]


def test_ornith_template_only_adds_the_branch_for_a_later_system_message():
    embedded = ORNITH_EMBEDDED.read_text().splitlines(keepends=True)
    patched = (ROOT / "templates" / "ornith-1.5-35b.jinja").read_text().splitlines(keepends=True)

    diff = list(difflib.ndiff(embedded, patched))

    assert [line[2:] for line in diff if line.startswith("- ")] == ORNITH_REMOVED
    assert [line[2:] for line in diff if line.startswith("+ ")] == ORNITH_ADDED


# tokenizer.chat_template of unsloth/Qwen4-35B-A3B-GGUF, revision 85a51187.
QWEN4_EMBEDDED = Path(__file__).parent / "qwen4-35b-a3b-embedded-template.jinja"


def test_qwen4_template_only_maps_the_effort_values_of_claude_code():
    embedded = QWEN4_EMBEDDED.read_text().splitlines(keepends=True)
    patched = (ROOT / "templates" / "qwen4-35b-a3b.jinja").read_text().splitlines(keepends=True)

    diff = list(difflib.ndiff(embedded, patched))
    added = "".join(line[2:] for line in diff if line.startswith("+ "))

    assert [line for line in diff if line.startswith("- ")] == []
    assert patched[patched.index(added.splitlines(keepends=True)[0]) - 1] == \
        "{%- set reasoning_effort = reasoning_effort | default(none) -%}\n"
    for sent, used in [("max", "xhigh"), ("medium", "high"), ("minimal", "low")]:
        assert f"reasoning_effort == '{sent}' -%}}\n    {{%- set reasoning_effort = '{used}'" in added


def test_gpt_oss_template_only_adds_the_branch_for_a_later_system_message():
    # keepends: a newline after the last line of the template is also a difference.
    embedded = GPT_OSS_EMBEDDED.read_text().splitlines(keepends=True)
    patched = (ROOT / "templates" / "gpt-oss-120b.jinja").read_text().splitlines(keepends=True)

    diff = list(difflib.ndiff(embedded, patched))

    assert [line[2:] for line in diff if line.startswith("- ")] == []
    assert [line[2:] for line in diff if line.startswith("+ ")] == GPT_OSS_ADDED
    assert patched[patched.index(GPT_OSS_ADDED[0]) - 1] == USER_BRANCH
