# Repository Instructions

## Development artifacts

- This policy applies to ordinary development sessions, skills, and workflows.
- Store task-generated intermediate artifacts under
  `<project-root>/devlocal/<feat-name>/`.
- `project-root` is the root of the project or Git worktree being modified,
  not the session's parent directory or the skill's installation directory.
- Use a stable, concise kebab-case feature name. Reuse the feature directory
  across related sessions; use separate run subdirectories for repeated
  experiments to preserve existing evidence.
- Intermediate artifacts include analysis reports, plans, experimental code,
  one-off scripts, debug probes, logs, benchmark results, traces, screenshots,
  generated captures, and agent state. Create subdirectories such as `reports/`,
  `scripts/`, `logs/`, and `results/` only as needed.
- Do not scatter these artifacts across `doc/`, `docs/`, `scripts/`, `tests/`,
  or the project root. Skill and workflow default output paths must follow
  this policy. An explicit user-specified output location takes precedence.
- Keep maintained product code, tests, reusable tools, and formal documentation
  in their established project locations. When promoting an intermediate
  artifact into a maintained deliverable, curate it and update its references.
- In the consolidated `apxinf-asrttsllm` sync repository, maintained
  `devlocal/nx-eval/` configs/apps and selected evidence (`runs/t12-*`,
  `runs/eos_precision`) are tracked. Other heavy/intermediate `devlocal/`
  artifacts (reports, binaries, deliveries, bulk audio) remain ignored; do not
  add large binaries/models to Git.
- Reuse existing external checkpoints, reference repositories, and datasets in
  place; record their paths and revisions in the feature directory rather than
  copying or moving them merely to satisfy this layout. Keep credentials out
  of generated artifacts.
- Existing build and dependency caches may retain their tool-managed locations.
  Use explicit output-directory options for task-specific reports and runs.

## Model integration and module ownership

When adding a family, changing precision/preparation, or moving model code, read
[Model Layer Architecture](doc/model-layer-architecture.md#current-module-names-and-responsibilities)
and [Adding a New Model](doc/adding-a-new-model.md) from the checkout being modified.
Use [model-port-workflow](skills/model-port-workflow/SKILL.md) for a full port.
Keep module/capability docs and relevant skills in the same change; historical
Session/Network proposals are not current integration APIs.

## Voice pipeline: LLM-only answering (mandatory)

These rules apply to all ASR/TTS/LLM voice-pipeline code, configs, benchmarks,
and reports in this repository.

- **Every user question or request that expects an answer must go through the LLM.**
  Do not add or enable local arithmetic, rule-based canned answers, local
  knowledge shortcuts, or template replies that bypass the LLM for user
  questions.
- In particular, `GW_LOCAL_CALC` and `GW_NO_TOOL_REPLY` are **prohibited** in
  production/evaluation configs. They must be absent or `"0"`. The gateway
  additionally hard-disables the corresponding local routes (`self._calc = None`,
  `self._no_tool = None`) so stale configs cannot re-enable them.
- The only permitted non-LLM spoken responses are protocol/safety acknowledgements
  for interruption control (e.g. barge-in stop/wait) and error/status messages;
  these must not answer a user question.
- When comparing against a pure-model baseline (e.g. the Feishu report), verify
  every turn actually took the LLM path: normal LLM turns have `llm_ttft_ms` and
  `llm_usage` present and no `reply_source=local_*`, `llm_generated=false`, or
  `calculation_op` fields. (The normal LLM path does not emit `llm_generated=true`;
  local-route turns explicitly set `llm_generated=false` and `reply_source=local_*`.)
  Validate a run log with:
  `python3 devlocal/nx-eval/check_llm_only.py --run devlocal/nx-eval/runs/<run>/voice.jsonl`.
- Before delivering a config, run the repository check:
  `python3 devlocal/nx-eval/check_llm_only.py` (must report no active config with
  local calculation enabled and no local-route bypass in the gateway code).

## Voice pipeline: TTS precision / quality

- Do not call an INT8 model "SOTA" or "exact" without same-board paired evidence
  and quality gating (PCM parity, ASR, objective audio metrics, and no regression
  in EOS/completion rate).
- Any non-exact quantization or approximation must be opt-in, default OFF, and
  documented with measured quality impact. Prefer fixing precision/EOS failures
  at the root cause rather than hiding them with retries.
- Gateway clause splitting / onset confirmation / retries are safety nets, not a
  substitute for fixing model-level failures. Record both native completion rate
  and gateway completion rate.

## Voice pipeline: latency and benchmark hygiene

- Report only metrics that are clearly defined and reproducible; keep the main
  comparison table limited to the agreed benchmark columns and move diagnostics
  to labeled notes.
- Run NX benchmarks serially through `/home/wwxq/apxopt/scripts/nx_locked.sh`
  with the device guard active; do not bypass the memory/thermal guard for normal
  runs.
- Preserve raw evidence (logs, JSONL, env, invocation) under `devlocal/...` and
  keep maintained reports in `docs/`.
