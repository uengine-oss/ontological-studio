"""Middleware to compress conversation history before each model call.

Prevents token overflow (e.g. 57K > 32K context limit) by:
1. Truncating large tool results in older messages
2. Dropping oldest message pairs when total exceeds budget
"""

from __future__ import annotations

import logging
import os

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

logger = logging.getLogger(__name__)

# Korean text: ~2.5 chars per token (conservative)
_CHARS_PER_TOKEN = 2.5
# Max tokens for conversation history (leave room for system prompt + tools + response).
#
# 12_000 dates from a 32K-context model. It became actively harmful once skill
# detail moved out of the system prompt and into `references/*.md` that the
# agent reads: that content used to ride along for free in the system message
# and now flows through history, where it is counted and evicted.
#
# Measured on a four-article document with the old budget: compression fired 98
# times, once collapsing 17 messages to 1, and the agent — having forgotten what
# it had already done — called `schema_create_class` 39 times, `sandbox_read`
# 122 times, and `schema_group_create` 9 times for a build that needs a handful
# of each.
#
# Override with `AGENT_HISTORY_MAX_TOKENS` when running against a small-context
# model.
_MAX_HISTORY_TOKENS = int(os.environ.get("AGENT_HISTORY_MAX_TOKENS", "48000"))
# Max chars kept per tool result in older messages
_TOOL_RESULT_MAX_CHARS = 2000
_TOOL_RESULT_SUFFIX = "\n... [결과가 잘렸습니다]"
# Keep recent messages untouched (don't truncate last N messages)
_KEEP_RECENT = 4


def _estimate_tokens(text: str) -> int:
    return max(1, int(len(text) / _CHARS_PER_TOKEN))


def _msg_content(msg) -> str:
    c = msg.content
    if isinstance(c, str):
        return c
    return str(c)


def _total_tokens(msgs: list) -> int:
    return sum(_estimate_tokens(_msg_content(m)) for m in msgs)


def compress_messages(
    messages: list,
    max_tokens: int = _MAX_HISTORY_TOKENS,
    tool_max_chars: int = _TOOL_RESULT_MAX_CHARS,
    keep_recent: int = _KEEP_RECENT,
) -> list:
    """Compress a message list to fit within token budget.

    Strategy:
    1. Truncate large tool results in older messages (keep recent ones intact).
    2. Drop oldest non-human messages if still over budget.
    3. Never drop a HumanMessage, and never return an empty history.
    """
    if not messages or _total_tokens(messages) <= max_tokens:
        return messages

    # Step 1: Truncate tool results in older messages
    boundary = max(0, len(messages) - keep_recent)
    compressed = []
    for i, msg in enumerate(messages):
        if i < boundary and isinstance(msg, ToolMessage):
            content = _msg_content(msg)
            if len(content) > tool_max_chars:
                truncated = content[:tool_max_chars] + _TOOL_RESULT_SUFFIX
                compressed.append(ToolMessage(
                    content=truncated,
                    tool_call_id=msg.tool_call_id,
                    name=getattr(msg, "name", None) or "",
                ))
                continue
        compressed.append(msg)

    # Step 2: Drop oldest messages if still over budget.
    #
    # Human messages are never dropped. They carry the mission — build intent,
    # golden questions, which file to parse — and they are small next to tool
    # output. Trading them for room to keep that output means the agent loses
    # the request while keeping its own results.
    #
    # Measured before this guard existed: a build with full context read five
    # reference files, compression ran 13 messages -> 0, and the agent then
    # asked the user for the intent and golden questions it had already been
    # given. The old loop's `len(compressed) > 1` guard did not hold either,
    # because the orphan sweep below runs *after* the pop and could empty the
    # list outright.
    while _total_tokens(compressed) > max_tokens:
        index = next(
            (i for i, m in enumerate(compressed) if not isinstance(m, HumanMessage)),
            None,
        )
        if index is None:
            break  # only human messages left; nothing further is safe to drop
        removed = compressed.pop(index)
        # If we removed an AIMessage with tool_calls, also remove orphaned ToolMessages
        if isinstance(removed, AIMessage) and removed.tool_calls:
            tc_ids = {tc["id"] for tc in removed.tool_calls if "id" in tc}
            compressed = [
                m for m in compressed
                if not (isinstance(m, ToolMessage) and m.tool_call_id in tc_ids)
            ]

    # A ToolMessage whose AIMessage was dropped has no call to answer; models
    # reject the pairing, so sweep any that survived at the head.
    while compressed and isinstance(compressed[0], ToolMessage):
        compressed.pop(0)

    if not compressed:
        return messages[-1:]

    original_count = len(messages)
    final_count = len(compressed)
    if final_count < original_count:
        logger.info(
            "History compressed: %d → %d messages, ~%d tokens",
            original_count, final_count, _total_tokens(compressed),
        )

    return compressed


class HistoryCompressionMiddleware(AgentMiddleware):
    """Compress conversation history before each LLM call to prevent context overflow."""

    def __init__(self, max_tokens: int = _MAX_HISTORY_TOKENS):
        self.max_tokens = max_tokens

    def wrap_model_call(self, request, handler):
        """Compress messages in the request, then forward to the model."""
        messages = request.messages
        if messages and _total_tokens(messages) > self.max_tokens:
            compressed = compress_messages(messages, max_tokens=self.max_tokens)
            request = request.override(messages=compressed)
        return handler(request)
