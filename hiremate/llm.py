"""Model factories: chat LLMs (provider-agnostic) and local embeddings."""

from functools import lru_cache

from langchain.chat_models import init_chat_model
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from hiremate import config


def is_anthropic(model: str) -> bool:
    return model.startswith("anthropic:") or model.startswith("claude-")


@lru_cache(maxsize=4)
def get_llm(model: str | None = None, temperature: float = 0.0) -> BaseChatModel:
    """Return a chat model from a `provider:model` string (defaults to LLM_MODEL)."""
    model = model or config.LLM_MODEL
    kwargs: dict = {"max_retries": 6}
    if is_anthropic(model):
        # Current Claude models reject sampling params; depth is controlled by `effort`.
        kwargs |= {"max_tokens": 16000, "effort": config.LLM_EFFORT}
    else:
        kwargs["temperature"] = temperature
    return init_chat_model(model, **kwargs)


def structured(llm: BaseChatModel, schema):
    """`with_structured_output` that works across providers.

    Claude Opus 5.5 / Sonnet 5.5 reject *forced* tool calls, so for Anthropic we use the
    native structured-outputs API (`json_schema`) instead of the forced-tool default.
    """
    name = getattr(llm, "model", "") or getattr(llm, "model_name", "")
    if is_anthropic(str(name)):
        return llm.with_structured_output(schema, method="json_schema")
    return llm.with_structured_output(schema)


def get_supervisor_llm() -> BaseChatModel:
    return get_llm(config.SUPERVISOR_MODEL)


class FastEmbedEmbeddings(Embeddings):
    """Minimal LangChain wrapper around FastEmbed (ONNX, CPU, no API key)."""

    def __init__(self, model_name: str):
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [vec.tolist() for vec in self._model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()


@lru_cache(maxsize=1)
def get_embeddings() -> Embeddings:
    return FastEmbedEmbeddings(config.EMBED_MODEL)
