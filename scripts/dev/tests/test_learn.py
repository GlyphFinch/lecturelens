"""Only synthetic local configuration. No service, account or remote API."""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learn import LearningStack, Stack
from stack import DEFAULT_PORTS

SERVICE = dict.fromkeys(
    [
        "MYSQL_ROOT_PASSWORD",
        "MYSQL_PASSWORD",
        "REDIS_PASSWORD",
        "MINIO_ROOT_USER",
        "MINIO_ROOT_PASSWORD",
        "JWT_ACCESS_SECRET",
        "AGENT_SERVICE_SECRET",
        "AGENT_POSTGRES_PASSWORD",
    ],
    "synthetic",
)


@patch.dict(
    os.environ, {"LECTURELENS_LLM_API_KEY": "media-only", "BAILIAN_ASR_API_KEY": "speech-only"}, clear=True
)
class Launch(unittest.TestCase):
    def test_failed_translation_batches_cannot_start_child_requests(self):
        env = LearningStack("settings-test", daily=31).java_env(DEFAULT_PORTS, SERVICE, True)
        self.assertEqual(env["COURSELINGO_SUBTITLE_TRANSLATION_FULL_TEXT_SINGLE_SEGMENT_MAX_DEPTH"], "0")
        self.assertEqual(env["PIPELINE_TRANSLATION_SPLIT_MAX_DEPTH"], "0")
        self.assertEqual(env["COURSELINGO_SUBTITLE_TRANSLATION_FULL_TEXT_SEMANTIC_MAX_ATTEMPTS"], "1")
        self.assertEqual(env["PIPELINE_TRANSLATION_LEAF_MAX_ATTEMPTS"], "1")

    def test_ocr_reserves_capacity_for_the_learner_and_bounds_local_memory(self):
        for cpus, workers in ((1, 1), (2, 1), (4, 2), (8, 4), (64, 4)):
            with patch.object(os, "sched_getaffinity", return_value=set(range(cpus)), create=True):
                stack = LearningStack("settings-test", daily=31, ocr=True)
                env = stack.java_env(DEFAULT_PORTS, SERVICE, True)
                self.assertEqual(env["COURSELINGO_VISION_OCR_CONCURRENCY"], str(workers))
                self.assertEqual(env["OMP_THREAD_LIMIT"], "1")

    def test_keys_are_confined_to_selected_provider_and_never_used_as_learner_credentials(self):
        for speech, ocr in ((True, True), (False, False)):
            s = LearningStack("settings-test", daily=31, speech=speech, ocr=ocr)
            java = s.java_env(DEFAULT_PORTS, SERVICE, True)
            self.assertEqual(java["ASR_PROVIDER"], "bailian" if speech else "embedded")
            self.assertEqual(java["OPENAI_COMPATIBLE_API_KEY"], "media-only")
            self.assertEqual(java.get("BAILIAN_ASR_API_KEY"), "speech-only" if speech else None)
            self.assertEqual(java["COURSELINGO_VISION_OCR_ENABLED"], str(ocr).lower())
            self.assertEqual(java["COURSELINGO_FUSION_VIDEO_SEGMENT_ENABLED"], str(ocr).lower())
            self.assertEqual(java["PIPELINE_EARLY_LEARNING_ENABLED"], "true")
            self.assertEqual(java["DEMO_MOCK_LLM_ENABLED"], "false")
            agent = s.agent_env(DEFAULT_PORTS, SERVICE, True)
            self.assertEqual(agent["TUTOR_PROVIDER"], "personal-flash")
            self.assertEqual(agent["TUTOR_PERSONAL_DAILY_CALLS"], "31")
            self.assertEqual(agent["TUTOR_ENGINE"], "course")
            self.assertEqual(agent["AGENT_LLM_MODE"], "real")
            self.assertNotIn("AGENT_LLM_API_KEY", agent)
            self.assertNotIn("AGENT_LLM_BASE_URL", agent)
            with patch.object(Stack, "run") as run:
                s.run(["npm", "ci"])
            for env in (agent, s.web_env(), run.call_args.kwargs["env"]):
                self.assertNotIn("media-only", env.values())
                self.assertNotIn("speech-only", env.values())
            self.assertIsNone(s.fixture)
            with patch.object(s, "api", side_effect=AssertionError):
                s.seed(SERVICE)

    def test_personal_launch_needs_its_own_database_and_explicit_limit(self):
        with contextlib.redirect_stderr(io.StringIO()), patch.object(Stack, "lock"):
            for daily in (None, -1, 0):
                with self.assertRaises(SystemExit):
                    LearningStack("settings-test", daily=daily).prerequisites(True)
            for stack in (Stack("settings-test"), LearningStack("settings-test", daily=1)):
                if isinstance(stack, LearningStack):
                    stack.state = {"mode": "mock"}
                    with self.assertRaises(SystemExit):
                        stack.lock()
                else:
                    stack.state = {"profile": LearningStack.profile}
                    with self.assertRaises(SystemExit):
                        stack.prerequisites(True)

    def test_endpoint_query_rejected_before_writing_state(self):
        for url in ("https://me:pass@example.org", "https://example.org?key=test", "https://example.org#key"):
            with (
                patch.dict(os.environ, LECTURELENS_LLM_BASE_URL=url),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                LearningStack("settings-test", daily=3).prerequisites(True)
