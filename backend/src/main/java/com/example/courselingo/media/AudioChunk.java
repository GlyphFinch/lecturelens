package com.example.courselingo.media;

import java.nio.file.Path;
import java.util.List;
import com.example.courselingo.media.SilenceAudioChunkPlanner.Silence;

public record AudioChunk(
    int index,
    long offsetMillis,
    Path audioFile,
    long endMillis,
    com.example.courselingo.ai.asr.TranscriptTimingSource timingSource,
    String timingReason,
    List<Silence> pauses
) {

    public AudioChunk(int index,long offsetMillis,Path audioFile) {
        this(index,offsetMillis,audioFile,-1,com.example.courselingo.ai.asr.TranscriptTimingSource.ESTIMATED,null);
    }

    public AudioChunk(int index, long offsetMillis, Path audioFile, long endMillis,
                      com.example.courselingo.ai.asr.TranscriptTimingSource timingSource, String timingReason) {
        this(index, offsetMillis, audioFile, endMillis, timingSource, timingReason, List.of());
    }

    public AudioChunk {
        pauses = List.copyOf(pauses);
        if (index < 0) {
            throw new IllegalArgumentException("audio chunk index must not be negative");
        }
        if (offsetMillis < 0) {
            throw new IllegalArgumentException("audio chunk offset must not be negative");
        }
        if (audioFile == null) {
            throw new IllegalArgumentException("audio chunk file is required");
        }
        if (endMillis != -1 && endMillis <= offsetMillis) throw new IllegalArgumentException("Audio clip end must follow its start");
    }
}
