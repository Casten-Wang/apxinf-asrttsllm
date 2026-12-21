#!/usr/bin/env python3
"""Add APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS + new SO default to start script."""
import sys

PATH = "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/scripts/start_qwen3_stack.sh"

OLD = 'nohup env QWEN3_TTS_LIB_DIR="${APXINF_TTS_SO_DIR:-/tmp/q3t}" APXINF_QWEN3TTS_STREAM_FRAMES=2 \\\n'
NEW = (
    'nohup env QWEN3_TTS_LIB_DIR="${APXINF_TTS_SO_DIR:-$HOME/.nx16g/so17_fix}" \\\n'
    '  APXINF_QWEN3TTS_STREAM_FRAMES=2 \\\n'
    '  APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS="${APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS:-3}" \\\n'
)

text = open(PATH, encoding="utf-8").read()
if "APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS" in text:
    print("already patched")
    sys.exit(0)
if OLD not in text:
    print("ANCHOR NOT FOUND", file=sys.stderr)
    sys.exit(1)
open(PATH, "w", encoding="utf-8").write(text.replace(OLD, NEW, 1))
print("patched")
