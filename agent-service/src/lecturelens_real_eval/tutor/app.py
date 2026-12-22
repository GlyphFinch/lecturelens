"""Opt-in Tutor ASGI entry point. Tutor grants never configure Study credentials."""

import os
import re
import time
from contextlib import asynccontextmanager

from fastapi import HTTPException, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from lecturelens_agent.app import course_authority
from lecturelens_agent.app import create_app as base_app
from lecturelens_agent.study.authority import EvidenceAuthority, signature
from lecturelens_agent.study.store import StudyError

from .contracts import Command
from .learning_contract import AgendaRequest
from .light import LightTutorRuntime
from .runtime import TutorRuntime
from .store import TutorStore

PATH = "/internal/v1/tutor/command"
AGENDA_PATH = "/internal/v1/tutor/agenda"
# A signed task page can include a hundred 128-character identifiers plus
# 64-bit revisions. Keep the smaller, existing turn envelope unchanged.
AGENDA_BYTES = 64 * 1024


def require_mock(mode):
    if mode != "mock":
        raise RuntimeError("TUTOR_MOCK_ONLY")


def create_app(*, tutor=None, trial_transport=None, **kwargs):
    app = base_app(**kwargs)
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        configured = tutor is None and os.environ.get("TUTOR_ENABLED", "false").lower() == "true"
        # Reject before the base lifespan can initialize or start any provider worker.
        trial = None
        app.state.study_trial = None
        java_url = os.environ.get("AGENT_JAVA_BASE_URL", "http://127.0.0.1:8080")
        combined = os.environ.get("TUTOR_WITH_REAL_STUDY", "false").lower() == "true"
        engine = os.environ.get("TUTOR_ENGINE", "p8")
        provider = os.environ.get("TUTOR_PROVIDER", "mock")
        live_trial = provider == "deepseek-flash" and engine == "light"
        personal = configured and engine == "course" and provider == "personal-flash"
        if personal:
            # A personal connection must not enable a server-funded queue, or
            # silently detach an existing trial from its receipt and debit log.
            if (
                combined
                or os.environ.get("AGENT_LLM_MODE") != "real"
                or os.environ.get("STUDY_AGENT_ENABLED", "").lower() != "true"
                or any(
                    os.environ.get(k)
                    for k in ("TUTOR_TRIAL_RECEIPT_FILE", "TUTOR_FLASH_API_KEY", "AGENT_LLM_API_KEY")
                )
                or trial_transport is not None
            ):
                raise RuntimeError("TUTOR_PERSONAL_CONFIGURATION_INVALID")
            daily_calls = int(os.environ.get("TUTOR_PERSONAL_DAILY_CALLS", "0"))
            if daily_calls < 1:
                raise RuntimeError("TUTOR_PERSONAL_LIMIT_REQUIRED")
        elif combined:
            # A Tutor-only operator must never activate the real Study queue by
            # omitting AGENT_LLM_MODE (the base application's default is real).
            if not (
                configured
                and live_trial
                and os.environ.get("AGENT_LLM_MODE") == "real"
                and os.environ.get("STUDY_AGENT_ENABLED", "false").lower() == "true"
            ):
                raise RuntimeError("TUTOR_COMBINED_CONFIGURATION_INVALID")
        elif configured:
            require_mock(os.environ.get("AGENT_LLM_MODE"))
        if configured:
            if live_trial:
                from .trial import PairedAuthorization, create_trial

                secret = kwargs.get("secret")
                if secret is None:
                    secret = os.environ.get("AGENT_SERVICE_SECRET", "")
                if len(secret.encode()) < 32:
                    raise RuntimeError("AGENT_SERVICE_SECRET must contain at least 32 bytes")
                trial = create_trial(
                    os.environ["AGENT_DATABASE_URL"],
                    course_authority(os.environ["AGENT_JAVA_BASE_URL"], secret),
                    transport=trial_transport,
                    search_authority=EvidenceAuthority(java_url, secret),
                )
                grant = trial.store.grant
                if combined:
                    from lecturelens_agent.study.acceptance_cost import (
                        DEVELOPMENT_AGENT,
                        verify_development_agent,
                    )

                    from .paired import PairedStudy

                    if not isinstance(grant, PairedAuthorization) or grant.mode != "real":
                        raise RuntimeError("TUTOR_STUDY_GRANT_REQUIRED")
                    if grant.study_candidate != DEVELOPMENT_AGENT:
                        raise RuntimeError("TUTOR_STUDY_BUILD_CHANGED")
                    await run_in_threadpool(verify_development_agent)
                    app.state.study_trial = PairedStudy(trial.store)
                elif isinstance(grant, PairedAuthorization):
                    raise RuntimeError("TUTOR_COMBINED_CONFIGURATION_INVALID")
                # Reject the wrong target before the base app can run any DDL there.
                await run_in_threadpool(trial.initialize)
            elif not personal and (provider != "mock" or trial_transport is not None):
                raise RuntimeError("TUTOR_PROVIDER_CONFIGURATION_INVALID")
        async with original(app):
            app.state.tutor = trial if trial is not None else tutor
            if personal:
                from .course import CourseTutor
                from .personal import PersonalStore

                app.state.tutor = CourseTutor(
                    PersonalStore(os.environ["AGENT_DATABASE_URL"], app.state.models, daily_calls),
                    course_authority(java_url, app.state.secret),
                    search_authority=EvidenceAuthority(java_url, app.state.secret),
                )
            elif configured and trial is None:
                runtime = LightTutorRuntime if engine == "light" else TutorRuntime
                # Tutor-specific ranking uses the signed Java route. CHECK and
                # READ continue through the configured course transport.
                options = (
                    {"search_authority": EvidenceAuthority(java_url, app.state.secret)}
                    if engine == "light"
                    else {}
                )
                app.state.tutor = runtime(
                    TutorStore(os.environ["AGENT_DATABASE_URL"], engine=engine),
                    course_authority(java_url, app.state.secret),
                    **options,
                )
            if app.state.tutor:
                if trial is None:
                    await run_in_threadpool(app.state.tutor.initialize)
                app.state.tutor.start()
            try:
                yield
            finally:
                if app.state.tutor:
                    await run_in_threadpool(app.state.tutor.close)

    app.router.lifespan_context = lifespan

    async def signed_request(request: Request, path: str, limit: int):
        import hmac

        body = bytearray()
        async for part in request.stream():
            body.extend(part)
            if len(body) > limit:
                raise HTTPException(413, "TUTOR_BODY_LIMIT")
        timestamp = request.headers.get("X-LectureLens-Timestamp", "")
        supplied = request.headers.get("X-LectureLens-Signature", "")
        try:
            valid = (
                abs(time.time() - int(timestamp)) <= 60
                and re.fullmatch(r"[0-9a-f]{64}", supplied) is not None
                and hmac.compare_digest(supplied, signature(app.state.secret, timestamp, bytes(body), path))
            )
        except ValueError:
            valid = False
        if not valid:
            raise HTTPException(401, "Invalid execution context")
        if app.state.tutor is None:
            raise HTTPException(503, "TUTOR_DISABLED")
        return body

    @app.post(AGENDA_PATH)
    async def read_agenda(request: Request):
        body = await signed_request(request, AGENDA_PATH, AGENDA_BYTES)
        if not getattr(app.state.tutor, "supports_plan", False):
            raise HTTPException(503, "LEARNING_DISABLED")
        try:
            payload = AgendaRequest.model_validate_json(body)
            return await run_in_threadpool(app.state.tutor.agenda, payload)
        except ValidationError:
            raise HTTPException(422, "TUTOR_CONTRACT_INVALID") from None
        except Exception:  # noqa: BLE001 -- no personal records in gateway errors
            raise HTTPException(503, "LEARNING_UNAVAILABLE") from None

    @app.post(PATH)
    async def command(request: Request):
        body = await signed_request(request, PATH, 16384)
        try:
            payload = Command.model_validate_json(body)
            result = await run_in_threadpool(app.state.tutor.command, payload)
            return {k: getattr(payload, k) for k in ("owner_id", "course_id", "revision")} | result
        except ValidationError:
            raise HTTPException(422, "TUTOR_CONTRACT_INVALID") from None
        except StudyError as error:
            raise HTTPException(error.status, error.code) from None
        except Exception:  # noqa: BLE001 -- no payload/provider/DB details escape
            raise HTTPException(503, "TUTOR_UNAVAILABLE") from None

    return app


app = create_app()
