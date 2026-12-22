package com.example.courselingo.task.runner;

import static org.assertj.core.api.Assertions.assertThat;

import com.example.courselingo.ai.asr.TranscribedSegment;
import com.example.courselingo.ai.asr.TranscriptTimingSource;
import java.util.ArrayList;
import java.util.stream.Collectors;
import org.junit.jupiter.api.Test;

class EstimatedSpeechCuesTest {
    @Test
    void preservesContentAndMeasuredWindowForBothLanguages() {
        var cues = new ArrayList<TranscribedSegment>();
        String words = "Combine two items. Merge the next pair. Continue to the next level. Repeat the process.";
        EstimatedSpeechCues.append(cues, 24000, 64000, words);
        assertThat(cues.size()).isGreaterThan(1);
        assertThat(cues.stream().map(TranscribedSegment::text).collect(Collectors.joining(" "))).isEqualTo(words);
        var before = cues.size();
        EstimatedSpeechCues.append(cues, 64000, 91000, "合并两个元素。检查下一组。合并子数组。");
        assertThat(cues.size()).isGreaterThan(before + 1);
        assertThat(cues.getLast().endMillis()).isEqualTo(91000);
        for (int i = 0; i < cues.size(); i++) {
            assertThat(cues.get(i).index()).isEqualTo(i);
            assertThat(cues.get(i).timingSource()).isEqualTo(TranscriptTimingSource.ESTIMATED);
            assertThat(cues.get(i).startMillis()).isEqualTo(i == 0 ? 24000 : cues.get(i - 1).endMillis());
        }
    }

    @Test
    void excludesSilentIntroAndOutroFromSpeakingRate() {
        var cues = new ArrayList<TranscribedSegment>();
        EstimatedSpeechCues.append(cues, 10000, 30000, "First one. Last pair.", java.util.List.of(
            new com.example.courselingo.media.SilenceAudioChunkPlanner.Silence(9000, 14000),
            new com.example.courselingo.media.SilenceAudioChunkPlanner.Silence(21400, 21800),
            new com.example.courselingo.media.SilenceAudioChunkPlanner.Silence(29000, 32000)));
        assertThat(cues).hasSize(2);
        assertThat(cues.getFirst().endMillis()).isEqualTo(21600);
        assertThat(cues.getLast().startMillis()).isEqualTo(21600);
        assertThat(cues.getLast().endMillis()).isEqualTo(30000);
    }
}
