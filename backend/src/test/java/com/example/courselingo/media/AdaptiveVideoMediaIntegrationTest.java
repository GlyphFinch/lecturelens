package com.example.courselingo.media;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.awt.image.BufferedImage;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.TimeUnit;
import javax.imageio.ImageIO;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class AdaptiveVideoMediaIntegrationTest {

    @TempDir
    private Path tempDir;

    @Test
    void extractsMatchingSubtitlesWhenFullStreamMetadataWouldExceedProcessCapture() throws Exception {
        Assumptions.assumeTrue(commandAvailable("ffmpeg"), "FFmpeg is not installed");
        Assumptions.assumeTrue(commandAvailable("ffprobe"), "FFprobe is not installed");
        var captions = Files.writeString(tempDir.resolve("captions.srt"), """
            1
            00:00:00,000 --> 00:00:01,000
            first

            2
            00:00:01,000 --> 00:00:02,000
            second
            """);
        var video = tempDir.resolve("multilingual.mp4");
        var executor = new ProcessBuilderFfmpegProcessExecutor();
        var create = executor.execute(List.of(
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=32x32:r=1:d=2",
            "-f", "lavfi", "-i", "anullsrc=r=16000:d=2", "-i", captions.toString(),
            "-map", "0", "-map", "1", "-map", "2", "-map", "2", "-map", "2", "-map", "2",
            "-metadata:s:s:0", "language=deu", "-metadata:s:s:1", "language=spa",
            "-metadata:s:s:2", "language=fra", "-metadata:s:s:3", "language=eng",
            "-c:v", "mpeg4", "-c:a", "aac", "-c:s", "mov_text", video.toString()
        ), Duration.ofSeconds(30));
        assertThat(create.exitCode()).as(create.stderr()).isZero();

        var extractor = new EmbeddedSubtitleTranscriptExtractor(
            new FfmpegProperties(), executor, new EmbeddedSubtitleTranscriptProperties(), new ObjectMapper());
        var transcript = extractor.extract(video, "en", 2_000L).orElseThrow();
        assertThat(transcript.streamIndex()).isEqualTo(5);
        assertThat(transcript.segments()).singleElement()
            .satisfies(segment -> assertThat(segment.text()).isEqualTo("first second"));
    }

    @Test
    void probesScansAndSamplesSyntheticVideoWithRealFfmpeg() throws Exception {
        Assumptions.assumeTrue(commandAvailable("ffmpeg"), "FFmpeg is not installed");
        Assumptions.assumeTrue(commandAvailable("ffprobe"), "FFprobe is not installed");
        Path video = tempDir.resolve("two-scenes.mp4");
        Process create = new ProcessBuilder(List.of(
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=red:s=640x360:r=12:d=2",
            "-f", "lavfi", "-i", "color=c=blue:s=640x360:r=12:d=2",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p",
            "-c:v", "mpeg4", video.toString()
        )).redirectErrorStream(true).start();
        assertThat(create.waitFor(30, TimeUnit.SECONDS)).isTrue();
        assertThat(create.exitValue()).isZero();
        assertThat(video).isNotEmptyFile();

        FfmpegProperties properties = new FfmpegProperties();
        ProcessBuilderFfmpegProcessExecutor executor = new ProcessBuilderFfmpegProcessExecutor();
        VideoMetadata metadata = new FfprobeVideoMetadataProbe(properties, executor)
            .probe(video, Duration.ofSeconds(20));
        Path scanWorkspace = tempDir.resolve("scan");
        List<SceneDetectionPoint> scenes = new FfmpegVideoSceneScanner(properties, executor)
            .scan(video, scanWorkspace, 480, 0.20d, Duration.ofSeconds(30));
        Path frame = new FfmpegVideoFrameSampler(properties, executor)
            .sample(video, 2_500L, tempDir.resolve("sample.png"), 480, Duration.ofSeconds(20));
        VideoFrameBatchResult batch = new FfmpegVideoFrameBatchSampler(properties, executor).sample(
            video,
            List.of(
                new VideoFrameSampleRequest(500L, tempDir.resolve("batch-0500.png")),
                new VideoFrameSampleRequest(2_500L, tempDir.resolve("batch-2500.png")),
                new VideoFrameSampleRequest(3_500L, tempDir.resolve("batch-3500.png"))
            ),
            480,
            Duration.ofSeconds(30)
        );
        BufferedImage image = ImageIO.read(frame.toFile());

        assertThat(metadata.hasVideoStream()).isTrue();
        assertThat(metadata.durationMillis()).isBetween(3_900L, 4_100L);
        assertThat(metadata.width()).isEqualTo(640);
        assertThat(metadata.height()).isEqualTo(360);
        assertThat(metadata.framesPerSecond()).isBetween(11.5d, 12.5d);
        assertThat(scenes).anyMatch(point -> point.timestampMillis() >= 1_800L && point.timestampMillis() <= 2_200L);
        assertThat(image).isNotNull();
        assertThat(image.getWidth()).isEqualTo(480);
        assertThat(batch.ffmpegProcessCount()).isOne();
        assertThat(batch.succeededCount()).isEqualTo(3);
        assertThat(batch.failedCount()).isZero();
        assertThat(batch.samples()).allSatisfy(sample -> assertThat(sample.imagePath()).isNotEmptyFile());
        assertThat(Files.exists(scanWorkspace.resolve("scene-metadata.log"))).isFalse();

        var timing = VideoFrameSampleRequest.Timing.ON_SCREEN;
        var screen = List.of(
            new VideoFrameSampleRequest(1_999, tempDir.resolve("before.jpg"), timing),
            new VideoFrameSampleRequest(2_000, tempDir.resolve("cut.jpg"), timing),
            new VideoFrameSampleRequest(3_999, tempDir.resolve("last.jpg"), timing)
        );
        var sampler = new FfmpegVideoFrameBatchSampler(properties, executor);
        assertThat(sampler.sample(video, screen, 480, Duration.ofSeconds(10)).succeededCount()).isEqualTo(3);
        for (var request : screen) {
            BufferedImage displayed = ImageIO.read(request.outputImage().toFile());
            var pixel = new java.awt.Color(displayed.getRGB(100, 100));
            if (request.timestampMillis() < 2_000) {
                assertThat(pixel.getRed()).isGreaterThan(245);
            } else {
                assertThat(pixel.getBlue()).isGreaterThan(245);
            }
        }
        var preview = new VideoFrameSampleRequest(1_999, tempDir.resolve("replayed.jpg"), timing);
        sampler.sample(video, List.of(preview), 480, Duration.ofSeconds(10));
        assertThat(Files.mismatch(screen.getFirst().outputImage(), preview.outputImage())).isEqualTo(-1L);
    }

    @Test
    void honorsRotationMetadataAndDoesNotUpscalePortraitDisplayWidth() throws Exception {
        Assumptions.assumeTrue(commandAvailable("ffmpeg"), "FFmpeg is not installed");
        Assumptions.assumeTrue(commandAvailable("ffprobe"), "FFprobe is not installed");
        Path base = tempDir.resolve("landscape.mp4");
        Path rotated = tempDir.resolve("rotated.mp4");
        Process create = new ProcessBuilder(List.of(
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=s=640x360:r=12:d=1",
            "-c:v", "mpeg4", base.toString()
        )).redirectErrorStream(true).start();
        assertThat(create.waitFor(30, TimeUnit.SECONDS)).isTrue();
        assertThat(create.exitValue()).isZero();
        Process rotate = new ProcessBuilder(List.of(
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-display_rotation:v:0", "90", "-i", base.toString(), "-c", "copy", rotated.toString()
        )).redirectErrorStream(true).start();
        assertThat(rotate.waitFor(30, TimeUnit.SECONDS)).isTrue();
        assertThat(rotate.exitValue()).isZero();

        FfmpegProperties properties = new FfmpegProperties();
        ProcessBuilderFfmpegProcessExecutor executor = new ProcessBuilderFfmpegProcessExecutor();
        VideoMetadata metadata = new FfprobeVideoMetadataProbe(properties, executor)
            .probe(rotated, Duration.ofSeconds(20));
        Path frame = new FfmpegVideoFrameSampler(properties, executor)
            .sample(rotated, 250L, tempDir.resolve("rotated.png"), 480, Duration.ofSeconds(20));
        BufferedImage image = ImageIO.read(frame.toFile());

        assertThat(metadata.rotationDegrees()).isIn(90, 270);
        assertThat(metadata.displayWidth()).isEqualTo(360);
        assertThat(metadata.displayHeight()).isEqualTo(640);
        assertThat(image.getWidth()).isEqualTo(360);
        assertThat(image.getHeight()).isEqualTo(640);
    }

    private static boolean commandAvailable(String command) {
        try {
            Process process = new ProcessBuilder(command, "-version").redirectErrorStream(true).start();
            return process.waitFor(10, TimeUnit.SECONDS) && process.exitValue() == 0;
        } catch (Exception ignored) {
            return false;
        }
    }
}
