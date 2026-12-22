"""Opt-in acceptance egress ledger; never installed by the application worker.

The ordinary Run token budget is unchanged. This separate, non-refundable CNY
reservation covers even unknown HTTP outcomes. Only an isolated acceptance DB
may install the singleton envelope; restarting a proxy cannot replenish it.
"""

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.types.json import Jsonb

from .call_journal import request_fingerprint
from .errors import StudyError
from .learning_scope import public_status
from .store import StudyStore
from .support_review import output_tokens

FROZEN_AGENT = "e34d8c596d74d4320ce6a224359190374520e4d3"
FROZEN_MANIFEST_SHA256 = "d94e896c768c0bf74c66b11f2105a1e541fe01f1c94ea1f14710d5c1a2777f00"
PRIOR_DEVELOPMENT_AGENT = "p3-read-review-480fc58639fd4a59"
P7_AGENT = "p7-flashcards-56df1f68a682ab00"
P9_AGENT = "p9-choice-2b5fa77bab87da38"
P10_AGENT = "p10-choice-review-442bb2af75c77ed1"
PHASE0_AGENT = "phase0-integration-9d6312fd722f6df3"
STEP6_AGENT = "step6-agent-lanes-2eed7cb6c34e7c84"
STUDY_BUDGET_AGENT = "study-budget-71b4d959dfab59a4"
STUDY_REVIEW_AGENT = "study-review-c83394880f10b710"
STUDY_REROUTE_AGENT = "study-reroute-c044bcc73f76226f"
STUDY_REROUTE2_AGENT = "study-reroute2-f3a0397cd336a660"
STUDY_REROUTE3_AGENT = "study-reroute3-f93cf8faab6862d8"
STUDY_CONTENT_GUARD_AGENT = "study-content-c3e05752ba161db0"
STUDY_ERROR_BOUNDARY_AGENT = "study-content-b3b463fe687163cb"
STUDY_EVIDENCE_TRANSPORT_AGENT = "study-content-e027ef9e7ebd4d32"
STUDY_PRACTICE_AGENT = "study-content-8ddaad8c3ac55d03"
STUDY_COACHING_AGENT = "study-content-7c989b4c751908ba"
STUDY_LESSON_AGENT = "study-content-5225aded718202df"
STUDY_REVIEW_FOCUS_AGENT = "study-content-669d030781d642e7"
STUDY_LANGUAGE_AGENT = "study-content-99b153c7511d67a0"
STUDY_STEPS_AGENT = "study-content-54fdcaf2bc8ea4f8"
STUDY_RULE_AGENT = "study-content-3bb5fd74cb6d21a9"
STUDY_TRANSFER_AGENT = "study-content-a004be1ee1138a83"
STUDY_DIAGNOSTIC_AGENT = "study-content-a3f521eabe181eea"
STUDY_SELECTION_AGENT = "study-content-af6903840bb08a07"
STUDY_STEP_SCHEMA_AGENT = "study-content-1aa30893235dacf2"
STUDY_INDEXED_INPUT_AGENT = "study-content-857d734a244d4ca5"
STUDY_CUE_LINKS_AGENT = "study-content-57f45c37d9220d0d"
DEVELOPMENT_AGENT = "study-content-1f57d7785ff240b0"
STUDY_DECISION_CASE_AGENT = "study-content-833bdc110cedec86"
STUDY_APPLICATION_AGENT = "study-content-d26cff486a48dd6b"
STUDY_ORDERED_SOURCES_AGENT = "study-content-c2bb850ff5056d1c"
PRIOR_DEVELOPMENT_MANIFEST_SHA256 = "480fc58639fd4a595fa34f6e3ae6d1e489107094da36a9cc71b9c661821fcb25"
P7_MANIFEST_SHA256 = "56df1f68a682ab001e3b0f151adf6bcfc0b953aabcf59cf64c9bb7a339e56333"
P9_MANIFEST_SHA256 = "2b5fa77bab87da3888e11b373175cf3921a08739a74dcebb46eae31982826471"
P10_MANIFEST_SHA256 = "442bb2af75c77ed1f1a0d4b858dce9b43751b5eb4e9d9e7ff5835a5609c870ab"
PHASE0_MANIFEST_SHA256 = "9d6312fd722f6df30e44090edf24d6ea22e303446fc92858d9b5108d35fb28a0"
STEP6_MANIFEST_SHA256 = "2eed7cb6c34e7c84389767cb4d54fedcc12efb0aed07d3783cccf2700f4caf4a"
STUDY_BUDGET_MANIFEST_SHA256 = "71b4d959dfab59a4c870fe0e2ab9f39db95fe4ce0e271debd84d1d836059695b"
STUDY_REVIEW_MANIFEST_SHA256 = "c83394880f10b710a8d07830193d4beeb763953ea0f3a19a802ed6d4533cf889"
STUDY_REROUTE_MANIFEST_SHA256 = "c044bcc73f76226f7ae74f77e83276dbe11421959954729e4b488ad2f9a1ee68"
STUDY_REROUTE2_MANIFEST_SHA256 = "f3a0397cd336a6601f24a2c2ea20ed756e2c8ae337c407520867cb517ba70cf2"
STUDY_REROUTE3_MANIFEST_SHA256 = "f93cf8faab6862d8544e834d7745f8e246739cce662f53cc3132bc8f4696331b"
STUDY_CONTENT_MANIFEST_SHA256 = "2131d025b61561e5c63a6c59dc17078fb07eb112062501a48669776708d0efbf"
STUDY_CONTENT_GUARD_MANIFEST_SHA256 = "c3e05752ba161db00a8b5468b496261f72050be96a93d0814fb6dd4a192bcaf0"
STUDY_ERROR_BOUNDARY_MANIFEST_SHA256 = "b3b463fe687163cbacf7dc02d5a100c785b8fd53b37a466c9c3ca5c26d3d6ac9"
STUDY_EVIDENCE_TRANSPORT_MANIFEST_SHA256 = "e027ef9e7ebd4d32d7a007632c2f49a582250c8f7d0b3f112cc557a55e46634f"
STUDY_TRIAL_MANIFEST_SHA256 = "ca1fc926076fdd468f90769e352f2103a0697a1c6a3f384d385c49781df1f8cb"
STUDY_COACHING_MANIFEST_SHA256 = "7c989b4c751908ba7ed537f505246f8e3903f7e7690790447b2599280521d138"
STUDY_LESSON_MANIFEST_SHA256 = "5225aded718202df6c3509e0c8f6aea180d3dabb011dcf34b6507bbdbc004b63"
STUDY_REVIEW_FOCUS_MANIFEST_SHA256 = "669d030781d642e7c85cf45f31a3dfa6c0604ae8dc9bd009d6ad866acf17c322"
STUDY_LANGUAGE_MANIFEST_SHA256 = "99b153c7511d67a0c6889302a2b136e0d6bdd5b6c7bc577f38175b245082b6c2"
STUDY_STEPS_MANIFEST_SHA256 = "54fdcaf2bc8ea4f82933fbc0aa457fc66e0d70e7916a618953be272803662850"
STUDY_RULE_MANIFEST_SHA256 = "3bb5fd74cb6d21a91886405718c74e2322979eb2a69f22f1a2cee58e1db25bb3"
STUDY_TRANSFER_MANIFEST_SHA256 = "a004be1ee1138a83b57eec5e3b657144c727b3efc47d4274176c68f52cf07ada"
STUDY_DIAGNOSTIC_MANIFEST_SHA256 = "a3f521eabe181eea5bdd5f586f8a260b230a36acd704786c3a8fc31d3e74d2e5"
STUDY_SELECTION_MANIFEST_SHA256 = "af6903840bb08a0749bfdadb74f17baf3ba34e42569b59b3dba64143f2ca7d06"
STUDY_STEP_SCHEMA_MANIFEST_SHA256 = "1aa30893235dacf26e552bda7d5ad67de5b08a1382a311ad40e777bd3a4d023c"
STUDY_PROBE_MANIFEST_SHA256 = "aaf971f2d8f774dc571e342b414deb43867ef5e019a9f2866713b35b2a83a6dd"
STUDY_INDEXED_INPUT_MANIFEST_SHA256 = "857d734a244d4ca521003a410fc35d34d1664e4b5508dccffd3203529d509614"
STUDY_CUE_LINKS_MANIFEST_SHA256 = "57f45c37d9220d0de66285d35c3dce5c7df6a839daa28087aa58b65fd759e365"
STUDY_CODE_QUOTE_MANIFEST_SHA256 = "f5a2476ce8781301385f7e445f4fb4a653a643ff9cb7de5dac2837f12692e713"
STUDY_ORDERED_MANIFEST_SHA256 = "0371d48844aae13bbe7a211a45f7c077d24fc1a52619fd5559b97854fd4ec387"
STUDY_LITERAL_MANIFEST_SHA256 = "46de0dee1cad0a2dbe7313cf02225544873fab5badb951c9001a70b1586349fc"
STUDY_ADDRESSED_MANIFEST_SHA256 = "72db8ac06543a22a940f845648bbbe8be7a306845c2b6942f69ae2f2e75e19ad"
DEVELOPMENT_MANIFEST_SHA256 = "1f57d7785ff240b05ce2fd29cb0106ca07d3f7838b892840bc105a4b042d98c7"
STUDY_DECISION_CASE_MANIFEST_SHA256 = "833bdc110cedec86204a03c1e60a8ddd70a93681376e7b5ca2e6f9b9989d1d2f"
STUDY_APPLICATION_MANIFEST_SHA256 = "d26cff486a48dd6bc4a33f95496207959ce1171605283dfd19ed789a53f9fa8b"
STUDY_ORDERED_SOURCES_MANIFEST_SHA256 = "c2bb850ff5056d1cd722180df27b5b5e9995db331adeb267c67e7be0af9ffa19"
STUDY_PRACTICE_MANIFEST_SHA256 = "8ddaad8c3ac55d0343f93e9a82305aefab0133694542e799162be63c61ee9ac1"
UPSTREAM = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"
MAX_BODY = 65_536
INPUT_TOKEN_CEILING = 1_048_576
INPUT_MICRO_CNY = 2
OUTPUT_MICRO_CNY = 8
PRICE_SOURCE = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"
NO_PROVIDER_CREDENTIAL = "provider-key-held-only-by-acceptance-egress"

SCHEMA = """
CREATE TABLE IF NOT EXISTS acceptance_cost_envelope (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    policy jsonb NOT NULL, policy_hash text NOT NULL,
    reserved_micro_cny bigint NOT NULL DEFAULT 0 CHECK (reserved_micro_cny >= 0),
    calls integer NOT NULL DEFAULT 0 CHECK (calls >= 0), blocked_code text,
    practice_run text UNIQUE, feedback_run text UNIQUE
);
CREATE TABLE IF NOT EXISTS acceptance_cost_call (
    run_id text NOT NULL, operation_key text NOT NULL, purpose text NOT NULL,
    wire_sha256 text NOT NULL, input_bytes integer NOT NULL, output_tokens integer NOT NULL,
    reserved_micro_cny bigint NOT NULL, state text NOT NULL,
    provider_usage jsonb, usage_peak_upper_micro_cny bigint,
    provider_billed_micro_cny bigint, error_code text,
    created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz,
    PRIMARY KEY (run_id,operation_key)
);
CREATE TABLE IF NOT EXISTS acceptance_cost_event (
    sequence bigserial PRIMARY KEY, code text NOT NULL, run_id text,
    created_at timestamptz NOT NULL DEFAULT now()
);
"""


class CostDenied(StudyError):
    pass


@dataclass(frozen=True)
class DispatchWindow:
    deadline: datetime
    monotonic_deadline: float

    @classmethod
    def until(cls, deadline, maximum):
        # Capture before commit so DB/adapter delays consume the same window.
        # A wall-clock rollback must not grant additional execution time.
        tick = time.monotonic()
        remaining = min(maximum, (deadline - datetime.now(timezone.utc)).total_seconds())
        return cls(deadline, tick + remaining)

    def remaining(self):
        return min(
            (self.deadline - datetime.now(timezone.utc)).total_seconds(),
            self.monotonic_deadline - time.monotonic(),
        )


def _verify_agent(package, manifest_name, manifest_sha256):
    package = Path(package) if package is not None else Path(__file__).resolve().parent.parent
    raw = Path(__file__).with_name(manifest_name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest_sha256:
        raise CostDenied("COST_AGENT_MANIFEST_CHANGED")
    manifest = json.loads(raw)
    excluded = {"study/acceptance_cost.py", "study/acceptance_egress.py"}
    modules = {str(path.relative_to(package)) for path in package.rglob("*.py")}
    if modules - excluded != set(manifest):
        raise CostDenied("COST_AGENT_IDENTITY_CHANGED")
    if any(
        not (package / path).is_file()
        or hashlib.sha256((package / path).read_bytes()).hexdigest() != expected
        for path, expected in manifest.items()
    ):
        raise CostDenied("COST_AGENT_IDENTITY_CHANGED")
    return len(manifest)


def verify_frozen_agent(package=None):
    """Historical 56-module identity only; P3 mixed/new sources must fail."""
    return _verify_agent(package, "acceptance_agent_manifest.json", FROZEN_MANIFEST_SHA256)


def verify_p7_agent(package=None):
    """Historical P7 identity only; later practice runtimes must fail."""
    return _verify_agent(package, "p7_agent_manifest.json", P7_MANIFEST_SHA256)


def verify_p9_agent(package=None):
    """Historical P9 identity only; later review runtimes must fail."""
    return _verify_agent(package, "p9_agent_manifest.json", P9_MANIFEST_SHA256)


def verify_p10_agent(package=None):
    """Historical P10 identity only; provider compatibility changes must fail."""
    return _verify_agent(package, "p10_agent_manifest.json", P10_MANIFEST_SHA256)


def verify_phase0_agent(package=None):
    """Historical Phase 0 identity only; the Step 6 lanes runtime must fail."""
    return _verify_agent(package, "phase0_agent_manifest.json", PHASE0_MANIFEST_SHA256)


def verify_step6_agent(package=None):
    """Historical Step 6 lanes identity only; the Study budget runtime must fail."""
    return _verify_agent(package, "step6_agent_manifest.json", STEP6_MANIFEST_SHA256)


def verify_study_budget_agent(package=None):
    """Historical Study reservation-budget identity only; the review-repair runtime must fail."""
    return _verify_agent(package, "study_budget_agent_manifest.json", STUDY_BUDGET_MANIFEST_SHA256)


def verify_study_review_agent(package=None):
    """Historical Study review/repair identity only; the template re-route runtime must fail."""
    return _verify_agent(package, "study_review_agent_manifest.json", STUDY_REVIEW_MANIFEST_SHA256)


def verify_study_reroute_agent(package=None):
    """Historical template re-route identity (9691bb3) only; the tuned runtime must fail."""
    return _verify_agent(package, "study_reroute_agent_manifest.json", STUDY_REROUTE_MANIFEST_SHA256)


def verify_study_reroute2_agent(package=None):
    """Historical re-route tuning identity (7f97823) only; the review close-out runtime must fail."""
    return _verify_agent(package, "study_reroute2_agent_manifest.json", STUDY_REROUTE2_MANIFEST_SHA256)


def verify_study_reroute3_agent(package=None):
    """Historical review close-out identity (baea8b9) only; the content-quality runtime must fail."""
    return _verify_agent(package, "study_reroute3_agent_manifest.json", STUDY_REROUTE3_MANIFEST_SHA256)


def verify_study_content_agent(package=None):
    """Historical T2/T3 content-quality identity."""
    return _verify_agent(package, "study_content_agent_manifest.json", STUDY_CONTENT_MANIFEST_SHA256)


def verify_study_content_guard_agent(package=None):
    """Historical Study candidate with template and abstention guards."""
    return _verify_agent(
        package, "study_content_guard_agent_manifest.json", STUDY_CONTENT_GUARD_MANIFEST_SHA256
    )


def verify_study_error_boundary_agent(package=None):
    """Historical Study candidate with a storage-independent error type."""
    return _verify_agent(
        package, "study_error_boundary_agent_manifest.json", STUDY_ERROR_BOUNDARY_MANIFEST_SHA256
    )


def verify_study_evidence_transport_agent(package=None):
    """Historical Study candidate with transport-independent Evidence validation."""
    return _verify_agent(
        package, "study_evidence_transport_agent_manifest.json", STUDY_EVIDENCE_TRANSPORT_MANIFEST_SHA256
    )


def verify_study_trial_agent(package=None):
    """Historical paired trial, before variable-length practice and scoped receipts."""
    return _verify_agent(package, "study_trial_agent_manifest.json", STUDY_TRIAL_MANIFEST_SHA256)


def verify_study_practice_agent(package=None):
    """Historical single exercise coaching before the learner inference prompt."""
    return _verify_agent(package, "study_practice_agent_manifest.json", STUDY_PRACTICE_MANIFEST_SHA256)


def verify_study_coaching_agent(package=None):
    """Historical single coaching and practice before explicit array examples."""
    return _verify_agent(package, "study_coaching_agent_manifest.json", STUDY_COACHING_MANIFEST_SHA256)


def verify_study_lesson_agent(package=None):
    """Historical scoped exercises before explicit review reminders."""
    return _verify_agent(package, "study_lesson_agent_manifest.json", STUDY_LESSON_MANIFEST_SHA256)


def verify_study_review_focus_agent(package=None):
    """Historical opt-in feedback reminders before language-directed exercises."""
    return _verify_agent(
        package, "study_review_focus_agent_manifest.json", STUDY_REVIEW_FOCUS_MANIFEST_SHA256
    )


def verify_study_language_agent(package=None):
    """Language-aware single exercises before per-step evidence."""
    return _verify_agent(package, "study_language_agent_manifest.json", STUDY_LANGUAGE_MANIFEST_SHA256)


def verify_study_steps_agent(package=None):
    """Step references before independent method quotations."""
    return _verify_agent(package, "study_steps_agent_manifest.json", STUDY_STEPS_MANIFEST_SHA256)


def verify_study_rule_agent(package=None):
    """The solver previously received only the setter's references."""
    return _verify_agent(package, "study_rule_agent_manifest.json", STUDY_RULE_MANIFEST_SHA256)


def verify_study_transfer_agent(package=None):
    """Independent solution evidence before diagnostic checks of proposed inputs."""
    return _verify_agent(package, "study_transfer_agent_manifest.json", STUDY_TRANSFER_MANIFEST_SHA256)


def verify_study_diagnostic_agent(package=None):
    """Diagnostic checks before citations could span the full selection."""
    return _verify_agent(package, "study_diagnostic_agent_manifest.json", STUDY_DIAGNOSTIC_MANIFEST_SHA256)


def verify_study_selection_agent(package=None):
    """Authorized multi-page exercise evidence before schema-based demo step selection."""
    return _verify_agent(package, "study_selection_agent_manifest.json", STUDY_SELECTION_MANIFEST_SHA256)


def verify_study_step_schema_agent(package=None):
    """Verify the selected-step schema before the diagnostic probe revision."""
    return _verify_agent(package, "study_step_schema_agent_manifest.json", STUDY_STEP_SCHEMA_MANIFEST_SHA256)


def verify_study_probe_agent(package=None):
    """Verify the original paired diagnostic before indexed reads."""
    return _verify_agent(package, "study_diagnostic_probe_agent_manifest.json", STUDY_PROBE_MANIFEST_SHA256)


def verify_study_indexed_input_agent(package=None):
    """Verify indexed reads before solver-selected original cue links."""
    return _verify_agent(
        package, "study_indexed_input_agent_manifest.json", STUDY_INDEXED_INPUT_MANIFEST_SHA256
    )


def verify_study_cue_links_agent(package=None):
    """Verify the original two-field cue protocol before ordered source links."""
    return _verify_agent(package, "study_cue_links_agent_manifest.json", STUDY_CUE_LINKS_MANIFEST_SHA256)


def verify_study_ordered_sources_agent(package=None):
    return _verify_agent(
        package, "study_ordered_sources_agent_manifest.json", STUDY_ORDERED_SOURCES_MANIFEST_SHA256
    )


def verify_study_application_agent(package=None):
    return _verify_agent(package, "study_application_agent_manifest.json", STUDY_APPLICATION_MANIFEST_SHA256)


def verify_study_decision_case_agent(package=None):
    return _verify_agent(
        package, "study_decision_case_agent_manifest.json", STUDY_DECISION_CASE_MANIFEST_SHA256
    )


def verify_study_code_quote_agent(package=None):
    return _verify_agent(package, "study_code_quote_agent_manifest.json", STUDY_CODE_QUOTE_MANIFEST_SHA256)


def verify_study_ordered_agent(package=None):
    return _verify_agent(package, "study_ordered_agent_manifest.json", STUDY_ORDERED_MANIFEST_SHA256)


def verify_study_literal_agent(package=None):
    return _verify_agent(package, "study_literal_agent_manifest.json", STUDY_LITERAL_MANIFEST_SHA256)


def verify_study_addressed_agent(package=None):
    return _verify_agent(package, "study_addressed_agent_manifest.json", STUDY_ADDRESSED_MANIFEST_SHA256)


def verify_development_agent(package=None):
    """Current Study candidate with independently testable tool-call decisions."""
    return _verify_agent(package, "study_anchor_agent_manifest.json", DEVELOPMENT_MANIFEST_SHA256)


@dataclass(frozen=True)
class CostPolicy:
    session_id: str
    verified_at: str
    expires_at: str
    # This aligned entry is offline-only. Historical live policy fields remain
    # parseable but cannot activate any real sender.
    mode: str = "fake"
    authorization_id: str | None = None
    budget_micro_cny: int = 20_000_000
    max_calls: int = 12
    candidate_sha: str = DEVELOPMENT_AGENT

    def validate(self):
        start = datetime.fromisoformat(self.verified_at)
        end = datetime.fromisoformat(self.expires_at)
        if (
            not start.tzinfo
            or not end.tzinfo
            or not start <= datetime.now(timezone.utc) < end <= start + timedelta(hours=24)
            or self.mode != "fake"
            or self.authorization_id is not None
            or self.candidate_sha != DEVELOPMENT_AGENT
            or type(self.budget_micro_cny) is not int
            or not 0 < self.budget_micro_cny <= 20_000_000
            or type(self.max_calls) is not int
            or not 0 < self.max_calls <= 12
        ):
            raise CostDenied("COST_POLICY_INVALID_OR_EXPIRED")


def worker_snapshot(_owner):
    # An isolated StudyStore uses this resolver instead of personal model
    # bindings. The worker's DB/key material cannot authenticate at DeepSeek.
    return {
        role: {
            "base_url": "https://api.deepseek.com",
            "model": MODEL,
            "version": 1,
            "connection_id": None,
            "name": "Isolated acceptance Flash",
            "credential": NO_PROVIDER_CREDENTIAL,
        }
        for role in ("decision", "review")
    }


def allowed_route(url):
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.netloc.lower() in {"api.deepseek.com", "api.deepseek.com:443"}
        and parsed.path.rstrip("/") in {"", "/v1"}
        and not parsed.query
        and not parsed.fragment
    )


def routes(config):
    if not isinstance(config, dict) or set(config) != {"decision", "review"}:
        raise CostDenied("COST_ROUTE_REQUIRED")
    public = {}
    for role, route in config.items():
        if (
            not isinstance(route, dict)
            or route.get("model") != MODEL
            or not isinstance(route.get("base_url"), str)
            or not allowed_route(route.get("base_url", ""))
        ):
            raise CostDenied("COST_ROUTE_NOT_ALLOWED")
        if route.get("credential") != NO_PROVIDER_CREDENTIAL:
            raise CostDenied("COST_WORKER_CREDENTIAL_NOT_ISOLATED")
        public[role] = {k: route.get(k) for k in ("base_url", "model", "version", "connection_id")}
    return public


def wire_body(raw):
    if len(raw) > MAX_BODY:
        raise CostDenied("COST_INPUT_LIMIT")
    try:
        body = json.loads(raw)
        allowed = {
            "model",
            "messages",
            "tools",
            "tool_choice",
            "parallel_tool_calls",
            "temperature",
            "max_tokens",
            "thinking",
        }
        if (
            not isinstance(body, dict)
            or set(body) - allowed
            or body.get("model") != MODEL
            or body.get("thinking", {"type": "disabled"}) != {"type": "disabled"}
            or body.get("tool_choice") != "required"
            or body.get("parallel_tool_calls") is not False
            or type(body.get("temperature")) not in (int, float)
            or body.get("temperature") not in (0, 0.2)
            or type(body.get("max_tokens")) is not int
            or not 1 <= body["max_tokens"] <= 1200
            or not isinstance(body["messages"], list)
            or not 1 <= len(body["messages"]) <= 128
            or any(
                not isinstance(m, dict)
                or m.get("role") not in {"system", "user", "assistant", "tool"}
                or not (
                    isinstance(m.get("content"), str)
                    or (
                        m.get("role") == "assistant"
                        and m.get("content") is None
                        and isinstance(m.get("tool_calls"), list)
                    )
                )
                or set(m) - {"role", "content", "tool_calls", "tool_call_id"}
                for m in body["messages"]
            )
            or not isinstance(body["tools"], list)
            or not 1 <= len(body["tools"]) <= 16
            or any(t.get("type") != "function" or set(t) != {"type", "function"} for t in body["tools"])
        ):
            raise CostDenied("COST_REQUEST_NOT_ALLOWED")
        # The frozen client calls a local URL and so does not add the official
        # endpoint-specific flag. Only this flag is added before official egress.
        body["thinking"] = {"type": "disabled"}
        packed = json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise CostDenied("COST_REQUEST_NOT_ALLOWED") from None
    if len(packed) > MAX_BODY:
        raise CostDenied("COST_INPUT_LIMIT")
    return body, packed


class CostLedger:
    def __init__(self, dsn):
        config = conninfo_to_dict(dsn)
        if (
            config.get("host") != "127.0.0.1"
            or config.get("hostaddr") not in (None, "127.0.0.1")
            or config.get("service")
            or config.get("dbname") not in {"lecturelens_agent_test", "lecturelens_agent_acceptance"}
            or not 20_000 <= int(config.get("port", "0")) < 32_768
        ):
            raise CostDenied("COST_ISOLATED_DATABASE_REQUIRED")
        # libpq can route using hostaddr/PGHOSTADDR instead of host. An explicit
        # address also overrides inherited environment/service defaults.
        self.store = StudyStore(
            make_conninfo(
                dsn,
                hostaddr="127.0.0.1",
                options=config.get("options", "") + " -csynchronous_commit=on",
            )
        )

    def install(self, policy):
        verify_development_agent()
        policy.validate()
        value = asdict(policy)
        fingerprint = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
        with self.store.connect() as conn:
            if conn.execute("SHOW fsync").fetchone()["fsync"] != "on":
                raise CostDenied("COST_DURABLE_DATABASE_REQUIRED")
            conn.execute("SELECT pg_advisory_xact_lock(7812259)")
            conn.execute(SCHEMA)
            conn.execute(
                "INSERT INTO acceptance_cost_envelope(policy,policy_hash) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (Jsonb(value), fingerprint),
            )
            prior = conn.execute("SELECT policy_hash FROM acceptance_cost_envelope").fetchone()
            if prior["policy_hash"] != fingerprint:
                raise CostDenied("COST_ENVELOPE_ALREADY_FROZEN")

    def snapshot(self):
        with self.store.connect() as conn:
            envelope = conn.execute("SELECT * FROM acceptance_cost_envelope").fetchone()
            calls = conn.execute("SELECT * FROM acceptance_cost_call ORDER BY created_at").fetchall()
            events = conn.execute(
                "SELECT code,run_id FROM acceptance_cost_event ORDER BY sequence"
            ).fetchall()
        return {"envelope": envelope, "calls": calls, "events": events}

    @staticmethod
    def _denial(conn, code, run_id):
        conn.execute("INSERT INTO acceptance_cost_event(code,run_id) VALUES (%s,%s)", (code, run_id))
        return CostDenied(code)

    def deny(self, code, run_id=None):
        with self.store.connect() as conn:
            error = self._denial(conn, code, run_id)
        raise error

    @staticmethod
    def _active(run):
        return (
            run
            and public_status(run["status"]) == "running"
            and run["model_mode"] == "real"
            and run["worker_token"]
            and run["deadline"]
            and run["deadline"] > datetime.now(timezone.utc)
        )

    def admit(self, run_id, purpose, raw):
        try:
            body, packed = wire_body(raw)
        except CostDenied as error:
            self.deny(error.code, run_id)
        with self.store.connect() as conn:
            envelope = conn.execute("SELECT * FROM acceptance_cost_envelope FOR UPDATE").fetchone()
            result = self._admit(conn, envelope, run_id, purpose, body, packed)
        if isinstance(result, CostDenied):
            raise result
        return result, packed

    def _admit(self, conn, envelope, run_id, purpose, body, packed):
        def reject(code):
            return self._denial(conn, code, run_id)

        if not envelope:
            return reject("COST_ENVELOPE_REQUIRED")
        policy = CostPolicy(**envelope["policy"])
        try:
            policy.validate()
        except CostDenied as error:
            return reject(error.code)
        if envelope["blocked_code"]:
            return reject("COST_CAMPAIGN_STOPPED")
        run = conn.execute("SELECT * FROM study_run WHERE run_id=%s FOR UPDATE", (run_id,)).fetchone()
        if not self._active(run) or run["session_id"] != policy.session_id:
            return reject("COST_RUN_NOT_ACTIVE_OR_ALLOWED")
        if not 1 <= run["model_calls"] <= 6 or run["tool_calls"] > 8 or run["reserved_tokens"] > 64000:
            return reject("COST_RUN_BUDGET_INVALID")
        try:
            routes(run["model_config"])
        except CostDenied as error:
            return reject(error.code)
        pending = conn.execute(
            "SELECT * FROM study_model_call WHERE run_id=%s AND response IS NULL AND error IS NULL",
            (run_id,),
        ).fetchall()
        if len(pending) != 1 or pending[0]["metadata"].get("purpose") != purpose:
            return reject("COST_JOURNAL_REQUIRED")
        call = pending[0]
        key = call["operation_key"]
        if conn.execute(
            "SELECT 1 FROM acceptance_cost_call WHERE run_id=%s AND operation_key=%s", (run_id, key)
        ).fetchone():
            return reject("COST_DUPLICATE_CALL")
        if conn.execute(
            "SELECT 1 FROM acceptance_cost_call WHERE state IN ('reserved','sent','unknown')"
        ).fetchone():
            return reject("COST_OUTCOME_PENDING_OR_UNKNOWN")
        if (
            conn.execute(
                "SELECT 1 FROM study_model_call m JOIN study_run r USING(run_id) WHERE r.session_id=%s AND m.error IS NOT NULL",
                (policy.session_id,),
            ).fetchone()
            or conn.execute(
                "SELECT 1 FROM study_event e JOIN study_run r USING(run_id) WHERE r.session_id=%s "
                "AND (e.event_type IN ('protocol_retry_scheduled','model_retry_scheduled') OR (e.event_type='quality_checked' AND e.payload->>'accepted'='false'))",
                (policy.session_id,),
            ).fetchone()
        ):
            conn.execute("UPDATE acceptance_cost_envelope SET blocked_code='COST_RETRY_NOT_ALLOWED'")
            return reject("COST_RETRY_NOT_ALLOWED")
        expected = (
            900
            if run.get("task_kind") == "feedback"
            else output_tokens(call["metadata"].get("review_stage"))
            if purpose == "review"
            else 900
        )
        if (
            purpose not in {"decision", "review"}
            or body["max_tokens"] != expected
            or (purpose == "decision" and body["max_tokens"] != 900)
            or call["request_fingerprint"]
            != request_fingerprint({"messages": body["messages"], "schemas": body["tools"]})
        ):
            return reject("COST_JOURNAL_INPUT_CHANGED")
        kind = "feedback_run" if run.get("task_kind") == "feedback" else "practice_run"
        if envelope[kind] not in (None, run_id):
            return reject("COST_EXTRA_RUN_NOT_ALLOWED")
        if kind == "feedback_run":
            attempt = conn.execute(
                "SELECT p.run_id FROM study_attempt a JOIN study_artifact p USING(artifact_id) WHERE a.attempt_id=%s",
                (run.get("source_attempt_id"),),
            ).fetchone()
            if not attempt or attempt["run_id"] != envelope["practice_run"]:
                return reject("COST_FEEDBACK_ATTEMPT_REQUIRED")
        charge = INPUT_TOKEN_CEILING * INPUT_MICRO_CNY + body["max_tokens"] * OUTPUT_MICRO_CNY
        run_calls = conn.execute(
            "SELECT count(*) AS n FROM acceptance_cost_call WHERE run_id=%s", (run_id,)
        ).fetchone()["n"]
        if envelope["calls"] >= policy.max_calls or run_calls >= 6:
            return reject("COST_CALL_LIMIT")
        if envelope["reserved_micro_cny"] + charge > policy.budget_micro_cny:
            return reject("COST_BUDGET_INSUFFICIENT")
        # Both the budget and idempotency claim commit BEFORE any upstream I/O.
        # Never refund a request, even when the provider reports a small usage.
        conn.execute(
            "UPDATE acceptance_cost_envelope SET reserved_micro_cny=reserved_micro_cny+%s,calls=calls+1,"
            "practice_run=CASE WHEN %s='practice_run' THEN %s ELSE practice_run END,"
            "feedback_run=CASE WHEN %s='feedback_run' THEN %s ELSE feedback_run END",
            (charge, kind, run_id, kind, run_id),
        )
        conn.execute(
            "INSERT INTO acceptance_cost_call(run_id,operation_key,purpose,wire_sha256,input_bytes,output_tokens,reserved_micro_cny,state) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,'reserved')",
            (
                run_id,
                key,
                purpose,
                hashlib.sha256(packed).hexdigest(),
                len(packed),
                body["max_tokens"],
                charge,
            ),
        )
        return {"run_id": run_id, "operation_key": key, "output_tokens": body["max_tokens"]}

    def dispatch(self, claim):
        with self.store.connect() as conn:
            envelope = conn.execute("SELECT * FROM acceptance_cost_envelope FOR UPDATE").fetchone()
            run = conn.execute(
                "SELECT * FROM study_run WHERE run_id=%s FOR UPDATE", (claim["run_id"],)
            ).fetchone()
            try:
                policy = CostPolicy(**envelope["policy"])
                policy.validate()
                valid_policy = True
            except CostDenied:
                valid_policy = False
            if envelope["blocked_code"] or not self._active(run) or not valid_policy:
                conn.execute("UPDATE acceptance_cost_envelope SET blocked_code='COST_CANCELLED_BEFORE_SEND'")
                error = self._denial(conn, "COST_CANCELLED_BEFORE_SEND", claim["run_id"])
            else:
                row = conn.execute(
                    "UPDATE acceptance_cost_call SET state='sent' WHERE run_id=%s AND operation_key=%s AND state='reserved' RETURNING run_id",
                    (claim["run_id"], claim["operation_key"]),
                ).fetchone()
                error = None if row else self._denial(conn, "COST_DUPLICATE_CALL", claim["run_id"])
                window = DispatchWindow.until(
                    min(run["deadline"], datetime.fromisoformat(policy.expires_at)),
                    20 if run.get("task_kind") == "feedback" else 90,
                )
        if error:
            raise error
        return window

    def expire_before_send(self, claim):
        # The gateway has not entered its sender. Keep the durable reservation
        # and stop the campaign; neither a restart nor a new key can refund it.
        code = "COST_DEADLINE_BEFORE_SEND"
        with self.store.connect() as conn:
            conn.execute("SELECT singleton FROM acceptance_cost_envelope FOR UPDATE")
            conn.execute(
                "UPDATE acceptance_cost_call SET state='not_sent',error_code=%s,completed_at=now() "
                "WHERE run_id=%s AND operation_key=%s AND state='sent'",
                (code, claim["run_id"], claim["operation_key"]),
            )
            conn.execute("UPDATE acceptance_cost_envelope SET blocked_code=%s", (code,))
            error = self._denial(conn, code, claim["run_id"])
        raise error

    def settle(self, claim, response, error_code=None):
        usage = None
        if isinstance(response, dict) and isinstance(response.get("usage"), dict):
            usage = {
                k: v
                for k, v in response["usage"].items()
                if k
                in {
                    "prompt_tokens",
                    "completion_tokens",
                    "total_tokens",
                    "prompt_cache_hit_tokens",
                    "prompt_cache_miss_tokens",
                }
                and type(v) is int
                and 0 <= v < 100_000_000
            }
        code = error_code
        if not code and (
            not usage
            or "prompt_tokens" not in usage
            or "completion_tokens" not in usage
            or response.get("model") != MODEL
        ):
            code = "COST_USAGE_OR_MODEL_UNKNOWN"
        if not code and (
            usage["prompt_tokens"] > INPUT_TOKEN_CEILING
            or usage["completion_tokens"] > claim["output_tokens"]
            or (
                "total_tokens" in usage
                and usage["total_tokens"] != usage["prompt_tokens"] + usage["completion_tokens"]
            )
        ):
            code = "COST_PROVIDER_BOUND_BREACH"
        with self.store.connect() as conn:
            conn.execute("SELECT singleton FROM acceptance_cost_envelope FOR UPDATE")
            row = conn.execute(
                "UPDATE acceptance_cost_call SET state=%s,provider_usage=%s,usage_peak_upper_micro_cny=%s,error_code=%s,completed_at=now() "
                "WHERE run_id=%s AND operation_key=%s AND state='sent' RETURNING run_id",
                (
                    "unknown" if code else "observed",
                    Jsonb(usage) if usage is not None else None,
                    None
                    if code
                    else usage["prompt_tokens"] * INPUT_MICRO_CNY
                    + usage["completion_tokens"] * OUTPUT_MICRO_CNY,
                    code,
                    claim["run_id"],
                    claim["operation_key"],
                ),
            ).fetchone()
            if not row:
                code = "COST_DUPLICATE_SETTLEMENT"
            if code:
                conn.execute("UPDATE acceptance_cost_envelope SET blocked_code=%s", (code,))
                self._denial(conn, code, claim["run_id"])
        if code:
            raise CostDenied(code)

    def cancel(self):
        with self.store.connect() as conn:
            conn.execute("SELECT singleton FROM acceptance_cost_envelope FOR UPDATE")
            conn.execute("UPDATE acceptance_cost_envelope SET blocked_code='COST_CAMPAIGN_CANCELLED'")
            self._denial(conn, "COST_CAMPAIGN_CANCELLED", None)
