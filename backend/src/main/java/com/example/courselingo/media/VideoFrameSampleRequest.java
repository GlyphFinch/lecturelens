package com.example.courselingo.media;

import java.nio.file.Path;
import java.util.Objects;

/** One exact video timestamp and its caller-owned output path. */
public record VideoFrameSampleRequest(long timestampMillis, Path outputImage, Timing timing) {
    public enum Timing { AT_OR_AFTER, ON_SCREEN }

    public VideoFrameSampleRequest(long timestampMillis, Path outputImage) {
        this(timestampMillis, outputImage, Timing.AT_OR_AFTER);
    }

    public VideoFrameSampleRequest {
        timestampMillis = Math.max(0L, timestampMillis);
        Objects.requireNonNull(outputImage, "outputImage");
        Objects.requireNonNull(timing, "timing");
    }
}
