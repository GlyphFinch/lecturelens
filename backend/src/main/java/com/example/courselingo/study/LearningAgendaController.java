package com.example.courselingo.study;

import com.example.courselingo.auth.service.CurrentUserService;
import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.common.response.ApiResponse;
import com.example.courselingo.task.service.TaskQueryService;
import com.fasterxml.jackson.databind.JsonNode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

/** Read-only projections for the signed-in learner's library page. */
@RestController
public class LearningAgendaController {
    private final CurrentUserService users;
    private final StudyProperties properties;
    private final StudyEvidenceAuthority authority;
    private final StudyTransport transport;

    public LearningAgendaController(CurrentUserService users, StudyProperties properties,
                                    StudyEvidenceAuthority authority, StudyTransport transport) {
        this.users = users;
        this.properties = properties;
        this.authority = authority;
        this.transport = transport;
    }

    public record Request(List<String> taskIds) {}
    public record Entry(String courseId, long revision, long total, long ready, long needsHelp,
                        Instant firstDue, Instant nextDue, Instant observed) {}

    @PostMapping("/api/learning/agenda")
    public ApiResponse<List<Entry>> read(@RequestHeader(value="Authorization", required=false) String auth,
                                         @RequestBody Request request) {
        long owner = users.currentUser(auth).userId();
        var ids = request.taskIds();
        if (ids == null || ids.isEmpty() || ids.size() > TaskQueryService.MAX_PAGE_SIZE
            || ids.stream().anyMatch(id -> id == null || !id.matches("[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}"))) {
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        }
        if (!properties.isEnabled()) return ApiResponse.success(List.of());
        var scope = authority.readableCourses(owner, new HashSet<>(ids));
        if (scope.isEmpty()) return ApiResponse.success(List.of());
        var result = transport.agenda(Map.of("owner_id",owner, "courses",scope));
        var items = result.path("items");
        if (!items.isArray() || items.size() > scope.size()) throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE);
        var current = authority.readableCourses(owner, scope.keySet());
        var safe = new ArrayList<Entry>();
        var seen = new HashSet<String>();
        for (var item : items) {
            var id = item.path("course_id").asText();
            Long revision = scope.get(id);
            if (revision == null || count(item, "revision") != revision || !seen.add(id)) {
                throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE);
            }
            // The rest of the page can still be useful when a course was
            // withdrawn, deleted or replaced while its plan was being read.
            if (!revision.equals(current.get(id))) continue;
            try {
                var row = new Entry(id, revision, count(item, "total"), count(item, "ready"), count(item, "needs_help"),
                    Instant.parse(item.path("first_due").asText()),
                    item.path("next_due").isNull() ? null : Instant.parse(item.path("next_due").asText()),
                    Instant.parse(item.path("observed").asText()));
                if (row.total() == 0 || row.ready() > row.total() || row.needsHelp() > row.total()
                    || (row.nextDue() != null && !row.nextDue().isAfter(row.observed()))) {
                    throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE);
                }
                safe.add(row);
            } catch (java.time.format.DateTimeParseException error) {
                throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE);
            }
        }
        return ApiResponse.success(safe);
    }

    private static long count(JsonNode item, String field) {
        var value = item.path(field);
        if (!value.isIntegralNumber() || !value.canConvertToLong() || value.longValue() < 0) {
            throw new BusinessException(ErrorCode.STUDY_UNAVAILABLE);
        }
        return value.longValue();
    }
}
