package com.example.courselingo.study;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.example.courselingo.auth.dto.CurrentUserResponse;
import com.example.courselingo.auth.service.CurrentUserService;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.task.service.TaskQueryService;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

class LearningAgendaTest {
    private final StudyEvidenceAuthority authority = mock(StudyEvidenceAuthority.class);
    private final CurrentUserService users = mock(CurrentUserService.class);
    private final StudyTransport transport = mock(StudyTransport.class);
    private final StudyProperties settings = new StudyProperties();
    private final ObjectMapper json = new ObjectMapper();
    private final LearningAgendaController api = new LearningAgendaController(users,settings,authority,transport);
    private final LearningAgendaController.Request request = new LearningAgendaController.Request(List.of("course","other","course"));

    LearningAgendaTest() {
        settings.setEnabled(true);
        when(users.currentUser("owner")).thenReturn(new CurrentUserResponse(42L,"owner@test.invalid","ACTIVE"));
    }

    @Test void onlyServerSelectedVersionsAndCountsCanCrossTheBoundary() throws Exception {
        var scope = Map.of("course", 3L);
        when(authority.readableCourses(42L,Set.of("course","other"))).thenReturn(scope);
        when(authority.readableCourses(42L,Set.of("course"))).thenReturn(scope);
        when(transport.agenda(Map.of("owner_id",42L, "courses",scope))).thenReturn(json.readTree("""
            {"owner_id":42,"items":[{"course_id":"course","revision":3,"total":2,"ready":1,"needs_help":1,
            "first_due":"2026-01-12T14:22:13+00:00","next_due":"2026-02-03T18:05:01+00:00",
            "observed":"2026-01-20T15:03:52.839231+00:00","reflection":"PRIVATE"}]}
            """));
        var result = api.read("owner",request).data();
        assertThat(result).hasSize(1);
        assertThat(result.getFirst().courseId()).isEqualTo("course");
        assertThat(result.getFirst().ready()).isEqualTo(1);
        assertThat(result.toString()).doesNotContain("PRIVATE");
        verify(transport).agenda(any());
    }

    @Test void recheckSuppressesWithdrawnAndReplacedCourses() throws Exception {
        var scope = Map.of("course",3L, "other",2L);
        when(authority.readableCourses(42L,scope.keySet())).thenReturn(scope).thenReturn(Map.of("other",3L));
        when(transport.agenda(any())).thenReturn(json.readTree("""
            {"owner_id":42,"items":[{"course_id":"course","revision":3},{"course_id":"other","revision":2}]}
            """));
        assertThat(api.read("owner",request).data()).isEmpty();
    }

    @Test void foreignCourseOrStaleRevisionInResponseIsRejected() throws Exception {
        when(authority.readableCourses(eq(42L),anySet())).thenReturn(Map.of("course",3L));
        when(transport.agenda(any())).thenReturn(json.readTree("""
            {"owner_id":42,"items":[{"course_id":"other","revision":3}]}
            """)).thenReturn(json.readTree("""
            {"owner_id":42,"items":[{"course_id":"course","revision":2}]}
            """));
        assertThatThrownBy(() -> api.read("owner",request)).isInstanceOf(BusinessException.class);
        assertThatThrownBy(() -> api.read("owner",request)).isInstanceOf(BusinessException.class);
    }

    @Test void invalidOrUnownedPagesNeverReachAgent() {
        var large = Collections.nCopies(TaskQueryService.MAX_PAGE_SIZE + 1, "course");
        for (var ids : List.of(large,List.of("bad id"),List.<String>of())) {
            assertThatThrownBy(() -> api.read("owner",new LearningAgendaController.Request(ids)))
                .isInstanceOf(BusinessException.class);
        }
        assertThat(api.read("owner",request).data()).isEmpty();
        verifyNoInteractions(transport);
    }

    @Test void scopeQueryHonorsOwnerReadinessExactCaseAndDeletion() {
        var jdbc = mock(JdbcTemplate.class);
        var reader = new StudyEvidenceAuthority(jdbc,null,null,null);
        var ids = new LinkedHashSet<>(List.of("course","waiting","active","mixed"));
        when(jdbc.queryForList(contains("user_id=? AND deleted_at IS NULL AND id IN (?,?,?,?)"),
            eq(42L),eq("course"),eq("waiting"),eq("active"),eq("mixed"))).thenReturn(List.of(
            Map.of("id","course","content_revision",3L,"status","SUCCEEDED"),
            Map.of("id","waiting","content_revision",1L,"status","RUNNING"),
            Map.of("id","active","content_revision",2L,"status","RUNNING","learning_ready_at","ready"),
            Map.of("id","MIXED","content_revision",5L,"status","SUCCEEDED")
        ));
        assertThat(reader.readableCourses(42L,ids)).isEqualTo(Map.of("course",3L,"active",2L));
    }
}
