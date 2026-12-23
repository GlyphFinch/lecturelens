package com.example.courselingo.study;

import com.example.courselingo.auth.service.CurrentUserService;
import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.common.response.ApiResponse;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.databind.JsonNode;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.List;
import org.springframework.web.bind.annotation.*;

/** Authenticated gateway only. Session, execution and artifact state belong to Python/PG. */
@RestController
@RequestMapping("/api/tasks/{taskId}/tutor")
public class TutorController {
    static final int QUESTION_MAX_CHARS = 2000;
    private final CurrentUserService users;
    private final StudyProperties properties;
    private final StudyEvidenceAuthority authority;
    private final StudyTransport transport;

    public TutorController(CurrentUserService users, StudyProperties properties,
                           StudyEvidenceAuthority authority, StudyTransport transport) {
        this.users = users; this.properties = properties; this.authority = authority; this.transport = transport;
    }

    public record Create(String request_key) {}
    public record Continuation(String request_key, String prior_turn_id, Long revision) {}
    public record Turn(String client_turn_id, String text, boolean socratic) {}
    public record FocusedTurn(String client_turn_id, String text, boolean socratic, Long anchor_ms) {}
    public record PassageTurn(String client_turn_id, String text, boolean socratic, Long anchor_ms, Long passage_revision) {}

    public record VisualTurn(String client_turn_id, String text, boolean socratic,
                             List<Long> frame_ms, Boolean find_frames, Long visual_revision) {}
    public record RegionTurn(String client_turn_id, String text, boolean socratic, List<Long> frame_ms,
                             Boolean find_frames, Long visual_revision, JsonNode frame_crop) {}

    @PostMapping("/sessions")
    public ApiResponse<JsonNode> create(@PathVariable String taskId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody Create body) {
        id(body.request_key());
        return invoke(taskId, auth, "CREATE", null, Map.of("request_key", body.request_key()));
    }

    @GetMapping("/sessions")
    public ApiResponse<JsonNode> list(@PathVariable String taskId,
            @RequestHeader(value="Authorization", required=false) String auth) {
        return invoke(taskId, auth, "LIST", null, Map.of());
    }

    @PostMapping("/sessions/continuations")
    public ApiResponse<JsonNode> continueQuestion(@PathVariable String taskId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody Continuation body) {
        id(body.request_key());
        id(body.prior_turn_id());
        if (body.revision() == null || body.revision() < 0)
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        return invoke(taskId, auth, "CREATE", null,
            Map.of("request_key", body.request_key(), "prior_turn_id", body.prior_turn_id()), body.revision());
    }

    @GetMapping("/sessions/{sessionId}")
    public ApiResponse<JsonNode> get(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth) {
        return invoke(taskId, auth, "GET", sessionId, Map.of());
    }

    public record History(Long revision, String query, String before) {}

    // A previous question can contain private work. Keep searches out of URLs
    // and authorize the same course revision on both sides of each page read.
    @PostMapping("/history")
    public ApiResponse<JsonNode> history(@PathVariable String taskId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody History body) {
        if (body.revision() == null || body.revision() < 0 || body.query() == null
                || body.query().length() > QUESTION_MAX_CHARS || body.query().indexOf(0) >= 0)
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        var page = new LinkedHashMap<String,Object>();
        page.put("query", body.query());
        if (body.before() != null) {
            id(body.before());
            page.put("before", body.before());
        }
        return invoke(taskId, auth, "HISTORY", null, Map.of("history", page), body.revision());
    }

    @PostMapping("/sessions/{sessionId}/turns")
    public ApiResponse<JsonNode> turn(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody Turn body) {
        return submit(taskId, sessionId, auth, body, null, null);
    }

    // A separate route prevents an old gateway from silently dropping the playback context.
    @PostMapping("/sessions/{sessionId}/focused-turns")
    public ApiResponse<JsonNode> focusedTurn(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody FocusedTurn body) {
        if (body.anchor_ms() == null || body.anchor_ms() < 0)
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        return submit(taskId, sessionId, auth, new Turn(body.client_turn_id(), body.text(), body.socratic()), body.anchor_ms(), null);
    }

    // An older gateway must reject a restricted turn instead of treating its
    // position as an optional hint for a whole-course search.
    @PostMapping("/sessions/{sessionId}/passage-turns")
    public ApiResponse<JsonNode> passageTurn(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody PassageTurn body) {
        if (body.anchor_ms() == null || body.anchor_ms() < 0 || body.passage_revision() == null || body.passage_revision() < 0)
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        return submit(taskId, sessionId, auth, new Turn(body.client_turn_id(), body.text(), body.socratic()),
                body.anchor_ms(), body.passage_revision());
    }

    // Separate path makes consent to extra calls explicit. Automatic image
    // access is independent, even when the learner asks for verification.
    @PostMapping("/sessions/{sessionId}/investigation-turns")
    public ApiResponse<JsonNode> investigate(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody VisualTurn body) {
        if (body.visual_revision() == null || body.visual_revision() < 0 || body.find_frames() == null
                || body.frame_ms() == null || !TutorFrames.validPositions(body.frame_ms()))
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        var fields = turnFields(new Turn(body.client_turn_id(), body.text(), body.socratic()));
        fields.put("investigate", true);
        fields.put("frame_ms", body.frame_ms());
        fields.put("find_frames", body.find_frames());
        return invoke(taskId, auth, "TURN", sessionId, fields, body.visual_revision());
    }

    // An older gateway must never convert a request about an image into a text-only turn.
    @PostMapping("/sessions/{sessionId}/visual-turns")
    public ApiResponse<JsonNode> visualTurn(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody VisualTurn body) {
        return visual(taskId,sessionId,auth,body,false,null);
    }

    // Old gateways reject this path. Silently dropping the restriction would
    // also send transcripts and conversation history to the model.
    @PostMapping("/sessions/{sessionId}/frames-only-turns")
    public ApiResponse<JsonNode> framesOnly(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody VisualTurn body) {
        return visual(taskId,sessionId,auth,body,true,null);
    }

    // A region is bound to the exact previewed images. Keep integer coordinates
    // intact: coercing a decimal or ignoring an unrecognized key can widen a crop.
    @PostMapping("/sessions/{sessionId}/region-turns")
    public ApiResponse<JsonNode> regionTurn(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody RegionTurn body) {
        if (!Boolean.FALSE.equals(body.find_frames()) || body.frame_ms() == null || body.frame_crop() == null
                || !validCrop(body.frame_crop(), body.frame_ms().size()))
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        var turn = new VisualTurn(body.client_turn_id(), body.text(), body.socratic(),
                body.frame_ms(), false, body.visual_revision());
        return visual(taskId, sessionId, auth, turn, true, body.frame_crop());
    }

    private static boolean validCrop(JsonNode crop, int count) {
        var ids = crop.path("frame_ids");
        var area = crop.path("region");
        if (crop.size() != 2 || !ids.isArray() || count < 1 || count > TutorFrames.MAX_FRAMES
                || ids.size() != count || area.size() != 6) return false;
        var unique = new java.util.HashSet<String>();
        for (var id : ids) {
            if (!id.isTextual() || !id.textValue().matches("[0-9a-f]{64}") || !unique.add(id.textValue())) return false;
        }
        for (String key : List.of("left", "top", "right", "bottom", "width", "height")) {
            var edge = area.path(key);
            if (!edge.isIntegralNumber() || !edge.canConvertToInt() || edge.intValue() < 0) return false;
        }
        return area.get("left").intValue() < area.get("right").intValue()
                && area.get("right").intValue() <= area.get("width").intValue()
                && area.get("top").intValue() < area.get("bottom").intValue()
                && area.get("bottom").intValue() <= area.get("height").intValue();
    }

    private ApiResponse<JsonNode> visual(String taskId, String sessionId, String auth, VisualTurn body,
            boolean framesOnly, JsonNode crop) {
        if (body.visual_revision() == null || body.visual_revision() < 0 || body.find_frames() == null
                || body.frame_ms() == null || (body.frame_ms().isEmpty() && !body.find_frames())
                || !TutorFrames.validPositions(body.frame_ms()))
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        var fields = turnFields(new Turn(body.client_turn_id(), body.text(), body.socratic()));
        fields.put("frame_ms", body.frame_ms());
        fields.put("find_frames", body.find_frames());
        if (framesOnly) fields.put("frames_only", true);
        if (crop != null) fields.put("frame_crop", crop);
        return invoke(taskId, auth, "TURN", sessionId, fields, body.visual_revision());
    }

    @JsonInclude(JsonInclude.Include.NON_NULL)
    public record Plan(String action, String topic_id, Integer expected_version, String request_key,
                       String attempt_id, String turn_id, String rating, String reflection, Integer after,
                       String section_id) {}
    public record PlanRequest(Long revision, Plan plan) {}
    public record GuidedTurn(String client_turn_id, String text, Long revision,
                             String topic_id, Integer expected_version) {}

    @PostMapping("/plan")
    public ApiResponse<JsonNode> plan(@PathVariable String taskId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody PlanRequest request) {
        Plan plan = request.plan();
        if (plan == null || plan.action() == null
                || (!"LIST".equals(plan.action()) && request.revision() == null)
                || (request.revision() != null && request.revision() < 0))
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        if (plan.topic_id() != null) id(plan.topic_id());
        if (plan.request_key() != null) id(plan.request_key());
        if (plan.attempt_id() != null) id(plan.attempt_id());
        if (plan.turn_id() != null) id(plan.turn_id());
        // A section save cannot degrade to saving the entire answer when
        // a gateway or Agent with the previous field set is still running.
        if (plan.section_id() != null) {
            if (!plan.section_id().matches("[0-9a-f]{64}") || plan.turn_id() == null || plan.attempt_id() != null
                    || !("REMEMBER_SECTION".equals(plan.action()) || "FIND".equals(plan.action())))
                throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        } else if ("REMEMBER_SECTION".equals(plan.action())) throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        return invoke(taskId, auth, "PLAN", null, Map.of("plan", plan), request.revision());
    }

    @PostMapping("/sessions/{sessionId}/guided-turns")
    public ApiResponse<JsonNode> guidedTurn(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody GuidedTurn body) {
        return coach(taskId, sessionId, auth, body, null);
    }

    // A separate route fails closed if an older browser gateway would
    // otherwise drop the focus flag and include a saved answer.
    @PostMapping("/sessions/{sessionId}/reflection-turns")
    public ApiResponse<JsonNode> reflectionTurn(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody GuidedTurn body) {
        return coach(taskId, sessionId, auth, body, "reflection");
    }

    // Comparing two explicitly selected notes never grants access to the saved answer.
    @PostMapping("/sessions/{sessionId}/comparison-turns")
    public ApiResponse<JsonNode> comparisonTurn(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody GuidedTurn body) {
        return coach(taskId, sessionId, auth, body, "comparison");
    }

    public record AdaptiveTurn(String client_turn_id, String text, Long revision, String topic_id,
                               Integer expected_version, String previous_turn_id) {}

    // Older gateways must fail closed instead of dropping the consent boundary.
    @PostMapping("/sessions/{sessionId}/adaptive-turns")
    public ApiResponse<JsonNode> adaptiveTurn(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody AdaptiveTurn body) {
        var turn = new GuidedTurn(body.client_turn_id(), body.text(), body.revision(),
                body.topic_id(), body.expected_version());
        return coach(taskId, sessionId, auth, turn, "adaptive", body.previous_turn_id());
    }

    // Broader course context requires its own opt-in. The Agent still resolves
    // the pinned note and its permitted sources under this owner's revision.
    @PostMapping("/sessions/{sessionId}/related-turns")
    public ApiResponse<JsonNode> relatedTurn(@PathVariable String taskId, @PathVariable String sessionId,
            @RequestHeader(value="Authorization", required=false) String auth, @RequestBody GuidedTurn body) {
        return coach(taskId, sessionId, auth, body, "related");
    }

    private ApiResponse<JsonNode> coach(String taskId, String sessionId, String auth, GuidedTurn body,
                                        String focus) {
        return coach(taskId, sessionId, auth, body, focus, null);
    }

    private ApiResponse<JsonNode> coach(String taskId, String sessionId, String auth, GuidedTurn body,
                                        String focus, String previousTurnId) {
        if (body.revision() == null || body.revision() < 0
                || body.expected_version() == null || body.expected_version() < 1)
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        id(body.topic_id());
        var fields = turnFields(new Turn(body.client_turn_id(), body.text(), false));
        var selection = new java.util.HashMap<String,Object>();
        selection.put("topic_id", body.topic_id());
        selection.put("expected_version", body.expected_version());
        if (focus != null) selection.put("focus", focus);
        if (previousTurnId != null) {
            id(previousTurnId);
            selection.put("previous_turn_id", previousTurnId);
        }
        fields.put("guided", selection);
        return invoke(taskId, auth, "TURN", sessionId, fields, body.revision());
    }

    private ApiResponse<JsonNode> submit(String taskId, String sessionId, String auth, Turn body, Long anchor, Long passageRevision) {
        var fields = turnFields(body);
        if (anchor != null) fields.put("anchor_ms", anchor);
        if (passageRevision != null) fields.put("passage_only", true);
        return invoke(taskId, auth, "TURN", sessionId, fields, passageRevision);
    }

    private Map<String,Object> turnFields(Turn body) {
        id(body.client_turn_id());
        if (body.text() == null || body.text().isBlank() || body.text().length() > QUESTION_MAX_CHARS)
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        var fields = new LinkedHashMap<String,Object>();
        fields.put("client_turn_id", body.client_turn_id());
        fields.put("text", body.text());
        fields.put("socratic", body.socratic());
        return fields;
    }

    @PostMapping("/sessions/{sessionId}/turns/{clientTurnId}/cancel")
    public ApiResponse<JsonNode> cancel(@PathVariable String taskId, @PathVariable String sessionId,
            @PathVariable String clientTurnId, @RequestHeader(value="Authorization", required=false) String auth) {
        id(clientTurnId);
        return invoke(taskId, auth, "CANCEL", sessionId, Map.of("client_turn_id", clientTurnId));
    }

    private void id(String value) {
        if (value == null || !value.matches("[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}"))
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
    }

    private ApiResponse<JsonNode> invoke(String taskId, String auth, String operation,
                                         String sessionId, Map<String,Object> arguments) {
        return invoke(taskId, auth, operation, sessionId, arguments, null);
    }

    private ApiResponse<JsonNode> invoke(String taskId, String auth, String operation,
                                         String sessionId, Map<String,Object> arguments, Long expectedRevision) {
        if (!properties.isEnabled()) throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE);
        long owner = users.currentUser(auth).userId();
        if (sessionId != null) id(sessionId);
        long revision = authority.current(taskId, owner, operation.equals("TURN") || operation.equals("CREATE"));
        if (expectedRevision != null && expectedRevision != revision)
            throw new BusinessException(ErrorCode.STUDY_CONFLICT);
        Map<String,Object> payload = new LinkedHashMap<>(arguments);
        payload.put("owner_id", owner); payload.put("course_id", taskId);
        payload.put("revision", revision); payload.put("operation", operation);
        if (sessionId != null) payload.put("session_id", sessionId);
        var result = transport.tutor(payload);
        if (authority.current(taskId, owner, false) != revision)
            throw new BusinessException(ErrorCode.STUDY_CONFLICT);
        return ApiResponse.success(result);
    }
}
