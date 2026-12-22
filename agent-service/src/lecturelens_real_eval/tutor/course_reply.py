"""Plain lesson text with source headers. Only verified addresses become citations."""

import json
import re

from pydantic import Field, field_validator

from lecturelens_agent.study.errors import StudyError

from .citations import assembled_citation_ids
from .contracts import ANSWER_MAX_CHARS
from .course_context import OVERVIEW
from .course_layout import contradicts_fill
from .course_passages import addresses
from .light import LIGHT_ABSTENTION, Reply
from .numerals import answer_blocks, conflicting_result, conversions

PROTOCOL = "passages-v10"
PREVIOUS = "passages-v1"
CHECK_PROTOCOL = "self-check-v2"
_CHECKS = ("self-check-v1", CHECK_PROTOCOL)
_ANNOTATED = ("passages-v9", PROTOCOL)
_CROSS_REFERENCES = ("passages-v8", *_ANNOTATED)
_CURRENT_CUES = ("passages-v7", *_CROSS_REFERENCES)
DIALOGUE_PROTOCOLS = ("passages-v5", "passages-v6", *_CURRENT_CUES, *_CHECKS)
POINT_PROTOCOLS = ("passages-v4", *DIALOGUE_PROTOCOLS)
TEXT_PROTOCOLS = (PREVIOUS, "passages-v2", "passages-v3", *POINT_PROTOCOLS)
SOURCES = """
Write in plain text. Start EACH teaching point with one source header on its own line. In the header
copy the address of the decisive passage exactly. For a comparison include the key passage for each
side separated by spaces. Cite the actual rule or observation, not the whole discussion around it.
The reader opens just those passages. Include the actual outcome of a demonstration as well
as its setup if reporting both. Do not enumerate a run of neighboring passages.
Explain in your own words. The student can read the highlighted original and hear it there.
If quoting the instructor, the exact words must occur under THIS point's addresses.
Label predictions based on the rule as your reasoning. Do not attribute them to the instructor.
Keep a claim and its reasoning together. Do not repeat the conclusion under a second source.
Leave a line break before each new source header, even when the preceding explanation is short.
Keep source addresses out of code, math and inline text.
Example format (use addresses from this request only):
[[e104]]
Explanation of the specific point.
[[e107 e125]]
The contrast, including requested code or working if relevant.
No JSON, preamble or recap. Use headings only when asked for a lesson map in reply_instructions.
Do not put source addresses in the explanation.
Only for a PARTIAL answer: after the supported points put any unsupported subquestion
under [[missing]], copying its exact words without explanation.
If the central fact requires a prior conversation absent from dialogue, output only NEED_DIALOGUE.
If the central fact lacks course evidence, output only UNSUPPORTED.
"""


class LessonReply(Reply):
    text: str = Field(min_length=1)

    @field_validator("text")
    @classmethod
    def teaching_text_fits(cls, text):
        # checked_text constructs these addresses only from validated source
        # headers. A linked cue costs 66 storage characters but no prose. Keep
        # all references intact, including repeated use in another point.
        if len(re.sub(r"\[[a-f0-9]{64}\]", "", text)) > ANSWER_MAX_CHARS:
            raise ValueError("Answer exceeds the display limit")
        return text


def prefers_chinese(question):
    return bool(re.search(r"[\u3400-\u9fff]", question)) and not re.search("[ぁ-ヿ가-힣]", question)


def lesson_map(turn):
    return bool(
        OVERVIEW.search(turn["learner_text"])
        and not (turn["socratic"] or turn.get("passage_only") or turn.get("checkpoint", {}).get("visual"))
    )


def _visual_style(turn, same_images):
    automatic = turn["checkpoint"]["visual"].get("find_frames")
    if prefers_chinese(turn["learner_text"]):
        return (
            "按学生指定的语言回答，默认中文。"
            + (
                "自动检索可能找错例子。核心对象不匹配就只回复 UNSUPPORTED，不能改答别的例子。"
                if automatic
                else ""
            )
            + ("沿用先前画面，重新核实当前提问，别重述上次回答。" if same_images else "")
            + "按选图顺序称图1、图2等，按时间判断先后。"
            "先写能当场核对的观察，再给一次判断。每个观察前另起一行标画面出处。"
            "只写问题指定区域里与判断直接有关的细节。边缘缺字就注明残缺，不补写完整数字或名称。"
            "对比时逐图读数，再用包含双方画面地址的同一行出处作比较。正文只写图号，地址只能在段首独占一行。"
            "先核实题设。若底色相近且没有其他可辨标记，明确说无法确定哪项被选中，不指定元素，不代做依赖该项的判断。"
            "当前高亮只能说明颜色，不代表操作已执行。核对操作前后的具体位置，不能把稍后讲到的结果套到当前画面。"
            "问原样写法时看清符号，逐字放进独立代码块。"
            "问到用途、方法、原理或原因，另起一段标出说明它的原话，语音识别的同音词不能当作代码。"
            "只问画面时不用讲解补全。证据不足就说明哪一点看不清。"
        )
    return (
        ("These are search results. Reject the wrong subject even if it looks similar. " if automatic else "")
        + (
            "These are the same images for a follow-up. Recheck them for the new question only. "
            if same_images
            else ""
        )
        + "Number images by selection order. Report the requested visible observations before the "
        "conclusion. Omit other details. Do not complete words or numbers clipped at an edge. "
        "Cite each screen named in a point, including when explaining the spoken method. "
        "Do not assign a later spoken outcome to an earlier highlight. Check the visible state. "
        "Copy requested syntax in a fenced block. Give the verdict only once."
    )


def request_style(turn, *, same_images=False, coverage=None, history=False, examples=False):
    overview = lesson_map(turn)
    visual = bool(turn.get("checkpoint", {}).get("visual"))
    partial = coverage in {"windows", "passage"}
    if turn["socratic"]:
        if prefers_chinese(turn["learner_text"]):
            return (
                "只填两行。第一行用双层方括号标出核对方法的关键出处。第二行只有一个中文问句，以问号结尾。"
                "指定能区分两种可能的具体观察动作和对象，让学生自己读出一个未知量。"
                "不要反问学生打算如何核对、依据是什么或从哪儿开始。"
                "学生只是担心漏掉某一步时，紧扣他点名的那一步，问它的前提，别假设他已犯错或另造算例。"
                "有明确猜想才暂按猜想推演。若缺少判断条件，就问此时还需要比较或知道什么，别问后续结果。"
                "问句里不能把他尚未想到的正确操作写成已知条件。若要计算，补全能唯一确定结果的输入和观察条件。"
                "不能预设一定有后续操作或输出。"
                "不要问已知取值或顺序。只留一个待观察的结果，不问各自的结果。"
                "不透露正解、规则、改法，不替他排除可能性。术语拼写没把握时用作用来指代。保留下一步推断。"
                + (
                    "用图号和位置指向需要观察之处，别读出目标。出处必须含图号对应的画面地址。"
                    if visual
                    else ""
                )
                + ("学生已作答时，顺着这次回答找下一处要检查的地方。" if history else "")
            )
        return (
            "One source header, then a single diagnostic question ending in ?. "
            "Name one concrete observation to make. Do not ask how they plan to check. "
            "Test the learner's own proposal. Ask for one unknown. Never supply a missing operation "
            "as a given. A worry is not a proposal. Ask for the prerequisite to the named step. "
            "If a condition is missing, ask what information would decide it. No explanation or result."
            + (" Point to a region but leave the observation to the learner." if visual else "")
        )
    if visual:
        return _visual_style(turn, same_images)
    if prefers_chinese(turn["learner_text"]):
        style = (
            "概念问题直接解答。涉及计算或执行推演，先列步骤，最后再下结论，开头不要预判结果。"
            "按要求给出可运行的代码或逐行输出，用独立代码块保留指定的写法。"
            "多步推演可用 Markdown 表格，每行以 | 开头和结尾，每一行的结果放在末列，学生可以遮住它自测。"
            "明确假设，按时间区分各次演示的条件和结果，别把早先的运行归到后来修改的版本。"
            "若有 arithmetic，按 bits 原样逐串核对，直接列出 groups 和 digits 对应表。"
            "若先前回答与复算矛盾，明确纠错。课程举例的有效范围不能证明范围外的存储、报错或语言规范。"
            "只谈被问到的例子和步骤。要清单就把依据直接写进各项，不另写总结表。只评价学生给出的部分。"
        )
        if overview:
            style = (
                "制作可展开的整课学习路线。按学习问题组织，不按每次改一行代码或每句话分段。"
                "每个主题的出处行下面另起一行，以 ## 和空格开头写主题标题，再另起一行讲清上一种做法"
                "遇到了什么困难、下一种做法如何接上。标题用于导航，直接写内容，时间由播放器标注。"
                "学生会只用某一主题的引用做练习。要让这些原文本身足以讲清该主题。"
                "每个具体做法都要引用讲解该做法的那句话，不能只标这一大段的开场和结尾。"
                "同一主题里有不同步骤时，每到一个新步骤，另起出处行和正文，沿用该主题标题，不必重写。"
                "不要逐句重述，也不要连续罗列相邻字幕编号。"
                "若只收到部分原文，请说明范围，不推断省略的内容。"
            )
        if partial:
            style += (
                "这里只提供了部分课程原文。没找到时只说所给片段无法确认，不能断言整节课没讲过。"
                "把由示例推导的规则和老师明确讲过的内容分开。"
            )
        if examples:
            style += (
                "若学生问上次的代码或示例，推演对象是 dialogue_examples 中对应的原样例，"
                "即使老师在课上用的是另一组数据。先检查样例中实际有几个对象、读写哪些值、输出格式。"
                "沿用对话里最近的适用版本。把学生本次要求的行为变化全部落实到代码里，"
                "包括用自然语言说的操作，不能只替换数值或参数。逐步推演到结束或第一个错误。"
                "逐轮推演时直接从表格开始，依次写出当时的值、所做操作及结果。表格后只用一次结论，"
                "以实际步骤为准，不要在表格之前预测哪一步会失败。"
                "不要代入课堂的数据、额外参数或其他版本。用课上出处说明方法，注明具体结果由对话示例推得。"
                "若学生明确问老师的原例，才回到课程中的数据。"
            )
        elif history:
            style += (
                "追问时回看 dialogue 里的具体例子和原代码，核对每个条件、参数和输出，"
                "逐一落实学生指定的改动。判断是否改变时，以学生上次的实际条件为基准，别用修正后的版本代替。"
            )
        return (
            "用中文回答，除非学生指定了别的语言。"
            + style
            + "核对学生的前提。逐条检查出处，遇到前后说法或图文不一致，分别指出差异和判断依据。"
            + "如果有 term_refs，找到所用操作本身的讲解并引用。只有类似用法时，说明哪些是类推。"
            + "每段先单独一行写出处，再写正文。只选直接证明该观点的关键句或画面，比较时两边都要有依据。"
            "学生点开出处只会看到所选原句。用自己的话解释，引用老师原话时必须逐字出自本段所标的原句。"
            "讲到原例的结果，也要标出显示该结果的出处。自己的推演请明说。"
            "第一行必须是用双层方括号包围的真实出处编号，前面不能有标题、结论或其他文字。"
            "若问到的过往对话细节不在 dialogue 里，只回复 NEED_DIALOGUE，不能拿课程例子猜测。"
            "听到读音只能引用读音。除非原文明写，不要拼出标识符、文件名或路径，也不要由文件名推断函数名。"
            "若只有一部分无法确认，在最后单独写 [[missing]]，下一行只照抄学生问题中的相应短语，不作解释。"
            "如果核心问题缺少课程依据，仅回复 UNSUPPORTED。"
        )
    style = (
        "For a calculation or trace show the steps before the verdict. For other questions answer directly. "
        "A trace can use a Markdown table with outer pipes. The last column should contain each step's "
        "result so the learner can cover it for self-testing. Use fenced blocks for requested code or output."
    )
    if overview:
        style = (
            "Build an expandable lesson map organized by learning goals in time order. "
            "After each source header put a title starting with ## and a space on its own line. "
            "Use a title for a topic, not each small edit. The player supplies the time. "
            "Below the title explain the motivation for the transition from the previous approach. "
            "Learners will practice from just the sources of that topic. Cite the passage that "
            "actually teaches each method, not the introduction and closing remarks around it. "
            "Use further source headers and paragraphs under the same title for distinct steps. "
            "If given excerpts, state that limitation and do not reconstruct omitted material."
        )
    if partial:
        style += (
            " These are excerpts. Never claim a topic was absent from the entire lesson. "
            "Distinguish an inference from what the teacher stated."
        )
    if examples:
        style += (
            " For a follow-up on our example use the corresponding dialogue_examples blocks as the "
            "actual inputs. Check object count, fields read, output formatting and the first failure. "
            "Apply only the requested changes. Cite the course for the method and distinguish predictions "
            "for our data. Do not substitute the instructor's data unless asked about their version."
            " For a step-by-step trace start with the table. Give the verdict only after the observed "
            "steps, without predicting a failure in advance."
        )
    elif history:
        style += (
            " Check the exact example, code, arguments and outputs in dialogue. "
            "Change only what was requested. Do not pass off a simplification as the original."
        )
    return (
        "Reply in the learner's language unless asked otherwise. Check the premise before agreeing. "
        + style
        + " Put a source header on its own line before each point. The VERY FIRST LINE must be "
        "a double-bracketed list of actual source addresses. If asked about an earlier conversation "
        "detail absent from dialogue, output only NEED_DIALOGUE. If the central course fact is unknown, "
        "respond only with UNSUPPORTED."
    )


def _points(content, *, trailing_sources=True, inline_points=False):
    header = re.compile(r"^\[\[([^\[\]\n]+)\]\]")
    extra = re.compile(r"\[\[((?:[ef][0-9]+\s+)*[ef][0-9]+)\]\]\s*$")
    # An inline sequence has a header at the beginning of the physical
    # line and at every new point. A header at the end still credits the
    # preceding text. Never read commands from fenced code or bare prose.
    separate = re.compile(r"(?<=[.?!。！？])\s*(?=\[\[(?:[ef]\d+\s+)*[ef]\d+\]\]\s*\S)")
    refs, lines, code = [], [], False
    for raw in content.splitlines():
        allow_sequence = inline_points and not code and header.match(raw.lstrip()) and "```" not in raw
        for line in separate.split(raw) if allow_sequence else (raw,):
            match = None if code else header.match(line.lstrip())
            if match:
                if refs:
                    yield refs, "\n".join(lines).strip()
                elif any(part.strip() for part in lines):
                    raise StudyError("TUTOR_PROTOCOL_FAILURE")
                refs = match[1].split()
                if not refs:
                    raise StudyError("TUTOR_PROTOCOL_FAILURE")
                line = line.lstrip()[match.end() :].lstrip()
                lines = []
            # A visual point can add the instructor's spoken reason at the
            # end. It still needs a header. Do not interpret code as addresses.
            if trailing_sources and refs and refs != ["missing"] and not code and "```" not in line:
                if suffix := extra.search(line):
                    refs.extend(suffix[1].split())
                    line = line[: suffix.start()].rstrip()
            if line.strip().startswith("```"):
                code = not code
            lines.append(line)
    if not refs or code:
        raise StudyError("TUTOR_PROTOCOL_FAILURE")
    yield refs, "\n".join(lines).strip()


_HUES = {"红": "red", "黄": "yellow", "蓝": "blue", "绿": "green", "橙": "orange", "紫": "violet"}
_COUNTS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _check_fill_claims(prose, refs, state):
    # Check only direct prefix/suffix claims under one frame header.
    # A color on a glyph or a prediction is not a fill observation.
    palettes = state.get("fill_hues")
    frames = [ref for ref in refs if ref.startswith("f")]
    if not palettes or len(frames) != 1 or state.get("region"):
        return
    addresses = [f"f{ms}" for ms in state["observed_ms"]]
    if frames[0] not in addresses:
        raise StudyError("TUTOR_CITATION_MISMATCH")
    row = palettes[addresses.index(frames[0])]
    for match in re.finditer(
        r"(?:^|[，。,；：\n])\s*(?:其中|数组的?)?(前|后|最后)\s*([一二两三四五六七八九]|[1-9]\d?)\s*"
        r"(?:个)?(?:格子?|色块|方块)(?:的)?(?:背景|底色|颜色)?(?:都|均)?(?:是|为)(?:深|浅)?([红黄蓝绿橙紫])色"
        r"(?=[，。；、,;！\n]|$)",
        prose,
    ):
        number = match[2]
        count = _COUNTS[number] if number in _COUNTS else int(number)
        if count > len(row):
            continue
        cells = row[:count] if match[1] == "前" else row[-count:]
        if contradicts_fill(cells, _HUES[match[3]]):
            raise StudyError("TUTOR_CITATION_MISMATCH")


def _check_image_labels(text, refs, state, *, established=()):
    # Only explicit current labels in prose have a verifiable local binding.
    # Code, quoted slide titles and references to previous labels can refer
    # to other numbering schemes. Never rewrite a mismatch as another source.
    times = state.get("observed_ms", [])
    if state.get("screen_layout") not in ("diagram", "fills", "palette", "single") or not times:
        return
    if len(times) < 2 and state["screen_layout"] != "single":
        return
    prose = re.sub(r'```.*?```|`[^`\n]*`|“[^”]*”|"[^"\n]*"', "", text, flags=re.S)
    if state["screen_layout"] in ("palette", "single"):
        # In “图2到图1” the second label has no sentence boundary. Both
        # must resolve in this turn, including in a speech-only explanation.
        prose = re.sub(
            r"(^|[。！？,，;；:：\n]\s*)从?(图\s*[1-9][0-9]*)\s*(?:到|至|与|和|→)\s*(?=图\s*\d)",
            r"\1\2，",
            prose,
        )
        _check_fill_claims(prose, refs, state)
    labels = []
    for match in re.finditer(
        r"(?:^|[。！？,，;；:：\n]\s*|(?=\bcurrent\b))"
        r"(?:当前|本轮|这次的?|current\s+)?(?:图|image)\s*([1-9][0-9]*)(?![0-9]|\.\d)",
        prose,
        flags=re.I,
    ):
        number = match[1]
        if len(number) > len(str(len(times))) or int(number) > len(times):
            raise StudyError("TUTOR_CITATION_MISMATCH")
        labels.append(f"f{times[int(number) - 1]}")
    missing = set(labels).difference(refs)
    if not missing:
        return
    # A comparison may refer back to separately cited observations in this
    # answer. Its first label must still agree with any local image header.
    # Neither dialogue nor an image appearing later can establish a binding.
    local = any(ref.startswith("f") for ref in refs)
    if len(set(labels)) < 2 or not missing.issubset(established) or (local and labels[0] not in refs):
        raise StudyError("TUTOR_CITATION_MISMATCH")


def _image_annotation(text, refs, state):
    # Some completions repeat the exact header next to its figure number.
    # Only consume redundant metadata; a new address or a different ordinal
    # must still fail. Never touch examples inside quoted code.
    times = state.get("observed_ms", [])
    if not times or "```" in text or text.count("`") % 2:
        return text
    parts = text.split("`")
    for number, ms in enumerate(times, 1):
        if f"f{ms}" in refs:
            pattern = rf"((?:图|[Ii]mage )\s*{number})\s*(?:（\[\[f{ms}\]\]）|\(\[\[f{ms}\]\]\))"
            parts[::2] = [re.sub(pattern, r"\1", part) for part in parts[::2]]
    return "`".join(parts)


def _check_spelling(question, text, sources):
    # Speech may describe a name phonetically. Claims about the exact
    # filename or identifier require its spelling at this point's sources.
    if not re.search(
        r"文件名|檔名|函数名|函式名|路径名|file\s*name|function name|exact spelling", question, re.I
    ):
        return
    if not re.search(
        r"讲师|老师|講師|老師|课上|视频|影片|演示|instructor|lecture|video|demo", question, re.I
    ):
        return
    for token in re.findall(r"`([a-zA-Z][\w-]*(?:\.[a-zA-Z]\w*)*)`", text):
        if ("_" in token or "." in token) and not any(
            re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", s) for s in sources
        ):
            raise StudyError("TUTOR_CITATION_MISMATCH")


def _check_conversion(turn, paragraphs):
    # Only check a standalone answer block. Explanations can legitimately
    # mention other values, including a previous result that is being corrected.
    messages = turn.get("checkpoint", {}).get("messages")
    results = answer_blocks("\n".join(paragraphs))
    if not messages or len(results) != 1:
        return
    data = json.loads(messages[-1]["content"])
    if not data.get("arithmetic"):
        return
    working = conversions(turn["learner_text"], data["dialogue"])
    if working != data["arithmetic"]:
        raise StudyError("TUTOR_CITATION_MISMATCH")
    if conflicting_result(results[0], working):
        raise StudyError("TUTOR_CITATION_MISMATCH")


def checked_text(content, rows, turn, *, protocol=PROTOCOL):
    if not isinstance(content, str) or not content.strip():
        raise StudyError("TUTOR_PROTOCOL_FAILURE")
    if content.strip() == "UNSUPPORTED":
        return {"outcome": "insufficient_evidence", "text": LIGHT_ABSTENTION}, {}, []
    if protocol in DIALOGUE_PROTOCOLS and content.strip() == "NEED_DIALOGUE":
        return (
            {
                "outcome": "insufficient_evidence",
                "text": LIGHT_ABSTENTION,
                "needs_dialogue": True,
            },
            {},
            [],
        )
    allowed = addresses(
        rows,
        turn["ordinal"],
        clock_suffix=protocol == PREVIOUS,
        legacy=protocol not in (*_CURRENT_CUES, CHECK_PROTOCOL),
    )
    frames = {f"f{e['start_ms']}": e["evidence_id"] for e in rows if e["source_type"] == "FRAME"}
    used, quotes, paragraphs, missing = set(), {}, [], []
    mentions = {}
    for refs, text in _points(
        content,
        trailing_sources=protocol in ("passages-v3", *POINT_PROTOCOLS),
        inline_points=protocol in POINT_PROTOCOLS,
    ):
        if not text:
            raise StudyError("TUTOR_PROTOCOL_FAILURE")
        if protocol in _CHECKS:
            # A single reply box is bound to a single self-check. Refuse a
            # multi-step answer in its entirety. Punctuation alone cannot
            # establish that a question is useful or leaves the answer open.
            prose = re.sub(r"`[^`\n]+`", "", text)
            if (
                not turn["socratic"]
                or paragraphs
                or refs == ["missing"]
                or "\n" in text
                or not re.fullmatch(r"[^?？]+[?？]", prose)
                or not any(c.isalnum() for c in prose)
            ):
                raise StudyError("TUTOR_PROTOCOL_FAILURE")
        if refs == ["missing"]:
            if text not in turn["learner_text"]:
                raise StudyError("TUTOR_PROTOCOL_FAILURE")
            missing.append(text)
            continue
        if protocol in _ANNOTATED and "[[f" in text:
            text = _image_annotation(text, refs, turn.get("checkpoint", {}))
        if assembled_citation_ids(text) or re.search(r"\[\[?(?:e\d+[-\d]*|f\d+)\b", text):
            raise StudyError("TUTOR_CITATION_MISMATCH")
        prior = (
            {ref for ref, eid in frames.items() if eid in used} if protocol in _CROSS_REFERENCES else set()
        )
        _check_image_labels(text, refs, turn.get("checkpoint", {}), established=prior)
        ids = {}
        for ref in refs:
            if ref in frames:
                eid = frames[ref]
                used.add(eid)
                ids[eid] = []
                quotes[eid] = []
            elif ref in allowed:
                for eid, phrase in allowed[ref].pieces:
                    indices = ids.setdefault(eid, [])
                    saved = quotes.setdefault(eid, [])
                    if phrase not in saved:
                        saved.append(phrase)
                    index = saved.index(phrase)
                    if index not in indices:
                        indices.append(index)
            else:
                raise StudyError("TUTOR_CITATION_MISMATCH")
        if protocol in _ANNOTATED and not frames:
            _check_spelling(
                turn["learner_text"],
                text,
                [turn["learner_text"], *(quotes[eid][i] for eid, indices in ids.items() for i in indices)],
            )
        for eid, indices in ids.items():
            if indices:
                mentions.setdefault(eid, []).append(indices)
        paragraphs.append(text + " " + "".join(f"[{eid}]" for eid in ids))
    if not paragraphs:
        return {"outcome": "insufficient_evidence", "text": LIGHT_ABSTENTION}, {}, missing
    if frames and not used:
        raise StudyError("TUTOR_FRAME_NOT_CITED")
    if protocol == PROTOCOL and not frames and not missing:
        _check_conversion(turn, paragraphs)
    outcome = "socratic_prompt" if turn["socratic"] else "answered"
    reply = {"outcome": outcome, "text": "\n\n".join(paragraphs)}
    # Citations are deduplicated by cue. Two points may refer to different
    # sentences inside it. Index its verified fragments in occurrence order,
    # never by a character offset that differs between Python and the browser.
    groups = {eid: uses for eid, uses in mentions.items() if any(len(use) < len(quotes[eid]) for use in uses)}
    if protocol in ("passages-v6", *_CURRENT_CUES) and groups:
        reply["quote_groups"] = groups
    return reply, quotes, missing
