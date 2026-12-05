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


class _Recording:
    def __init__(self):
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(("chat", kwargs))
        raise ollama.ResponseError("stop", 500)

    def generate(self, **kwargs):
        self.calls.append(("generate", kwargs))


def test_keep_alive_and_num_ctx_from_env(monkeypatch):
    monkeypatch.setenv("GOLAB_KEEP_ALIVE", "-1")
    monkeypatch.setenv("GOLAB_NUM_CTX", "8192")
    llm = OllamaLLM(model="m")
    llm._client = _Recording()

    llm.warm_up()
    with pytest.raises(LLMUnavailable):
        llm.chat([{"role": "user", "content": "?"}])

    (_, warm), (_, chat) = llm._client.calls
    assert warm == {"model": "m", "prompt": "", "keep_alive": "-1"}
    assert chat["keep_alive"] == "-1"
    assert chat["options"] == {"temperature": 0, "num_ctx": 8192}


def test_defaults_keep_model_loaded_without_num_ctx(monkeypatch):
    monkeypatch.delenv("GOLAB_KEEP_ALIVE", raising=False)
    monkeypatch.delenv("GOLAB_NUM_CTX", raising=False)
    llm = OllamaLLM(model="m")

    assert llm.keep_alive == "30m"
    assert llm.options == {"temperature": 0}


def test_failed_warm_up_only_logs(caplog):
    llm = _llm(ollama.ResponseError("boom", 500))
    llm._client.generate = llm._client.chat

    llm.warm_up()

    assert "rozgrzewka modelu m nie powiodła się" in caplog.text
