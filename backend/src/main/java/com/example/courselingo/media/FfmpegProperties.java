package com.example.courselingo.media;

import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "courselingo.media.ffmpeg")
public record FfmpegProperties(
    String executable,
    String audioFormat,
    int sampleRate,
    int channels,
    long timeoutSeconds
) {

    private static final String SAFE_FORMAT_PATTERN = "[A-Za-z0-9][A-Za-z0-9_-]{0,15}";

    public FfmpegProperties() {
        this("ffmpeg", "wav", 16000, 1, 300);
    }

    public void validate() {
        if (isBlank(executable)
            || isBlank(audioFormat)
            || !audioFormat.matches(SAFE_FORMAT_PATTERN)
            || sampleRate <= 0
            || channels <= 0
            || timeoutSeconds <= 0) {
            throw new BusinessException(ErrorCode.MEDIA_CONFIGURATION_INVALID);
        }
    }

    Duration timeout() {
        return Duration.ofSeconds(timeoutSeconds);
    }

    String normalizedAudioFormat() {
        return audioFormat.toLowerCase();
    }

    String ffprobeExecutable() {
        String normalized = executable == null ? "" : executable.strip();
        if (normalized.toLowerCase(java.util.Locale.ROOT).endsWith("ffmpeg.exe")) {
            return normalized.substring(0, normalized.length() - "ffmpeg.exe".length()) + "ffprobe.exe";
        }
        if (normalized.toLowerCase(java.util.Locale.ROOT).endsWith("ffmpeg")) {
            return normalized.substring(0, normalized.length() - "ffmpeg".length()) + "ffprobe";
        }
        return "ffprobe";
    }

    // Full video/audio metadata can exhaust bounded stdout and leave the subtitle JSON incomplete.
    List<String> subtitleProbeCommand(Path source) {
        return List.of(
            ffprobeExecutable(), "-v", "error", "-print_format", "json=compact=1",
            "-select_streams", "s", "-show_entries",
            "stream=index,codec_type,codec_name:stream_tags=language,title:stream_disposition=default",
            source.toString()
        );
    }

    private static boolean isBlank(String value) {
        return value == null || value.isBlank();
    }
}
