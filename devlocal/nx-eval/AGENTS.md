# NX Evaluation Rules

- All answering must go through the LLM. `GW_LOCAL_CALC=1` and
  `GW_NO_TOOL_REPLY=1` are prohibited in every active config; gateway code must
  keep `self._calc = None` and `self._no_tool = None`.
- Run `python3 devlocal/nx-eval/check_llm_only.py` before any Feishu/ABC benchmark or delivery. To validate a run log, pass `--run <voice.jsonl>`: every turn must show LLM-path fields (`llm_ttft_ms`, `llm_usage`) and must not contain `reply_source=local_*`, `llm_generated=false`, or `calculation_op`.
- Keep the main Feishu comparison table to the agreed Feishu-doc columns; put
  diagnostics in labeled notes.
- NX jobs run serially under `~/apxopt/scripts/nx_locked.sh` with `guard.py`
  active (MemAvailable >= 2150 MiB, swap growth <= 64 MiB, temp <= 85 C).
- TTS claims require paired same-board measurements. Do not label a variant SOTA
  without evidence; distinguish exact (PCM byte-identical) from non-exact.
