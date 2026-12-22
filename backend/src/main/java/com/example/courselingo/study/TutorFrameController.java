package com.example.courselingo.study;

import com.example.courselingo.auth.service.CurrentUserService;
import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.common.response.ApiResponse;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.springframework.http.CacheControl;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
public class TutorFrameController {
    static final String PATH = "/internal/v1/study/tutor-frames";
    private final CurrentUserService users;
    private final StudyProperties properties;
    private final StudyTransport transport;
    private final ObjectMapper json;
    private final TutorFrames frames;

    public TutorFrameController(CurrentUserService users, StudyProperties properties, StudyTransport transport,
                                ObjectMapper json, TutorFrames frames) {
        this.users = users;
        this.properties = properties;
        this.transport = transport;
        this.json = json;
        this.frames = frames;
    }

    public record Result(long owner_id, String course_id, long revision, List<TutorFrames.Frame> frames) {}
    public record Search(Long revision, String text, List<Long> frame_ms) {}
    public record Matches(long revision, List<TutorFrames.Frame> frames) {}
    public record Preview(Long revision, List<Long> frame_ms) {}

    @PostMapping("/api/tasks/{taskId}/tutor/frame-preview")
    public ResponseEntity<ApiResponse<Matches>> preview(@PathVariable String taskId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody Preview body) {
        enabled();
        long owner = users.currentUser(auth).userId();
        var originals = frames.read(new TutorFrames.Request(owner, taskId, body.revision(), body.frame_ms()));
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ApiResponse.success(new Matches(body.revision(), originals)));
    }

    @PostMapping("/api/tasks/{taskId}/tutor/frame-search")
    public ResponseEntity<ApiResponse<Matches>> search(@PathVariable String taskId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody Search body) {
        enabled();
        long owner = users.currentUser(auth).userId();
        if (body.revision() == null || body.revision() < 0 || body.text() == null || body.text().isBlank()
                || body.text().length() > TutorController.QUESTION_MAX_CHARS || body.frame_ms() == null
                || !TutorFrames.validPositions(body.frame_ms()))
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        frames.check(new TutorFrames.Request(owner,taskId,body.revision(),body.frame_ms()));
        var positions = transport.tutor(Map.of("operation","LOCATE","owner_id",owner,"course_id",taskId,
                "revision",body.revision(),"text",body.text(),"frame_ms",body.frame_ms(),"find_frames",true));
        // The locator returns addresses only. Decode under the authenticated
        // browser's scope, never any scope supplied by a search result.
        var conflict = ErrorCode.STUDY_CONFLICT;
        if (positions == null || !taskId.equals(positions.path("course_id").textValue())
                || !positions.path("owner_id").isIntegralNumber() || !positions.path("owner_id").canConvertToLong()
                || positions.path("owner_id").longValue() != owner
                || !positions.path("revision").isIntegralNumber() || !positions.path("revision").canConvertToLong()
                || positions.path("revision").longValue() != body.revision()
                || !positions.path("frame_ms").isArray()) throw new BusinessException(conflict);
        var times = new ArrayList<Long>();
        for (var value : positions.path("frame_ms")) {
            if (!value.isIntegralNumber() || !value.canConvertToLong()) throw new BusinessException(conflict);
            times.add(value.longValue());
        }
        if (times.isEmpty() || !TutorFrames.validPositions(times) || times.size() < body.frame_ms().size()
                || !times.subList(0, body.frame_ms().size()).equals(body.frame_ms()))
            throw new BusinessException(conflict);
        var matches = frames.read(new TutorFrames.Request(owner,taskId,body.revision(),times));
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ApiResponse.success(new Matches(body.revision(), matches)));
    }

    @PostMapping(PATH)
    public ApiResponse<Result> read(HttpServletRequest request) throws IOException {
        enabled();
        // Same signed-envelope limit as the other evidence authority routes.
        byte[] body = request.getInputStream().readNBytes(65537);
        if (body.length > 65536) throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        transport.verify(PATH, request.getHeader("X-LectureLens-Timestamp"),
                request.getHeader("X-LectureLens-Signature"), body);
        TutorFrames.Request scope;
        try {
            scope = json.readValue(body, TutorFrames.Request.class);
        } catch (IOException e) {
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        }
        var result = frames.read(scope);
        return ApiResponse.success(new Result(scope.owner_id(), scope.course_id(), scope.revision(), result));
    }

    @GetMapping("/api/tasks/{taskId}/tutor/filmstrip")
    public ResponseEntity<ApiResponse<TutorFrames.Sheet>> browse(@PathVariable String taskId,
            @RequestParam long revision, @RequestParam(defaultValue="0") long from,
            @RequestParam(required=false) Long to,
            @RequestHeader(value="Authorization", required=false) String auth) {
        enabled();
        long owner = users.currentUser(auth).userId();
        var sheet = frames.browse(owner, taskId, revision, from, to);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.success(sheet));
    }

    @GetMapping("/api/tasks/{taskId}/tutor/frames/{id}")
    public ResponseEntity<byte[]> preview(@PathVariable String taskId, @PathVariable String id,
            @RequestParam long revision, @RequestParam long at,
            @RequestHeader(value="Authorization", required=false) String auth) {
        enabled();
        long owner = users.currentUser(auth).userId();
        if (!id.matches("[0-9a-f]{64}")) throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        var frame = frames.read(new TutorFrames.Request(owner, taskId, revision, List.of(at), List.of(id))).getFirst();
        if (!frame.evidence_id().equals(id)) throw new BusinessException(ErrorCode.STUDY_CONFLICT);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).contentType(MediaType.IMAGE_JPEG)
                .header("X-Content-Type-Options", "nosniff").body(frame.jpeg());
    }

    private void enabled() {
        if (!properties.isEnabled()) throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE);
    }
}
