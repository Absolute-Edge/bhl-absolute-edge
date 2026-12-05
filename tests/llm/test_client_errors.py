import httpx
import ollama
import pytest

from golab.llm.client import LLMBadOutput, LLMTimeout, LLMUnavailable, OllamaLLM


class _Raising:
    def __init__(self, exc):
        self.exc = exc

    def chat(self, **kwargs):
        raise self.exc


def _llm(exc, **kwargs):
    llm = OllamaLLM(model="m", **kwargs)
    llm._client = _Raising(exc)
    return llm


def test_read_timeout_is_readable(monkeypatch):
    monkeypatch.setenv("GOLAB_LLM_TIMEOUT", "45")
    llm = _llm(httpx.ReadTimeout("timed out"))

    assert llm.timeout == 45
    with pytest.raises(LLMTimeout, match="nie odpowiedział w 45 s.*GOLAB_LLM_TIMEOUT"):
        llm.chat([{"role": "user", "content": "?"}])


def test_tool_call_parse_error_is_bad_output():
    exc = ollama.ResponseError("error parsing tool call: raw='{\"name\": \"x\"', err=unexpected end of JSON input", 500)

    with pytest.raises(LLMBadOutput, match="nie da się odczytać"):
        _llm(exc).chat([{"role": "user", "content": "?"}])


@pytest.mark.parametrize(
    "exc, fragment",
    [
        (ollama.ResponseError("model 'm' not found", 404), "ollama pull m"),
        (ollama.ResponseError("out of memory", 500), "out of memory"),
    ],
)
def test_other_ollama_errors_stay_unavailable(exc, fragment):
    with pytest.raises(LLMUnavailable, match=fragment) as err:
        _llm(exc).chat([{"role": "user", "content": "?"}])
    assert not isinstance(err.value, (LLMBadOutput, LLMTimeout))
