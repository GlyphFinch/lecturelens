"""Official DeepSeek tool requests must not inherit its thinking-mode default."""

import json

import httpx
import pytest

from lecturelens_agent.study.acceptance_cost import (
    DEVELOPMENT_AGENT,
    P10_AGENT,
    PHASE0_AGENT,
    STEP6_AGENT,
    CostDenied,
    verify_development_agent,
    verify_p10_agent,
)
from lecturelens_agent.study.provider import ChatProvider

TOOL = {
    "type": "function",
    "function": {
        "name": "connection_check",
        "parameters": {"type": "object", "properties": {"ok": {"type": "boolean"}}},
    },
}
RESPONSE = {
    "choices": [
        {
            "message": {
                "tool_calls": [
                    {
                        "type": "function",
                        "function": {
                            "name": "connection_check",
                            "arguments": '{"ok":true}',
                        },
                    }
                ]
            }
        }
    ],
}


def transport(monkeypatch, handler):
    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))


@pytest.mark.parametrize("model", ["deepseek-flash", "deepseek-v4-pro"])
@pytest.mark.parametrize(
    "url", ["https://api.deepseek.com", "https://api.deepseek.com/v1", "https://api.deepseek.com/v1/"]
)
@pytest.mark.parametrize("output_limit", [300, 900])
def test_official_tool_requests_disable_thinking_without_changing_budgets(
    monkeypatch, model, url, output_limit
):
    def handler(request):
        payload = json.loads(request.content)
        if payload.get("thinking") != {"type": "disabled"}:
            return httpx.Response(400, json={"error": {"code": "invalid_tool_choice"}})
        assert payload["tool_choice"] == "required"
        assert payload["max_tokens"] == output_limit
        assert payload["parallel_tool_calls"] is False
        assert payload["tools"] == [TOOL]
        assert request.extensions["timeout"]["read"] == 10
        return httpx.Response(200, json=RESPONSE)

    transport(monkeypatch, handler)
    result = ChatProvider(base_url=url, model=model, api_key="")._request([], [TOOL], 10, output_limit)
    assert result["calls"] == [{"name": "connection_check", "arguments": {"ok": True}}]


@pytest.mark.parametrize(
    "url,model",
    [
        ("https://api.deepseek.com.evil.example", "deepseek-flash"),
        ("https://third-party.example/v1", "deepseek-flash"),
        ("http://127.0.0.1:8091/v1", "deepseek-flash"),
        ("https://api.deepseek.com/beta", "deepseek-flash"),
        ("https://api.deepseek.com:8443", "deepseek-flash"),
        ("https://api.deepseek.com", "unknown-model"),
    ],
)
def test_profile_does_not_change_other_providers_or_models(monkeypatch, url, model):
    def handler(request):
        payload = json.loads(request.content)
        assert "thinking" not in payload
        assert payload["tool_choice"] == "required"
        return httpx.Response(200, json=RESPONSE)

    transport(monkeypatch, handler)
    ChatProvider(base_url=url, model=model, api_key="")._request([], [TOOL], 10, 900)


def test_phase0_provider_change_cannot_claim_historical_p10_identity():
    # Phase 0, Step 6 and the Study budget/review/re-route/tuning/close-out identities are historical; none may claim P10.
    assert PHASE0_AGENT.startswith("phase0-integration-")
    assert STEP6_AGENT.startswith("step6-agent-lanes-")
    assert DEVELOPMENT_AGENT.startswith("study-content-")
    assert P10_AGENT == "p10-choice-review-442bb2af75c77ed1"
    verify_development_agent()
    with pytest.raises(CostDenied, match="COST_AGENT_IDENTITY_CHANGED"):
        verify_p10_agent()


def test_new_setter_reserves_output_for_the_tool_but_legacy_setters_and_solvers_keep_reasoning(monkeypatch):
    from lecturelens_agent.study.single import (
        AppliedSolution,
        CueSolution,
        DecisionCase,
        DecisionSolution,
        FocusedProblem,
        OrderedSolution,
        PracticeCase,
        SelectedProblem,
    )

    observed = []

    def handler(request):
        payload = json.loads(request.content)
        observed.append(payload)
        response = json.loads(json.dumps(RESPONSE))
        response["choices"][0]["message"]["tool_calls"][0]["function"]["name"] = payload["tools"][0][
            "function"
        ]["name"]
        return httpx.Response(200, json=response)

    transport(monkeypatch, handler)
    client = ChatProvider("https://api.deepseek.com", "deepseek-flash", "")
    for name, schema in [
        ("set_problem", DecisionCase),
        ("set_problem", PracticeCase),
        ("set_problem", FocusedProblem),
        ("set_problem", SelectedProblem),
        ("solve_problem", CueSolution),
        ("solve_problem", OrderedSolution),
        ("solve_problem", AppliedSolution),
        ("solve_problem", DecisionSolution),
    ]:
        tool = {"type": "function", "function": {"name": name, "parameters": schema.model_json_schema()}}
        client.exercise([], [tool], 10)
    newest, current, setter, *reasoning = observed
    assert newest["thinking"] == current["thinking"] and newest["tool_choice"] == "required"
    assert current["thinking"] == setter["thinking"] and current["tool_choice"] == "required"
    assert setter["tool_choice"] == "required" and setter["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in setter
    for other in reasoning:
        assert other["tool_choice"] == "auto" and other["thinking"] == {"type": "enabled"}


def test_exercise_reasoning_is_private_and_requires_a_tool(monkeypatch):
    from lecturelens_agent.study.provider import EXERCISE_OUTPUT_TOKENS, ModelResponseError

    def handler(request):
        payload = json.loads(request.content)
        assert payload["tool_choice"] == "auto" and payload["reasoning_effort"] == "low"
        assert payload["thinking"] == {"type": "enabled"}
        assert payload["max_tokens"] == EXERCISE_OUTPUT_TOKENS
        message = {"reasoning_content": "private reasoning", "content": "text"}
        if payload["messages"]:
            message.update(RESPONSE["choices"][0]["message"])
        return httpx.Response(200, json={"choices": [{"message": message}]})

    transport(monkeypatch, handler)
    client = ChatProvider("https://api.deepseek.com", "deepseek-v4-pro", "")
    result = client.exercise([{"role": "user", "content": "exercise"}], [TOOL], 10)
    assert "private reasoning" not in json.dumps(result)
    with pytest.raises(ModelResponseError, match="MODEL_TOOL_CONTRACT"):
        client.exercise([], [TOOL], 10)
