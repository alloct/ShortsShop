"""AI adapters. To add one, write a file with an Adapter class and list it below."""

from shorts_scout.ai.anthropic import AnthropicAdapter
from shorts_scout.ai.base import Adapter
from shorts_scout.ai.openai_compatible import OpenAICompatibleAdapter

ADAPTERS: dict[str, Adapter] = {
    "openai_compatible": OpenAICompatibleAdapter(),
    "anthropic": AnthropicAdapter(),
}
