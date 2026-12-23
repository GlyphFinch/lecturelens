"""The single-call wire contract for the experimental Tutor."""

import asyncio
import hashlib
import json
import re
import time
from dataclasses import dataclass

import httpx

from lecturelens_agent.study.store import StudyError

from .contracts import ABSTENTION
from .light import (
    GROUNDING,
    LESSON_GUIDE,
    LESSON_GUIDE_V3,
    LOCAL_GUIDE,
    LOCAL_GUIDE_V6,
    PASSAGE_GUIDE,
    REPLY_LIMITS,
    STEP_FIRST,
    TEACHING,
    Reply,
)

MODEL = "deepseek-flash"
MODEL_VERSION = "DeepSeek-V4.1-Flash-1017"
URL = "https://api.deepseek.com/chat/completions"
OUTPUT_TOKENS = 4096
CONTEXT_BOUND = 1_048_576
# Peak USD per million tokens converted to integer nanoUSD per token.
RATES = {"prompt_cache_hit_tokens": 6, "prompt_cache_miss_tokens": 300, "completion_tokens": 1200}
PRICE_ID = "deepseek-flash-peak-usd-2026-11-09"
RESERVE_NANO_USD = CONTEXT_BOUND * RATES["prompt_cache_miss_tokens"] + (
    OUTPUT_TOKENS * RATES["completion_tokens"]
)
JSON_INSTRUCTION = (
    '\nUse a JSON object, for example {"outcome":"answered","text":"Explanation [example_id]"}. '
    "The example id is illustrative. Use actual current Evidence ids."
)


TEXT_SYSTEM = (
    TEACHING
    + GROUNDING
    + REPLY_LIMITS
    + """Use exactly one of these plain-text forms. Write the status at the start of the first line.
When socratic is false and you can teach the topic, write answered on the first line and the teaching text next.
When socratic is true and you can guide the learner, write socratic_prompt on the first line and the guiding
question, including ? or ？, from the second line onward.
If the course evidence is insufficient to teach the requested topic, write only insufficient_evidence.
Write code, Markdown and line breaks directly in the teaching text.
"""
)


# Preserve the wire bytes used by earlier product checkpoints and authorizations.
PRODUCT_TEXT_SYSTEM_V1 = STEP_FIRST + TEXT_SYSTEM.replace(
    "If the course evidence is insufficient",
    "If the retrieved excerpts are insufficient",
)

TEXT_CONTRACT_VERSION = "tutor-text-v7"
FULL_REFUSAL = "insufficient_evidence"
ANSWERED = "answered"
SOCRATIC_PROMPT = "socratic_prompt"
REFUSAL_WITH_BODY = "TUTOR_REFUSAL_WITH_BODY"

PRODUCT_TEXT_SYSTEM_V2 = (
    f"""Tutor response contract tutor-text-v2. Choose exactly one response form.
If the retrieved excerpts cannot support the requested teaching or guidance, output only {FULL_REFUSAL}.
Full refusal takes precedence over all teaching instructions below, including steps, explanations, gap notices,
and Socratic questions. The refusal has no body, citations, or other text. It may end in one LF or CRLF.
If the excerpts support teaching and socratic is false, write {ANSWERED} on the first line.
If the excerpts support guidance and socratic is true, write {SOCRATIC_PROMPT} on the first line.
For either teaching form, put the teaching text on the following lines. In Socratic mode include ? or ？.
Write code, Markdown and line breaks directly in the teaching text. Apply the guidance below to teaching forms only.
"""
    + STEP_FIRST
    + TEACHING
    + GROUNDING
    + REPLY_LIMITS
)


_TEXT_HEADER = """Tutor response contract {version}. Use plain text.
Full refusal takes precedence. If the excerpts cannot support any requested teaching, output only insufficient_evidence.
Otherwise put answered (socratic=false) or socratic_prompt (socratic=true) alone on the first line.
Begin teaching on the next line. A Socratic question must include ? or ？.
"""
PRODUCT_TEXT_SYSTEM_V3 = _TEXT_HEADER.format(version="tutor-text-v3") + LESSON_GUIDE_V3
PRODUCT_TEXT_SYSTEM_V4 = _TEXT_HEADER.format(version="tutor-text-v4") + LESSON_GUIDE
_CITATION_GUIDE = """Every answered or socratic_prompt response must include a supporting citation, even a single question.
In Socratic mode, weave a course rule and its citation into one guiding question. Leave the inference to the learner.
Copy the exact evidence_id from this turn's current_evidence inside square brackets immediately after the rule.
Never reuse an earlier turn's label, a timestamp, a list position or a placeholder. If unsupported, refuse as above.
"""
PRODUCT_TEXT_SYSTEM_V5 = _TEXT_HEADER.format(version="tutor-text-v5") + LESSON_GUIDE + _CITATION_GUIDE
PRODUCT_TEXT_SYSTEM_V6 = (
    _TEXT_HEADER.format(version="tutor-text-v6") + LESSON_GUIDE + LOCAL_GUIDE_V6 + _CITATION_GUIDE
)
PRODUCT_TEXT_SYSTEM = (
    _TEXT_HEADER.format(version=TEXT_CONTRACT_VERSION) + LESSON_GUIDE + LOCAL_GUIDE + _CITATION_GUIDE
)
PRODUCT_PASSAGE_SYSTEM = _TEXT_HEADER.format(version="tutor-passage-v1") + PASSAGE_GUIDE + _CITATION_GUIDE


def digest(data):
    return hashlib.sha256(data).hexdigest()


def output_limit(reason):
    # In the paired-screen pilot even low effort exhausted a full output
    # allowance before giving an answer. Reserve one more such allowance
    # for reasoning within the personal session's existing token ceiling.
    return OUTPUT_TOKENS * (2 if reason else 1)


def payload(messages, *, text_reply=False, structured=False, lesson_text=False, reason=False, tools=None):
    system, user = messages
    prompt = system["content"]
    if structured:
        # The course teacher validates the raw completion against its own protocol.
        if text_reply:
            raise ValueError("Conflicting Tutor reply formats")
    elif not text_reply:
        prompt = prompt + JSON_INSTRUCTION
    elif prompt not in (
        PRODUCT_TEXT_SYSTEM_V1,
        PRODUCT_TEXT_SYSTEM_V2,
        PRODUCT_TEXT_SYSTEM_V3,
        PRODUCT_TEXT_SYSTEM_V4,
        PRODUCT_TEXT_SYSTEM_V5,
        PRODUCT_TEXT_SYSTEM_V6,
        PRODUCT_TEXT_SYSTEM,
        PRODUCT_PASSAGE_SYSTEM,
    ):
        prompt = TEXT_SYSTEM
    generation = (
        {"thinking": {"type": "enabled"}, "reasoning_effort": "low"}
        if reason
        else {"thinking": {"type": "disabled"}, "temperature": 0.2}
    )
    return json.dumps(
        {
            "model": MODEL,
            "messages": [{**system, "content": prompt}, user],
            "response_format": {"type": "text" if text_reply or lesson_text else "json_object"},
            **generation,
            **({"tools": tools} if tools else {}),
            "max_tokens": output_limit(reason),
            "stream": False,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()


def checked_usage(raw):
    fields = (*RATES, "prompt_tokens", "total_tokens")
    if not isinstance(raw, dict):
        return None
    usage = {key: raw.get(key) for key in fields}
    if any(type(value) is not int or not 0 <= value <= 2**31 - 1 for value in usage.values()):
        return None
    if (
        usage["prompt_tokens"] == 0
        or usage["prompt_tokens"] != usage["prompt_cache_hit_tokens"] + usage["prompt_cache_miss_tokens"]
        or usage["total_tokens"] != usage["prompt_tokens"] + usage["completion_tokens"]
    ):
        return None
    return usage


@dataclass(frozen=True)
class Completion:
    usage: dict | None
    response_sha256: str
    fingerprint: str | None = None
    provider_id: str | None = None
    reply: dict | None = None
    error: str | None = None
    raw_content: str | None = None
    protocol_failure_subtype: str | None = None


def safe_id(value):
    return value if isinstance(value, str) and re.fullmatch(r"[\w.-]{1,128}", value, re.ASCII) else None


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON member")
    return result


class RefusalWithBody(ValueError):
    pass


def parse_text(content):
    """Parse the tutor-text-v2 forms with the original permitted line endings."""
    if not isinstance(content, str):
        raise ValueError("Expected text")
    if content in {FULL_REFUSAL, FULL_REFUSAL + "\n", FULL_REFUSAL + "\r\n"}:
        return Reply(outcome=FULL_REFUSAL, text=ABSTENTION)
    outcome, _, text = content.partition("\n")
    outcome = outcome.removesuffix("\r")
    if outcome == FULL_REFUSAL and text.strip():
        raise RefusalWithBody
    if outcome not in {ANSWERED, SOCRATIC_PROMPT} or not text.strip() or ABSTENTION in text:
        raise ValueError("Invalid teaching frame")
    return Reply(outcome=outcome, text=text)


def _decision(message, tools):
    # A tool request is never a publishable answer. Convert exactly one
    # advertised function to the same private decision used by the journal.
    calls = message.get("tool_calls")
    if not isinstance(calls, list) or len(calls) != 1 or message.get("content") not in (None, ""):
        raise ValueError
    call = calls[0]
    if (
        not isinstance(call, dict)
        or call.get("type") != "function"
        or not isinstance(call.get("function"), dict)
    ):
        raise ValueError
    fn = call["function"]
    schema = next((t["function"] for t in tools if t["function"]["name"] == fn.get("name")), None)
    if not schema or not isinstance(fn.get("arguments"), str):
        raise ValueError
    args = json.loads(fn["arguments"], object_pairs_hook=unique_object)
    (field,) = schema["parameters"]["required"]
    if not isinstance(args, dict) or set(args) != {field}:
        raise ValueError
    return json.dumps({fn["name"]: args[field]}, allow_nan=False)


def parse(body, *, text_reply=False, structured=False, reason=False, tools=None):
    response_hash = digest(body)
    try:
        envelope = json.loads(body, object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        envelope = None
    if not isinstance(envelope, dict):
        return Completion(None, response_hash, error="TUTOR_FLASH_INVALID_ENVELOPE")
    usage = checked_usage(envelope.get("usage"))
    fingerprint = safe_id(envelope.get("system_fingerprint"))
    provider_id = safe_id(envelope.get("id"))
    result = (usage, response_hash, fingerprint, provider_id)
    if usage is None:
        return Completion(*result, error="TUTOR_FLASH_USAGE_UNKNOWN")
    if envelope.get("model") != MODEL or not fingerprint or not provider_id:
        return Completion(*result, error="TUTOR_FLASH_IDENTITY_CHANGED")
    if usage["prompt_tokens"] > CONTEXT_BOUND or usage["completion_tokens"] > output_limit(reason):
        return Completion(*result, error="TUTOR_FLASH_USAGE_OVERRUN")
    choices = envelope.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        return Completion(*result, error="TUTOR_FLASH_INVALID_ENVELOPE")
    choice = choices[0]
    message = choice.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    raw = {}
    if isinstance(content, str):
        raw["raw_content"] = content[:16384].encode("utf-8", "replace").decode().replace("\x00", "\ufffd")
    if choice.get("finish_reason") == "length":
        return Completion(*result, error="TUTOR_FLASH_TRUNCATED", **raw)
    if structured and tools and choice.get("finish_reason") == "tool_calls":
        if not usage["completion_tokens"]:
            return Completion(
                None, response_hash, fingerprint, provider_id, error="TUTOR_FLASH_USAGE_UNKNOWN"
            )
        try:
            if not isinstance(message, dict) or message.get("refusal"):
                raise ValueError
            # Each next decision is a fresh request built from validated
            # observations. Never persist or replay provider thinking.
            thinking = message.get("reasoning_content")
            if thinking is not None and (not isinstance(thinking, str) or (thinking and not reason)):
                raise ValueError
            return Completion(*result, raw_content=_decision(message, tools))
        except (ValueError, RecursionError):
            return Completion(*result, error="TUTOR_PROTOCOL_FAILURE")
    if choice.get("finish_reason") != "stop":
        return Completion(*result, error="TUTOR_FLASH_INTERRUPTED", **raw)
    if not isinstance(message, dict) or message.get("tool_calls"):
        return Completion(*result, error="TUTOR_FLASH_INVALID_ENVELOPE")
    # Reasoning consumes the same output budget. Only the final answer may
    # enter a checkpoint, including on a failed or cancelled generation.
    reasoning = message.get("reasoning_content")
    if reasoning is not None and (not isinstance(reasoning, str) or (reasoning and not reason)):
        return Completion(*result, error="TUTOR_FLASH_INVALID_ENVELOPE")
    if isinstance(content, str) and not content.strip():
        return Completion(*result, error="TUTOR_FLASH_BLANK")
    if usage["completion_tokens"] == 0:
        return Completion(None, response_hash, fingerprint, provider_id, error="TUTOR_FLASH_USAGE_UNKNOWN")
    if structured:
        # Settle the response even when the course-specific validator rejects it.
        if message.get("refusal") or not isinstance(content, str) or "\x00" in content:
            return Completion(*result, error="TUTOR_PROTOCOL_FAILURE")
        try:
            content.encode("utf-8")
        except UnicodeError:
            return Completion(*result, error="TUTOR_PROTOCOL_FAILURE")
        return Completion(*result, raw_content=content)
    error = "TUTOR_PROTOCOL_FAILURE" if text_reply else "TUTOR_FLASH_INVALID_JSON"
    try:
        if text_reply and message.get("refusal"):
            raise ValueError("Provider refusal")
        reply = (
            parse_text(content)
            if text_reply
            else Reply.model_validate(json.loads(content, object_pairs_hook=unique_object))
        ).model_dump()
        for key in ("text", "focus"):
            reply[key].encode("utf-8")
            if "\x00" in reply[key]:
                raise ValueError("Invalid JSONB text")
    except RefusalWithBody:
        return Completion(*result, error=error, protocol_failure_subtype=REFUSAL_WITH_BODY, **raw)
    except (ValueError, TypeError, RecursionError):
        return Completion(*result, error=error, **raw)
    return Completion(*result, reply=reply, raw_content=content if text_reply else None)


class FlashProvider:
    def __init__(self, api_key, *, transport=None, observer=None, text_reply=False, structured=False):
        if not api_key or not re.fullmatch(r"[!-~]{1,512}", api_key):
            raise RuntimeError("TUTOR_FLASH_KEY_REQUIRED")
        self._key = api_key
        self._transport = transport
        self._observer = observer
        self._text_reply = text_reply
        self._structured = structured

    @property
    def offline(self):
        return self._transport is not None

    @property
    def text_reply(self):
        return self._text_reply

    def request_body(self, messages):
        return payload(messages, text_reply=self._text_reply, structured=self._structured)

    def complete(self, body, timeout):
        if self._observer is not None:
            if self._key.encode() in body:
                raise StudyError("TUTOR_FLASH_SECRET_IN_REQUEST")
            deadline = time.monotonic() + timeout
            self._observer(body)
            timeout = deadline - time.monotonic()
            if timeout <= 0:
                raise StudyError("TUTOR_FLASH_TIMEOUT")
        return asyncio.run(self._complete(body, timeout))

    async def _complete(self, body, timeout):
        headers = {
            "Authorization": "Bearer " + self._key,
            "Content-Type": "application/json",
            "Accept-Encoding": "identity",
        }
        buffer = bytearray()
        status, complete = None, False
        try:
            async with (
                asyncio.timeout(timeout),
                httpx.AsyncClient(
                    timeout=timeout, follow_redirects=False, trust_env=False, transport=self._transport
                ) as client,
                client.stream("POST", URL, content=body, headers=headers) as response,
            ):
                status = response.status_code
                if status != 200 and self._observer is None:
                    raise self.http_error(status)
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise StudyError("TUTOR_FLASH_UNEXPECTED_ENCODING")
                async for chunk in response.aiter_bytes():
                    if len(buffer) + len(chunk) > 128 * 1024:
                        raise StudyError("TUTOR_FLASH_RESPONSE_LIMIT")
                    buffer.extend(chunk)
                complete = True
                if status != 200:
                    raise self.http_error(status)
        except (TimeoutError, httpx.TimeoutException):
            raise StudyError("TUTOR_FLASH_TIMEOUT") from None
        except httpx.RequestError:
            raise StudyError("TUTOR_UNKNOWN_MODEL_OUTCOME") from None
        finally:
            if self._observer is not None:
                if self._key.encode() in buffer:
                    self._observer(body, b"", status, False)
                    raise StudyError("TUTOR_FLASH_SECRET_IN_RESPONSE")
                self._observer(body, bytes(buffer), status, complete)
        request = json.loads(body) if self._structured else {}
        reason = request.get("thinking") == {"type": "enabled"}
        return parse(
            buffer,
            text_reply=self._text_reply,
            structured=self._structured,
            reason=reason,
            tools=request.get("tools"),
        )

    @staticmethod
    def http_error(status):
        return StudyError(
            {
                429: "TUTOR_FLASH_RATE_LIMITED",
                503: "TUTOR_FLASH_UNAVAILABLE",
            }.get(status, "TUTOR_FLASH_HTTP_FAILURE")
        )
