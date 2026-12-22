package com.example.courselingo.media;

import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.ai.asr.TranscriptTimingSource;
import com.example.courselingo.media.SilenceAudioChunkPlanner.Silence;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.Comparator;
import java.util.List;
import org.springframework.stereotype.Service;

@Service
public class FfmpegAudioChunker implements AudioChunker {

    private static final String ASR_CHUNK_LIMIT_MESSAGE =
        "视频语音转写分片数量超过当前上限，请提高 ASR_CHUNK_MAX_CHUNKS 或使用更短视频后重试";

    private final FfmpegProperties properties;
    private final FfmpegProcessExecutor processExecutor;

    public FfmpegAudioChunker(FfmpegProperties properties, FfmpegProcessExecutor processExecutor) {
        this.properties = properties;
        this.processExecutor = processExecutor;
    }

    @Override
    public List<AudioChunk> split(Path audioFile, Path outputDirectory, Duration chunkDuration, int maxChunks) {
        validate(audioFile, outputDirectory, chunkDuration, maxChunks);
        return splitMeasured(audioFile, outputDirectory, chunkDuration, maxChunks,
            new JavaSoundAudioDurationProbe().probeDurationMillis(audioFile));
    }

    @Override
    public List<AudioChunk> splitMeasured(Path audioFile, Path outputDirectory, Duration chunkDuration,
                                          int maxChunks, long durationMillis) {
        validate(audioFile, outputDirectory, chunkDuration, maxChunks);
        properties.validate();
        List<Long> cuts = boundaries(durationMillis, chunkDuration.toMillis(), maxChunks);
        var pauses = detectPauses(audioFile, durationMillis);
        String times = cuts.stream().map(ms -> java.math.BigDecimal.valueOf(ms, 3).toPlainString())
            .collect(java.util.stream.Collectors.joining(","));
        Path normalizedInput = audioFile.toAbsolutePath().normalize();
        Path normalizedOutput = outputDirectory.toAbsolutePath().normalize();
        try {
            Files.createDirectories(normalizedOutput);
        } catch (IOException exception) {
            throw new BusinessException(ErrorCode.MEDIA_OUTPUT_INVALID, "ASR chunk workspace is not available", exception);
        }

        Path pattern = normalizedOutput.resolve("chunk-%09d." + properties.normalizedAudioFormat());
        List<String> command = List.of(
            properties.executable(),
            "-y",
            "-i",
            normalizedInput.toString(),
            "-vn",
            "-f",
            "segment",
            cuts.isEmpty() ? "-segment_time" : "-segment_times",
            cuts.isEmpty() ? java.math.BigDecimal.valueOf(chunkDuration.toMillis(), 3).toPlainString() : times,
            "-reset_timestamps",
            "1",
            "-ar",
            String.valueOf(properties.sampleRate()),
            "-ac",
            String.valueOf(properties.channels()),
            pattern.toString()
        );
        FfmpegProcessResult result = execute(command);
        if (result.timedOut()) {
            throw new BusinessException(ErrorCode.MEDIA_FFMPEG_TIMEOUT, "FFmpeg ASR chunking timed out");
        }
        if (result.exitCode() != 0) {
            throw new BusinessException(ErrorCode.MEDIA_FFMPEG_FAILED, "FFmpeg ASR chunking failed");
        }
        return listChunks(normalizedOutput, cuts, maxChunks, pauses, durationMillis);
    }

    private FfmpegProcessResult execute(List<String> command) {
        try {
            return processExecutor.execute(command, properties.timeout());
        } catch (InterruptedException exception) {
            Thread.currentThread().interrupt();
            throw new BusinessException(ErrorCode.MEDIA_FFMPEG_FAILED, "FFmpeg ASR chunking was interrupted", exception);
        } catch (IOException exception) {
            throw new BusinessException(ErrorCode.MEDIA_FFMPEG_FAILED, "FFmpeg ASR chunking could not start", exception);
        }
    }

    // Leave enough speech context around the closing phrase instead of submitting a few
    // seconds of outro on their own. Redistribute the last pair without exceeding the size cap.
    private static final long MIN_TAIL_MILLIS = 5_000;

    static List<Long> boundaries(long duration, long interval, int maxChunks) {
        if (duration <= 0 || interval <= 0 || (duration - 1) / interval >= maxChunks) {
            throw new BusinessException(ErrorCode.COMMON_VALIDATION_FAILED, ASR_CHUNK_LIMIT_MESSAGE);
        }
        List<Long> cuts = new java.util.ArrayList<>();
        for (long at = interval; at < duration; at += interval) cuts.add(at);
        if (!cuts.isEmpty() && duration - cuts.getLast() < MIN_TAIL_MILLIS) {
            long start = cuts.getLast() - interval;
            cuts.set(cuts.size() - 1, start + (duration - start) / 2);
        }
        return cuts;
    }

    private List<Silence> detectPauses(Path audio, long duration) {
        try {
            // Pause observations affect only estimated cues. Keep ASR input bytes and request boundaries stable.
            return new SilenceAudioChunkPlanner(properties, processExecutor).detect(audio, duration, -35, 160);
        } catch (BusinessException error) {
            if (Thread.currentThread().isInterrupted() || error.errorCode() == ErrorCode.MEDIA_FFMPEG_TIMEOUT) throw error;
            // Optional acoustic hints may be absent, e.g. when the capture buffer fills on a long course.
            return List.of();
        }
    }

    private List<AudioChunk> listChunks(Path outputDirectory, List<Long> cuts, int maxChunks,
                                                List<Silence> pauses, long duration) {
        try (var paths = Files.list(outputDirectory)) {
            List<Path> files = paths
                .filter(Files::isRegularFile)
                .filter(path -> path.getFileName().toString().startsWith("chunk-"))
                .sorted(Comparator.comparing(path -> path.getFileName().toString()))
                .toList();
            if (files.isEmpty()) {
                throw new BusinessException(ErrorCode.MEDIA_FFMPEG_FAILED, "FFmpeg ASR chunking produced no chunks");
            }
            if (files.size() > maxChunks) {
                throw new BusinessException(ErrorCode.COMMON_VALIDATION_FAILED, ASR_CHUNK_LIMIT_MESSAGE);
            }
            if (files.size() != cuts.size() + 1) {
                throw new BusinessException(ErrorCode.MEDIA_FFMPEG_FAILED, "ASR chunk boundaries do not match audio");
            }
            var boundaries = "wav".equals(properties.normalizedAudioFormat())
                ? measuredCuts(files, duration) : cuts;
            return java.util.stream.IntStream.range(0, files.size())
                .mapToObj(index -> {
                    long start = index == 0 ? 0L : boundaries.get(index - 1);
                    long end = index == boundaries.size() ? duration : boundaries.get(index);
                    var hints = pauses.stream().filter(p -> p.end() > start && p.start() < end).toList();
                    return new AudioChunk(index, start, files.get(index), end, TranscriptTimingSource.ESTIMATED, null, hints);
                })
                .toList();
        } catch (IOException exception) {
            throw new BusinessException(ErrorCode.MEDIA_OUTPUT_INVALID, "ASR chunk workspace cannot be read", exception);
        }
    }

    // The segment muxer cuts at a packet boundary after the requested time. Source offsets
    // must follow the PCM samples actually submitted, without accumulating rounded clip lengths.
    static List<Long> measuredCuts(List<Path> files, long duration) throws IOException {
        var measured = new java.util.ArrayList<Long>();
        double elapsed = 0;
        for (int i = 0; i < files.size() - 1; i++) {
            try (var wav = javax.sound.sampled.AudioSystem.getAudioInputStream(files.get(i).toFile())) {
                float rate = wav.getFormat().getFrameRate();
                if (!Float.isFinite(rate) || rate <= 0 || wav.getFrameLength() <= 0) {
                    throw new IOException("Invalid WAV clip");
                }
                elapsed += wav.getFrameLength() * 1000.0 / rate;
                long cut = Math.round(elapsed);
                if (cut <= (measured.isEmpty() ? 0 : measured.getLast()) || cut >= duration) {
                    throw new IOException("WAV clip outside source range");
                }
                measured.add(cut);
            } catch (javax.sound.sampled.UnsupportedAudioFileException error) {
                throw new IOException("Could not read WAV clip", error);
            }
        }
        return measured;
    }

    private static void validate(Path audioFile, Path outputDirectory, Duration chunkDuration, int maxChunks) {
        if (audioFile == null || !Files.isRegularFile(audioFile)) {
            throw new BusinessException(ErrorCode.MEDIA_INPUT_INVALID);
        }
        if (outputDirectory == null) {
            throw new BusinessException(ErrorCode.MEDIA_OUTPUT_INVALID);
        }
        if (chunkDuration == null || chunkDuration.isZero() || chunkDuration.isNegative()) {
            throw new BusinessException(ErrorCode.COMMON_VALIDATION_FAILED, "ASR chunk duration must be positive");
        }
        if (maxChunks <= 0) {
            throw new BusinessException(ErrorCode.COMMON_VALIDATION_FAILED, "ASR max chunk count must be positive");
        }
    }
}
