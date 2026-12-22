"""Run a loopback learning workspace. No demo user, seeded tasks or shared Study key."""

import argparse
import os
import shutil
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "demo"))
from stack import Stack, fail


class LearningStack(Stack):
    fixture = None
    profile = "personal-learning"

    def __init__(self, instance, *, daily=None, speech=False, ocr=False):
        super().__init__(instance)
        self.daily = daily
        self.speech = speech
        self.ocr = ocr
        self.stop_command = f"python3 scripts/dev/learn.py down --instance {instance}"

    def prerequisites(self, real):
        if not real or not self.daily or self.daily < 1:
            fail("up requires --daily-questions with a positive per-student Tutor limit")
        if self.speech and not os.environ.get("BAILIAN_ASR_API_KEY", "").strip():
            fail("--speech requires BAILIAN_ASR_API_KEY")
        if self.ocr and not shutil.which(os.environ.get("COURSELINGO_VISION_OCR_COMMAND", "tesseract")):
            fail("--ocr requires Tesseract or COURSELINGO_VISION_OCR_COMMAND")
        # The state file records the preparation endpoint, so never put a credential there.
        for key in ("LECTURELENS_LLM_BASE_URL", "LECTURELENS_JAVA_LLM_BASE_URL"):
            url = urllib.parse.urlsplit(os.environ.get(key, ""))
            if url.username is not None or url.password is not None or url.query or url.fragment:
                fail(f"{key} cannot contain credentials, a query or a fragment")
        super().prerequisites(real)
        self.state["profile"] = self.profile

    def lock(self):
        super().lock()
        if self.state and self.state.get("profile") != self.profile:
            fail("choose a dedicated --instance for personal learning")

    def run(self, command, *, env=None, **options):
        # Package install/build hooks do not need either media credential.
        if env is None:
            env = dict(os.environ)
            for key in ("LECTURELENS_LLM_API_KEY", "BAILIAN_ASR_API_KEY"):
                env.pop(key, None)
        return super().run(command, env=env, **options)

    def seed(self, secret):
        # Starting the workspace must not create a public password or spend on a course.
        pass

    def java_env(self, ports, secret, real):
        env = super().java_env(ports, secret, real)
        env.pop("SILICONFLOW_API_KEY", None)
        env.update(
            ASR_PROVIDER="bailian" if self.speech else "embedded",
            SILICONFLOW_ASR_ENABLED="false",
            PIPELINE_EARLY_LEARNING_ENABLED="true",
            COURSELINGO_ASR_EMBEDDED_SUBTITLE_SEGMENT_DURATION="10s",
            # Group short cues for translation, keeping concurrent calls bounded.
            COURSELINGO_SUBTITLE_TRANSLATION_FULL_TEXT_BATCH_MAX_SEGMENTS="8",
            COURSELINGO_SUBTITLE_TRANSLATION_FULL_TEXT_BATCH_MAX_INPUT_CHARS="2200",
            COURSELINGO_SUBTITLE_TRANSLATION_FULL_TEXT_BATCH_CONCURRENCY="2",
            COURSELINGO_SUBTITLE_TRANSLATION_FULL_TEXT_MAX_ATTEMPTS="1",
            COURSELINGO_SUBTITLE_TRANSLATION_FULL_TEXT_SEMANTIC_MAX_ATTEMPTS="1",
            # A split starts new paid requests even with one attempt per batch.
            COURSELINGO_SUBTITLE_TRANSLATION_FULL_TEXT_SINGLE_SEGMENT_MAX_DEPTH="0",
            PIPELINE_TRANSLATION_SPLIT_MAX_DEPTH="0",
            OPENAI_COMPATIBLE_MAX_ATTEMPTS="1",
            PIPELINE_TRANSLATION_LEAF_MAX_ATTEMPTS="1",
            COURSELINGO_AI_CHAPTER_MAX_ATTEMPTS="1",
            COURSELINGO_CHAPTER_MAX_ATTEMPTS="1",
        )
        if self.speech:
            env.update(
                BAILIAN_ASR_ENABLED="true",
                BAILIAN_ASR_API_KEY=os.environ["BAILIAN_ASR_API_KEY"],
                ASR_CHUNK_CONCURRENCY="2",
                ASR_CHUNK_MAX_CONCURRENCY="2",
                COURSELINGO_AI_ASR_CHUNKING_CHUNKRETRY_MAXATTEMPTS="1",
            )
        if self.ocr:
            # Keep a share of the host for playback and captions. Each
            # worker also needs a decoded image and enhancement buffers in
            # the 768 MiB local JVM. Avoid a second native pool per image.
            cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
            env.update(
                COURSELINGO_VISION_KEYFRAME_ENABLED="true",
                COURSELINGO_VISION_OCR_ENABLED="true",
                COURSELINGO_VISION_OCR_CONCURRENCY=str(max(1, min(4, cpus // 2))),
                OMP_THREAD_LIMIT="1",
                # Without the fused windows the notes stage cannot distinguish
                # an OCR-only lecture from a file with no usable evidence.
                COURSELINGO_FUSION_VIDEO_SEGMENT_ENABLED="true",
                COURSELINGO_FUSION_VIDEO_SEGMENT_USE_LLM_SUMMARY="false",
                COURSELINGO_VISION_OCR_COMMAND=os.environ.get("COURSELINGO_VISION_OCR_COMMAND", "tesseract"),
                COURSELINGO_VISION_OCR_LANGUAGE=os.environ.get(
                    "COURSELINGO_VISION_OCR_LANGUAGE", "chi_sim+eng"
                ),
            )
        return env

    def agent_env(self, ports, secret, real):
        # Get only transport and database settings. The Study registry resolves
        # the signed-in learner's encrypted bindings; no operator fallback.
        env = super().agent_env(ports, secret, False)
        env.update(
            TUTOR_ENABLED="true",
            TUTOR_ENGINE="course",
            TUTOR_PROVIDER="personal-flash",
            TUTOR_PERSONAL_DAILY_CALLS=str(self.daily),
            AGENT_LLM_MODE="real",
            AGENT_RUN_DEADLINE_SECONDS="180",
        )
        return env

    def agent_factory(self, real):
        return "lecturelens_real_eval.tutor.app:create_app"

    def report_ready(self, real):
        print(
            f"\nOpen http://127.0.0.1:{self.state['ports']['WEB_PORT']}/register\n"
            "Sign in and set personal decision and review connections in Model Management.\n"
            "Use api.deepseek.com and deepseek-flash for the decision model.\n"
            f"Tutor allows {self.daily} calls per account per UTC day. Study and course preparation "
            "are billed separately.\n"
            f"Stop with {self.stop_command}",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["up", "down", "status"])
    parser.add_argument("--instance", default="learning")
    parser.add_argument(
        "--daily-questions", type=int, help="up: personal Tutor calls per account per UTC day"
    )
    parser.add_argument("--speech", action="store_true", help="up: authorize Bailian ASR if subtitles fail")
    parser.add_argument("--ocr", action="store_true", help="up: index visible text with local Tesseract")
    args = parser.parse_args()
    stack = LearningStack(args.instance, daily=args.daily_questions, speech=args.speech, ocr=args.ocr)
    if args.command == "up":
        try:
            stack.up(True)
        except KeyboardInterrupt:
            fail(f"interrupted; run {stack.stop_command} if needed")
    elif args.command == "down":
        stack.down(False)
    else:
        stack.status()


if __name__ == "__main__":
    main()
