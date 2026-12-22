package com.example.courselingo.ai.asr;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.util.stream.Collectors;
import org.junit.jupiter.api.Test;

class BailianWordTimingsTest {
    private static final ObjectMapper JSON = new ObjectMapper();

    private static ObjectNode sentence(String... parts) {
        var sentence = JSON.createObjectNode().put("sentence_end", true);
        var words = sentence.putArray("words");
        for (int i = 0; i < parts.length; i++) {
            words.addObject().put("text", parts[i]).put("fixed", true)
                .put("begin_time", i * 2000).put("end_time", (i + 1) * 2000);
        }
        return sentence;
    }

    @Test
    void keepsIdentifierPiecesTogetherAndPreservesPauses() {
        var text = "Read the value in getInputStream then close the resource carefully.";
        var input = sentence("Read", " the", " value", " in", " get", "Input", "Stream", " then", " close",
            " the", " resource", " carefully.");
        var cues = BailianWordTimings.cues(input, text, 24000);
        assertThat(cues).hasSizeGreaterThan(1);
        assertThat(cues.stream().map(TranscribedSegment::text).collect(Collectors.joining(" "))).isEqualTo(text);
        assertThat(cues).anySatisfy(cue -> assertThat(cue.text()).contains("getInputStream"));
    }

    @Test
    void breaksChineseSentencesWithoutAddingSpacesOrSplittingSupplementaryCharacters() {
        var input = sentence("首先", "查看", "数", "组", "。", "然后", "选择", "第", "一个", "值𠀀", "。");
        String text = "首先查看数组。然后选择第一个值𠀀。";
        var cues = BailianWordTimings.cues(input, text, 22000);
        assertThat(cues).extracting(TranscribedSegment::text).containsExactly("首先查看数组。", "然后选择第一个值𠀀。");
    }

    @Test
    void rejectsInconsistentTranscriptAndIgnoresBlankTokensAtTheEdges() {
        var input = sentence("  ", "One", "  ", "more.", " ");
        var cues = BailianWordTimings.cues(input, "One  more.", 10000);
        assertThat(cues).containsExactly(new TranscribedSegment(0, 2000, 8000, "One  more.", TranscriptTimingSource.ASR, null));
        assertThat(BailianWordTimings.cues(input, "Earlier. One  more.", 10000)).isEmpty();
        assertThat(BailianWordTimings.cues(input, "One  more.", 5000)).isEmpty();
    }
}
