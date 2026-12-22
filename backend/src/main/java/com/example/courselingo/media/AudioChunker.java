package com.example.courselingo.media;

import java.nio.file.Path;
import java.time.Duration;
import java.util.List;

public interface AudioChunker {

    List<AudioChunk> split(Path audioFile, Path outputDirectory, Duration chunkDuration, int maxChunks);
    default List<AudioChunk> splitMeasured(Path audioFile, Path outputDirectory, Duration chunkDuration,
                                            int maxChunks, long durationMillis) {
        return split(audioFile, outputDirectory, chunkDuration, maxChunks);
    }
}
