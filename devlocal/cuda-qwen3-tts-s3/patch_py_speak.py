import io, sys

PATH = "crates/apxinf-py/src/lib.rs"
s = io.open(PATH, encoding="utf-8").read()

anchor = "    #[getter]\n    fn sample_rate(&mut self) -> PyResult<u32> {"
if s.count(anchor) != 1:
    sys.exit("anchor count %d" % s.count(anchor))

METHOD = '''    /// Native Qwen3-TTS: text -> 24 kHz mono PCM. The runtime owns its text
    /// front end (`cuda_qwen3_tts`), so the request carries text alone and the
    /// fixed voice pack is selected by name ("fixed_zh").
    #[pyo3(signature = (text, voice=None, language=None, max_seconds=None))]
    fn speak<'py>(
        &mut self,
        py: Python<'py>,
        text: &str,
        voice: Option<&str>,
        language: Option<&str>,
        max_seconds: Option<f32>,
    ) -> PyResult<PyObject> {
        let request = TtsRequest {
            text,
            seed: 0,
            sampling: TtsSampling {
                voice,
                language,
                max_seconds,
                ..Default::default()
            },
            extension: TtsExtension::None,
        };
        let audio = self
            .model
            .tts_mut()
            .map_err(runtime_err)?
            .synthesize(&request)
            .map_err(runtime_err)?;
        if audio.channels != 1 {
            return Err(PyRuntimeError::new_err(format!(
                "tts runtime returned {} channels; SpeechRunner yields mono PCM",
                audio.channels
            )));
        }
        let valid_length = audio.samples.len();
        let result = PyDict::new_bound(py);
        result.set_item("samples", audio.samples.into_pyarray_bound(py))?;
        result.set_item("sample_rate", audio.sample_rate)?;
        result.set_item("valid_length", valid_length)?;
        result.set_item("complete", audio.complete)?;
        Ok(result.into())
    }

'''

s = s.replace(anchor, METHOD + anchor)
io.open(PATH, "w", encoding="utf-8").write(s)
print("added SpeechRunner.speak")
