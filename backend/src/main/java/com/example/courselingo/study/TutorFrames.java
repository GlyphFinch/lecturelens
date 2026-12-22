package com.example.courselingo.study;

import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.media.MediaPlaybackService;
import com.example.courselingo.media.VideoFrameBatchSampler;
import com.example.courselingo.media.VideoFrameSampleRequest;
import com.example.courselingo.media.VideoFrameSampleRequest.Timing;
import com.example.courselingo.media.VideoMetadata;
import com.example.courselingo.media.VideoMetadataProbe;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import org.springframework.stereotype.Service;

/** On-demand reading of pixels. No model, client file, URL or persistent frame store. */
@Service
public class TutorFrames {
    // A comparison may need the setup, the operation and its result. Cap decoder
    // work and the wire image budget even for authenticated internal callers.
    static final int MAX_FRAMES = 3;
    private static final int JPEG_LIMIT = 2 * 1024 * 1024;
    // Preserve fine slide text at laptop resolution. Limit both axes on portrait videos.
    private static final int MAX_EDGE = 1600;
    // One row of three on a laptop, two columns on a phone. This bounds
    // simultaneous FFmpeg seeks separately from the model's image budget.
    private static final int CONTACT_SHEET_SIZE = 6;
    private static final int THUMBNAIL_EDGE = 640;
    private static final long FINE_STEP_MS = 1000; // match the visible clock precision
    // Leave a decoder available for a learner already generating an answer.
    private final Semaphore browsing = new Semaphore(1, true);
    // Leave headroom for concurrent playback and ingestion on a modest course host.
    private final Semaphore decoders = new Semaphore(2, true);
    // The Agent allows 15s including up to 3s to probe and 9s to decode.
    // Both queues share this allowance, leaving 1s for checks and transport.
    private static final Duration QUEUE_TIMEOUT = Duration.ofSeconds(2);
    private final StudyEvidenceAuthority authority;
    private final MediaPlaybackService media;
    private final VideoMetadataProbe metadata;
    private final VideoFrameBatchSampler sampler;

    public TutorFrames(StudyEvidenceAuthority authority, MediaPlaybackService media,
                       VideoMetadataProbe metadata, VideoFrameBatchSampler sampler) {
        this.authority = authority;
        this.media = media;
        this.metadata = metadata;
        this.sampler = sampler;
    }

    public record Request(Long owner_id, String course_id, Long revision, List<Long> frame_ms,
                          List<String> frame_ids) {
        public Request(Long owner, String course, Long revision, List<Long> times) {
            this(owner, course, revision, times, null);
        }
    }
    public record Frame(String evidence_id, long at_ms, byte[] jpeg) {}

    public record Thumbnail(long startMs, long endMs, long atMs, boolean expandable, byte[] jpeg) {}
    public record Sheet(long revision, long durationMs, long startMs, long endMs, List<Thumbnail> items) {}

    static boolean validPositions(List<Long> times) {
        return times.size() <= MAX_FRAMES && times.stream().allMatch(t -> t != null && t >= 0)
                && times.stream().distinct().count() == times.size();
    }

    public List<Frame> read(Request request) {
        if (request == null || request.owner_id() == null || request.owner_id() <= 0
                || request.course_id() == null || request.course_id().isBlank()
                || request.revision() == null || request.revision() < 0 || request.frame_ms() == null
                || request.frame_ms().isEmpty() || !validPositions(request.frame_ms()))
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        var expected = request.frame_ids();
        if (expected != null && (expected.size() != request.frame_ms().size()
                || expected.stream().anyMatch(id -> id == null || !id.matches("[0-9a-f]{64}"))))
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        return decode(request, (path,meta) -> {
            if (request.frame_ms().stream().anyMatch(ms -> ms >= meta.durationMillis()))
                throw new BusinessException(ErrorCode.MEDIA_INPUT_INVALID);
            int width = width(meta, MAX_EDGE);
            long deadline = System.nanoTime() + DECODE_TIMEOUT.toNanos();
            var frames = extract(request, path, width, Timing.ON_SCREEN, DECODE_TIMEOUT);
            if (expected == null || matches(frames, expected)) return frames;

            // Older saved comparisons used the first frame at or after the
            // clock. Never substitute new pixels for a student's pinned evidence.
            Duration left = Duration.ofNanos(deadline - System.nanoTime());
            if (!left.isPositive()) throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE);
            var legacy = extract(request, path, width, Timing.AT_OR_AFTER, left);
            if (!matches(legacy, expected)) throw new BusinessException(ErrorCode.STUDY_CONFLICT);
            return legacy;
        });
    }

    private static boolean matches(List<Frame> frames, List<String> expected) {
        return frames.stream().map(Frame::evidence_id).toList().equals(expected);
    }

    /** Navigation only. The Agent re-reads original pixels for any chosen instant. */
    public Sheet browse(long owner, String course, long revision, long start, Long end) {
        if (start < 0 || revision < 0 || (end != null && end <= start))
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        var scope = new Request(owner,course,revision,List.of());
        return decode(scope, (path,meta) -> {
            long stop = end == null ? meta.durationMillis() : end;
            if (start >= stop || stop > meta.durationMillis())
                throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
            long length = stop - start;
            int count = (int)Math.min(CONTACT_SHEET_SIZE, Math.ceilDiv(length, FINE_STEP_MS));
            long[] boundaries = new long[count + 1];
            var times = new ArrayList<Long>();
            boundaries[0] = start;
            for (int i = 0; i < count; i++) {
                long span = length / count + (i < length % count ? 1 : 0);
                boundaries[i + 1] = boundaries[i] + span;
                times.add(boundaries[i] + span / 2);
            }
            var frames = extract(new Request(owner,course,revision,times), path, width(meta,THUMBNAIL_EDGE),
                Timing.ON_SCREEN, DECODE_TIMEOUT);
            var thumbnails = new ArrayList<Thumbnail>();
            for (int i = 0; i < count; i++) {
                var frame = frames.get(i);
                thumbnails.add(new Thumbnail(boundaries[i], boundaries[i + 1], frame.at_ms(),
                    boundaries[i + 1] - boundaries[i] > FINE_STEP_MS, frame.jpeg()));
            }
            return new Sheet(revision,meta.durationMillis(),start,stop,thumbnails);
        });
    }

    private static int width(VideoMetadata meta, int edge) {
        return (int)Math.min(edge, (long)edge * meta.displayWidth() / meta.displayHeight());
    }

    @FunctionalInterface private interface Decoder<T> {
        T read(Path path, VideoMetadata metadata) throws IOException;
    }

    private <T> T decode(Request request, Decoder<T> decoder) {
        check(request);
        long until = System.nanoTime() + QUEUE_TIMEOUT.toNanos();
        boolean sheet = request.frame_ms().isEmpty();
        if (sheet) acquire(browsing, until);
        try {
            acquire(decoders, until);
            try {
                var path = media.ownedTaskSource(request.course_id(),request.owner_id());
                var meta = metadata.probe(path, Duration.ofSeconds(3));
                if (!meta.hasVideoStream() || meta.displayWidth() <= 0 || meta.displayHeight() <= 0)
                    throw new BusinessException(ErrorCode.MEDIA_INPUT_INVALID);
                var result = decoder.read(path,meta);
                check(request);
                return result;
            } catch (IOException e) {
                throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE, e);
            } finally {
                decoders.release();
            }
        } finally {
            if (sheet) browsing.release();
        }
    }

    private static void acquire(Semaphore permits, long until) {
        try {
            long remaining = until - System.nanoTime();
            if (remaining <= 0 || !permits.tryAcquire(remaining, TimeUnit.NANOSECONDS))
                throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE, e);
        }
    }

    void check(Request request) {
        if (authority.current(request.course_id(), request.owner_id(), false) != request.revision())
            throw new BusinessException(ErrorCode.STUDY_CONFLICT);
    }

    // Bounded by the Agent's read timeout including metadata and transport.
    private static final Duration DECODE_TIMEOUT = Duration.ofSeconds(9);

    private List<Frame> extract(Request request, Path path, int width, Timing timing, Duration timeout) throws IOException {
        Path dir = Files.createTempDirectory("tutor-frames-");
        var batch = request.frame_ms().stream().map(ms ->
            new VideoFrameSampleRequest(ms, dir.resolve(ms + ".jpg"), timing)).toList();
        try {
            var result = sampler.sample(path, batch, width, timeout);
            if (result.failedCount() != 0 || result.succeededCount() != batch.size())
                throw new BusinessException(ErrorCode.MEDIA_SOURCE_NOT_FOUND);
            var frames = new ArrayList<Frame>();
            for (var sample : batch) {
                var file = sample.outputImage();
                if (!Files.isRegularFile(file) || Files.size(file) > JPEG_LIMIT)
                    throw new BusinessException(ErrorCode.MEDIA_OUTPUT_INVALID);
                var bytes = Files.readAllBytes(file);
                if (bytes.length < 4 || bytes[0] != (byte) 0xff || bytes[1] != (byte) 0xd8
                        || bytes[bytes.length-2] != (byte) 0xff || bytes[bytes.length-1] != (byte) 0xd9)
                    throw new BusinessException(ErrorCode.MEDIA_OUTPUT_INVALID);
                long ms = sample.timestampMillis();
                String identity = "tutor-frame-v1\n" + request.owner_id() + "\n" + request.course_id()
                        + "\n" + request.revision() + "\n" + ms + "\n" + sha256(bytes);
                frames.add(new Frame(sha256(identity.getBytes(StandardCharsets.UTF_8)), ms, bytes));
            }
            return frames;
        } finally {
            // A partially successful batch is never delivered as a complete comparison.
            for (var sample : batch) Files.deleteIfExists(sample.outputImage());
            Files.deleteIfExists(dir);
        }
    }

    private static String sha256(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }
}
