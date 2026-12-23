"""The optional AI provider. It gets data that is already reduced, and it has no tools."""

from typing import Protocol

import anthropic
from pydantic import BaseModel, ValidationError

from app.config import Settings

TIMEOUT_SECONDS = 15.0
# Room for the model to think before it answers. The answers themselves are short.
MAX_TOKENS = 4000


class NoAnswer(Exception):
    """The provider failed, refused, or sent something that doesn't fit the schema."""


class AiProvider(Protocol):
    def ask[Answer: BaseModel](
        self, instructions: str, data: str, answer_type: type[Answer]
    ) -> Answer:
        """Return an answer that fits the type, or raise NoAnswer."""
        ...


class AnthropicProvider:
    def __init__(
        self, *, model: str, api_key: str, http_client: anthropic.DefaultHttpxClient | None = None
    ) -> None:
        self._model = model
        self._client = anthropic.Anthropic(
            api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=0, http_client=http_client
        )

    def ask[Answer: BaseModel](
        self, instructions: str, data: str, answer_type: type[Answer]
    ) -> Answer:
        try:
            response = self._client.beta.messages.parse(
                model=self._model,
                max_tokens=MAX_TOKENS,
                system=instructions,
                messages=[{"role": "user", "content": data}],
                output_config={"effort": "low"},
                output_format=answer_type,
                # Lets another Claude model answer if a safety filter stops a harmless request.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIStatusError as error:
            raise NoAnswer(f"status {error.status_code}") from error
        except anthropic.AnthropicError as error:
            raise NoAnswer(type(error).__name__) from error
        except ValidationError as error:
            raise NoAnswer("wrong format") from error
        answer = response.parsed_output
        if response.stop_reason != "end_turn" or answer is None:
            raise NoAnswer(f"stopped: {response.stop_reason}")
        return answer


def build_provider(settings: Settings) -> AiProvider | None:
    """None when AI is off, which is the default."""
    if not (settings.ai_provider and settings.ai_model and settings.ai_api_key):
        return None
    return AnthropicProvider(
        model=settings.ai_model, api_key=settings.ai_api_key.get_secret_value()
    )
