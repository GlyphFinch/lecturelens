package com.example.courselingo.media;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.example.courselingo.common.exception.BusinessException;
import org.junit.jupiter.api.Test;

class FfmpegAudioChunkerTest {
    @Test
    void sharesShortOutroWithPreviousChunkWithoutExceedingTheOriginalCap() {
        var cuts = FfmpegAudioChunker.boundaries(627008, 24000, 27);
        assertThat(cuts).hasSize(26).endsWith(600000L, 613504L);
        assertThat(FfmpegAudioChunker.boundaries(48000, 24000, 2)).containsExactly(24000L);
        assertThat(FfmpegAudioChunker.boundaries(54000, 24000, 3)).containsExactly(24000L, 48000L);
        assertThat(FfmpegAudioChunker.boundaries(2800, 24000, 1)).isEmpty();
        assertThatThrownBy(() -> FfmpegAudioChunker.boundaries(627008, 24000, 26))
            .isInstanceOf(BusinessException.class);
    }

    @Test
    void usesActualWavFramesInsteadOfNominalPacketCuts(@org.junit.jupiter.api.io.TempDir java.nio.file.Path dir)
        throws Exception {
        var path = dir.resolve("clip.wav");
        int frames = 16006;
        try (var in = new javax.sound.sampled.AudioInputStream(
            new java.io.ByteArrayInputStream(new byte[frames * 2]),
            new javax.sound.sampled.AudioFormat(16000, 16, 1, true, false), frames)) {
            javax.sound.sampled.AudioSystem.write(in, javax.sound.sampled.AudioFileFormat.Type.WAVE, path.toFile());
        }
        var files = java.util.List.of(path, path, path);
        assertThat(FfmpegAudioChunker.measuredCuts(files, 3001L)).containsExactly(1000L, 2001L);
        assertThatThrownBy(() -> FfmpegAudioChunker.measuredCuts(files, 2000L)).isInstanceOf(java.io.IOException.class);
    }
}
