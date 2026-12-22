package com.example.courselingo.study;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.example.courselingo.auth.dto.CurrentUserResponse;
import com.example.courselingo.auth.service.CurrentUserService;
import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.media.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;

class TutorFramesTest {
    private final StudyEvidenceAuthority authority = mock(StudyEvidenceAuthority.class);
    private final MediaPlaybackService media = mock(MediaPlaybackService.class);
    private final VideoMetadataProbe probe = mock(VideoMetadataProbe.class);
    private final VideoFrameBatchSampler sampler = mock(VideoFrameBatchSampler.class);
    private final CurrentUserService users = mock(CurrentUserService.class);
    private final StudyTransport transport = mock(StudyTransport.class);
    private final StudyProperties settings = new StudyProperties();
    private final ObjectMapper json = new ObjectMapper();
    private final TutorFrames reader = new TutorFrames(authority,media,probe,sampler);
    private final TutorFrameController controller = new TutorFrameController(users,settings,transport,json,reader);
    private final TutorFrames.Request scope = new TutorFrames.Request(42L, "task_example", 5L, List.of(400L, 0L));
    private final List<Path> paths = Collections.synchronizedList(new ArrayList<>());
    private final Path source = Path.of("owned.example");
    private byte pixel;
    private byte legacyPixel;
    private final List<VideoFrameSampleRequest.Timing> timings = Collections.synchronizedList(new ArrayList<>());
    private boolean partial;

    @Test void rectanglePreviewReturnsOnlyPinnedOriginalsAndNoModelAction() {
        var preview = new TutorFrameController.Preview(scope.revision(), scope.frame_ms());
        var response = controller.preview(scope.course_id(), "owner", preview);
        assertThat(response.getHeaders().getCacheControl()).isEqualTo("no-store");
        assertThat(response.getBody().data().frames()).extracting(TutorFrames.Frame::at_ms)
            .containsExactlyElementsOf(scope.frame_ms());
        assertThatThrownBy(() -> controller.preview(scope.course_id(), "owner",
            new TutorFrameController.Preview(4L, scope.frame_ms()))).isInstanceOf(BusinessException.class);
        verify(media).ownedTaskSource(scope.course_id(), 42L);
        verifyNoInteractions(transport);
    }

    @Test void frameSearchUsesScopedOriginalsAndPreservesPinsWithoutCreatingATurn() {
        var body = new TutorFrameController.Search(5L, "Locate the run", List.of(400L));
        var result = json.createObjectNode().put("course_id",scope.course_id()).put("owner_id",42).put("revision",5);
        result.putArray("frame_ms").add(400).add(0);
        when(transport.tutor(any())).thenReturn(result);
        var response = controller.search(scope.course_id(),"owner",body);
        verify(transport).tutor(argThat(p -> p.equals(java.util.Map.of(
                "operation","LOCATE","owner_id",42L,"course_id",scope.course_id(),"revision",5L,
                "text","Locate the run","frame_ms",List.of(400L),"find_frames",true))));
        assertThat(response.getHeaders().getCacheControl()).isEqualTo("no-store");
        assertThat(response.getBody().data().frames()).extracting(TutorFrames.Frame::at_ms).containsExactly(400L,0L);
        assertThat(timings).containsOnly(VideoFrameSampleRequest.Timing.ON_SCREEN);
        verify(media).ownedTaskSource(scope.course_id(),42L);
    }

    @Test void mismatchedAndStaleSearchResponsesCannotReachTheDecoder() {
        var body = new TutorFrameController.Search(5L, "Locate it", List.of(400L));
        var match = json.createObjectNode().put("course_id",scope.course_id()).put("owner_id",42).put("revision",5);
        match.putArray("frame_ms").add(400).add(1);
        for (var invalid : List.of(match.deepCopy().put("owner_id",43), match.deepCopy().put("course_id","other"),
                match.deepCopy().put("revision",4), match.deepCopy().put("revision",5.1),
                match.deepCopy().putArray("frame_ms").add(3).add(400),
                match.deepCopy().putArray("frame_ms").add(400).add(0.5))) {
            when(transport.tutor(any())).thenReturn(invalid);
            assertThatThrownBy(()->controller.search(scope.course_id(),"owner",body)).isInstanceOf(BusinessException.class);
        }
        when(transport.tutor(any())).thenReturn(match);
        when(authority.current(scope.course_id(),42L,false)).thenReturn(5L,6L);
        assertThatThrownBy(()->controller.search(scope.course_id(),"owner",body)).isInstanceOf(BusinessException.class);
        verifyNoInteractions(media,sampler);
    }

    TutorFramesTest() {
        settings.setEnabled(true);
        when(users.currentUser("owner")).thenReturn(new CurrentUserResponse(42L,"owner@test.invalid","ACTIVE"));
        when(authority.current("task_example",42L,false)).thenReturn(5L);
        when(media.ownedTaskSource("task_example",42L)).thenReturn(source);
        when(probe.probe(eq(source),any())).thenReturn(new VideoMetadata(900,1280,720,30,"h264",true,0));
        when(sampler.sample(eq(source),anyList(),anyInt(),any())).thenAnswer(invocation -> {
            List<VideoFrameSampleRequest> batch = invocation.getArgument(1);
            var output = new ArrayList<VideoFrameSample>();
            for (var request : batch) {
                var path = request.outputImage();
                paths.add(path);
                timings.add(request.timing());
                byte value = request.timing() == VideoFrameSampleRequest.Timing.ON_SCREEN ? pixel : legacyPixel;
                Files.write(path,new byte[]{-1,-40,value,-1,-39});
                output.add(new VideoFrameSample(request.timestampMillis(),path));
                if (partial) break;
            }
            return new VideoFrameBatchResult(batch.size(),output,batch.size()-output.size(),1);
        });
    }

    @Test void internalBodyIsAuthenticatedAndPixelsRoundTripThroughTheOriginalScope() throws Exception {
        var request = new MockHttpServletRequest();
        byte[] body = json.writeValueAsBytes(scope);
        request.setContent(body);
        request.addHeader("X-LectureLens-Timestamp","now");
        request.addHeader("X-LectureLens-Signature","signature");
        var result = controller.read(request).data();
        verify(transport).verify(eq(TutorFrameController.PATH),eq("now"),eq("signature"),eq(body));
        assertThat(result.owner_id()).isEqualTo(42);
        assertThat(result.frames()).extracting(TutorFrames.Frame::at_ms).containsExactly(400L,0L);
        var first = result.frames().getFirst();
        assertThat(first.evidence_id()).isNotEqualTo(result.frames().getLast().evidence_id());
        var response = controller.preview(scope.course_id(),first.evidence_id(),5,400,"owner");
        assertThat(response.getBody()).isEqualTo(first.jpeg());
        assertThat(response.getHeaders().getCacheControl()).contains("no-store");
        pixel++;
        legacyPixel++;
        assertThatThrownBy(() -> controller.preview(scope.course_id(),first.evidence_id(),5,400,"owner"))
                .isInstanceOf(BusinessException.class).extracting("errorCode").isEqualTo(ErrorCode.STUDY_CONFLICT);
        assertThat(paths).allSatisfy(p -> assertThat(p.getParent()).doesNotExist());
    }

    @Test void oldComparisonRequiresAnOrderedMatchFromOneDecoderAndCurrentRevision() {
        var pinned = reader.read(scope);
        verify(sampler).sample(eq(source),anyList(),anyInt(),any());
        var ids = pinned.stream().map(TutorFrames.Frame::evidence_id).toList();
        var replay = new TutorFrames.Request(42L, scope.course_id(), 5L, scope.frame_ms(), ids);
        pixel++;
        assertThat(reader.read(replay)).extracting(TutorFrames.Frame::evidence_id).containsExactlyElementsOf(ids);
        assertThat(timings).extracting(Enum::name).containsExactly(
            "ON_SCREEN", "ON_SCREEN", "ON_SCREEN", "ON_SCREEN", "AT_OR_AFTER", "AT_OR_AFTER");
        assertThat(controller.preview(scope.course_id(), ids.getFirst(), 5L, 400L, "owner").getBody())
            .isEqualTo(pinned.getFirst().jpeg());
        assertThatThrownBy(() -> reader.read(new TutorFrames.Request(42L, scope.course_id(), 5L,
            scope.frame_ms(), ids.reversed()))).isInstanceOf(BusinessException.class)
            .extracting("errorCode").isEqualTo(ErrorCode.STUDY_CONFLICT);
        when(authority.current(scope.course_id(), 42L, false)).thenReturn(5L, 6L);
        assertThatThrownBy(() -> reader.read(replay)).isInstanceOf(BusinessException.class)
            .extracting("errorCode").isEqualTo(ErrorCode.STUDY_CONFLICT);
        assertThat(paths).allMatch(p -> !Files.exists(p.getParent()));
    }

    @Test void aFullComparisonCanOpenTogetherWithoutStartingAThirdDecoder() throws Exception {
        var decoding = new CountDownLatch(2);
        var allChecked = new CountDownLatch(3);
        var release = new CountDownLatch(1);
        when(authority.current(scope.course_id(), 42L, false)).thenAnswer(call -> {
            allChecked.countDown();
            return 5L;
        });
        when(probe.probe(eq(source), any())).thenAnswer(call -> {
            decoding.countDown();
            assertThat(release.await(4, TimeUnit.SECONDS)).isTrue();
            return new VideoMetadata(900,1280,720,30,"h264",true,0);
        });
        try (var pool = Executors.newFixedThreadPool(3)) {
            var left = pool.submit(() -> reader.read(scope));
            var middle = pool.submit(() -> reader.read(scope));
            try {
                assertThat(decoding.await(3, TimeUnit.SECONDS)).isTrue();
                var right = pool.submit(() -> reader.read(scope));
                assertThat(allChecked.await(3, TimeUnit.SECONDS)).isTrue();
                assertThatThrownBy(() -> right.get(50, TimeUnit.MILLISECONDS)).isInstanceOf(TimeoutException.class);
                verify(probe, times(2)).probe(eq(source), any());
                release.countDown();
                assertThat(right.get()).extracting(TutorFrames.Frame::at_ms).containsExactly(400L, 0L);
                assertThat(left.get()).hasSize(2);
                assertThat(middle.get()).hasSize(2);
            } finally {
                release.countDown();
            }
        }
        assertThat(paths).allMatch(p -> !Files.exists(p.getParent()));
    }

    @Test void interruptedQueueDoesNotStartMediaWorkOrLeakASheetPermit() {
        Thread.currentThread().interrupt();
        try {
            assertThatThrownBy(() -> reader.browse(42L,scope.course_id(),5,0,null))
                .isInstanceOf(BusinessException.class).extracting("errorCode").isEqualTo(ErrorCode.STUDY_UNAVAILABLE);
            assertThat(Thread.currentThread().isInterrupted()).isTrue();
        } finally {
            Thread.interrupted();
        }
        verifyNoInteractions(media, probe, sampler);
        assertThat(reader.browse(42L,scope.course_id(),5,0,null).items()).hasSize(1);
    }

    @Test void incompleteOrInvalidPinDoesNotStartADecoder() {
        for (var ids : List.of(List.of("0".repeat(64)), List.of("x", "y"))) {
            assertThatThrownBy(() -> reader.read(new TutorFrames.Request(42L, scope.course_id(), 5L,
                scope.frame_ms(), ids))).isInstanceOf(BusinessException.class)
                .extracting("errorCode").isEqualTo(ErrorCode.COMMON_BAD_REQUEST);
        }
        verifyNoInteractions(sampler, media);
    }

    @Test void rejectedSignatureNeverReachesSource() throws Exception {
        var request = new MockHttpServletRequest();
        request.setContent(json.writeValueAsBytes(scope));
        doThrow(new BusinessException(ErrorCode.COMMON_BAD_REQUEST)).when(transport)
                .verify(eq(TutorFrameController.PATH),isNull(),isNull(),any());
        assertThatThrownBy(() -> controller.read(request)).isInstanceOf(BusinessException.class);
        verifyNoInteractions(media,authority);
    }

    @Test void emptyTooManyDuplicatesAndUnknownVideoPositionsCannotBeSampled() {
        for (List<Long> times : List.of(List.<Long>of(),List.of(0L,0L),List.of(-1L),List.of(900L),List.of(0L,1L,2L,3L))) {
            assertThatThrownBy(() -> reader.read(new TutorFrames.Request(42L,scope.course_id(),5L,times)))
                    .isInstanceOf(BusinessException.class);
        }
        assertThatThrownBy(() -> reader.read(new TutorFrames.Request(42L,scope.course_id(),4L,List.of(1L))))
                .isInstanceOf(BusinessException.class);
        verifyNoInteractions(sampler);
    }

    @Test void incompleteComparisonIsNeverSilentlyDowngraded() {
        partial = true;
        assertThatThrownBy(() -> reader.read(scope)).isInstanceOf(BusinessException.class);
        assertThat(paths).hasSize(1).allSatisfy(p -> assertThat(p.getParent()).doesNotExist());
    }

    @Test void publishingChecksTheRevisionAfterDecoding() {
        when(authority.current("task_example",42L,false)).thenReturn(5L,6L);
        assertThatThrownBy(() -> reader.read(scope)).isInstanceOf(BusinessException.class)
                .extracting("errorCode").isEqualTo(ErrorCode.STUDY_CONFLICT);
        assertThat(paths).hasSize(2).allSatisfy(p -> assertThat(p.getParent()).doesNotExist());
    }

    @Test void thumbnailsAreReadOnlyNavigationAndHaveNoCitableIdentity() throws Exception {
        when(probe.probe(eq(source),any())).thenReturn(new VideoMetadata(60_001,1280,720,30,"h264",true,0));
        var response = controller.browse(scope.course_id(),5,0,null,"owner");
        assertThat(response.getHeaders().getCacheControl()).contains("no-store");
        var page = response.getBody().data();
        assertThat(page.durationMs()).isEqualTo(60_001);
        assertThat(page.items()).hasSize(6);
        long offset = 0;
        for (var tile : page.items()) {
            assertThat(tile.startMs()).isEqualTo(offset);
            assertThat(tile.atMs()).isBetween(offset,tile.endMs() - 1);
            assertThat(tile.expandable()).isTrue();
            offset = tile.endMs();
        }
        assertThat(offset).isEqualTo(page.durationMs());
        assertThat(json.writeValueAsString(page)).doesNotContain("evidence_id");
        verify(media).ownedTaskSource(scope.course_id(),42L);
        verify(transport,never()).tutor(any());
        assertThat(paths).allMatch(path -> !Files.exists(path));
    }

    @Test void browseCoversShortIntervalsAndRejectsInvalidOrStaleScopes() {
        var tile = reader.browse(42L,scope.course_id(),5,100,500L).items().getFirst();
        assertThat(tile.expandable()).isFalse();
        assertThat(tile.atMs()).isEqualTo(300);
        assertThatThrownBy(() -> reader.browse(42L,scope.course_id(),5,-1,null)).isInstanceOf(BusinessException.class);
        assertThatThrownBy(() -> reader.browse(42L,scope.course_id(),5,1,1L)).isInstanceOf(BusinessException.class);
        assertThatThrownBy(() -> reader.browse(42L,scope.course_id(),5,1,901L)).isInstanceOf(BusinessException.class);
        when(authority.current(scope.course_id(),42L,false)).thenReturn(5L,6L);
        assertThatThrownBy(() -> reader.browse(42L,scope.course_id(),5,0,null)).isInstanceOf(BusinessException.class);
        assertThat(paths).allMatch(path -> !Files.exists(path));
    }
}
