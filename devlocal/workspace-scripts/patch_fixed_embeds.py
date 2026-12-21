#!/usr/bin/env python3
"""Single fixed-address device buffer for prefill inputs.

`prefill_inputs` was a `HashMap<T, Tensor>`: one device buffer per prompt
length. Combined with the fixed-capacity prefill workspace, this is the second
half of the same problem -- the GEMM execution key embeds the raw `a` pointer,
so a fresh embeds buffer per length yields a fresh set of execution plans.

Switch to ONE buffer of `PREFILL_CAPACITY` rows and copy each request into its
first T rows. The buffer address then never changes, whatever the prompt
length.
"""
import sys

MODEL = ("/home/wwxq/Projects/users/wangchaofan/apxinf-unified/crates/"
         "apxinf-model/src/qwen3_tts/model.rs")

text = open(MODEL, encoding="utf-8").read()
if "prefill_input_capacity" in text:
    print("already patched")
    sys.exit(0)

OLD_FIELD = "    prefill_inputs: RefCell<std::collections::HashMap<usize, Tensor>>,"
NEW_FIELD = """    /// One device buffer of `PREFILL_CAPACITY` rows, plus the row capacity it
    /// was allocated with. A single buffer keeps the GEMM `a` pointer stable
    /// across prompt lengths, so one prepared plan set serves every length.
    prefill_inputs: RefCell<Option<(usize, Tensor)>>,"""

OLD_INIT = "            prefill_inputs: RefCell::new(std::collections::HashMap::new()),"
NEW_INIT = "            prefill_inputs: RefCell::new(None),"

OLD_BODY = """        let embeds = {
            let mut pool = self.prefill_inputs.borrow_mut();
            match pool.get(&tokens) {
                Some(tensor) => {
                    let buffer = CudaBuffer::from_tensor(tensor).map_err(Error::Cuda)?;
                    buffer
                        .copy_from_host(&bytes)
                        .map_err(|e| Error::Other(format!("prefill input upload: {e}")))?;
                    tensor.clone()
                }
                None => {
                    let host = Tensor::from_bf16(Shape::new(vec![tokens, TXT_HIDDEN]), values)
                        .map_err(|e| Error::Other(format!("prefill host tensor: {e}")))?;
                    let tensor = transfers::to_cuda(&host, self.device_id())
                        .map_err(|e| Error::Other(format!("prefill upload: {e}")))?;
                    pool.insert(tokens, tensor.clone());
                    tensor
                }
            }
        };
        self.prefill(&embeds, stages)"""

NEW_BODY = """        // One fixed-address buffer for every prompt length. Only rows
        // `0..tokens` are written and only those rows are read (the prefill
        // workspace is trimmed to `tokens`), so stale rows above never matter.
        let capacity = super::decoder::PREFILL_CAPACITY.max(tokens);
        let full = {
            let mut slot = self.prefill_inputs.borrow_mut();
            let reuse = matches!(slot.as_ref(), Some((have, _)) if *have >= tokens);
            if !reuse {
                let host = Tensor::from_bf16(
                    Shape::new(vec![capacity, TXT_HIDDEN]),
                    vec![bf16::ZERO; capacity * TXT_HIDDEN],
                )
                .map_err(|e| Error::Other(format!("prefill host tensor: {e}")))?;
                let tensor = transfers::to_cuda(&host, self.device_id())
                    .map_err(|e| Error::Other(format!("prefill upload: {e}")))?;
                *slot = Some((capacity, tensor));
            }
            let (_, tensor) = slot.as_ref().expect("initialized above");
            let buffer = CudaBuffer::from_tensor(tensor).map_err(Error::Cuda)?;
            buffer
                .copy_from_host(&bytes)
                .map_err(|e| Error::Other(format!("prefill input upload: {e}")))?;
            tensor.clone()
        };
        let embeds = view_rows(&full, 0, tokens, TXT_HIDDEN)?;
        self.prefill(&embeds, stages)"""

for old, new, label in (
    (OLD_FIELD, NEW_FIELD, "field"),
    (OLD_INIT, NEW_INIT, "init"),
    (OLD_BODY, NEW_BODY, "body"),
):
    if old not in text:
        print("ANCHOR NOT FOUND: " + label, file=sys.stderr)
        print(old[:200], file=sys.stderr)
        sys.exit(1)
    text = text.replace(old, new, 1)

open(MODEL, "w", encoding="utf-8").write(text)
print("patched model.rs")
