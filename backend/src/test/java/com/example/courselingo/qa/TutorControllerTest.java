package com.example.courselingo.qa;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.example.courselingo.auth.dto.CurrentUserResponse;
import com.example.courselingo.auth.service.CurrentUserService;
import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.study.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Map;
import org.junit.jupiter.api.Test;

class TutorControllerTest {
    private final CurrentUserService users = mock(CurrentUserService.class);
    private final StudyProperties properties = new StudyProperties();
    private final StudyEvidenceAuthority authority = mock(StudyEvidenceAuthority.class);
    private final StudyTransport transport = mock(StudyTransport.class);
    private final TutorController controller = new TutorController(users, properties, authority, transport);

    TutorControllerTest() {
        properties.setEnabled(true);
        when(users.currentUser("Bearer owner")).thenReturn(new CurrentUserResponse(42L,"owner@test.invalid","ACTIVE"));
        when(authority.current(eq("course"),eq(42L),anyBoolean())).thenReturn(7L);
        when(transport.tutor(anyMap())).thenReturn(new ObjectMapper().createObjectNode());
    }

    @Test void investigationDoesNotGrantAutomaticImageAccessOrBypassRevision() {
        controller.investigate("course", "s", "Bearer owner",
                new TutorController.VisualTurn("q", "Check this", false, java.util.List.of(), false, 7L));
        verify(transport).tutor(argThat(p -> Boolean.TRUE.equals(p.get("investigate"))
                && Boolean.FALSE.equals(p.get("find_frames")) && p.get("frame_ms").equals(java.util.List.of())
                && p.get("owner_id").equals(42L) && p.get("revision").equals(7L)));
        assertThatThrownBy(() -> controller.investigate("course", "s", "Bearer owner",
                new TutorController.VisualTurn("r", "Check", false, java.util.List.of(10L), true, 6L)))
                .isInstanceOf(BusinessException.class);
        verifyNoMoreInteractions(transport);
    }

    @Test void authenticatedScopeForwardedForCreateListGetTurnAndCancel() {
        controller.create("course","Bearer owner",new TutorController.Create("request"));
        controller.list("course","Bearer owner");
        controller.get("course","session","Bearer owner");
        controller.turn("course","session","Bearer owner",new TutorController.Turn("client","Why is that?",true));
        controller.cancel("course","session","client","Bearer owner");
        var captured = org.mockito.ArgumentCaptor.forClass(Map.class);
        verify(transport,times(5)).tutor(captured.capture());
        for (var payload : captured.getAllValues()) {
            assertThat(payload).containsEntry("owner_id",42L).containsEntry("course_id","course").containsEntry("revision",7L);
        }
        assertThat(captured.getAllValues().get(3)).containsEntry("socratic",true).containsEntry("client_turn_id","client");
        verify(authority,times(2)).current("course",42L,true);
        verify(authority,times(8)).current("course",42L,false);
    }

    @Test void questionHistoryIsReadOnlyBoundToOwnerAndRevisionEvenForLaterPages() {
        controller.history("course", "Bearer owner", new TutorController.History(7L, "%_ 路线", "turn-2"));
        verify(transport).tutor(argThat(p -> p.get("owner_id").equals(42L) && p.get("course_id").equals("course")
            && p.get("revision").equals(7L) && p.get("operation").equals("HISTORY")
            && p.get("history").equals(Map.of("query", "%_ 路线", "before", "turn-2"))));
        verify(authority, times(2)).current("course", 42L, false);
        for (var invalid : java.util.List.of(
                new TutorController.History(6L, "", null), new TutorController.History(null, "", null),
                new TutorController.History(7L, "", "../cursor"), new TutorController.History(7L, null, null),
                new TutorController.History(7L, "q".repeat(2001), null))) {
            assertThatThrownBy(() -> controller.history("course", "Bearer owner", invalid))
                .isInstanceOf(BusinessException.class);
        }
        when(authority.current("course", 42L, false)).thenReturn(7L, 8L);
        assertThatThrownBy(() -> controller.history("course", "Bearer owner",
            new TutorController.History(7L, "", null))).isInstanceOf(BusinessException.class);
        verify(transport, times(2)).tutor(anyMap());
    }

    @Test void continuationForwardsOnlyTheChosenIdUnderTheAuthorizedCourseVersion() {
        var selected = new TutorController.Continuation("continue", "turn-5", 7L);
        controller.continueQuestion("course", "Bearer owner", selected);
        verify(transport).tutor(Map.of("owner_id",42L, "course_id","course", "revision",7L,
            "request_key","continue", "prior_turn_id","turn-5", "operation","CREATE"));
        verify(authority).current("course",42L,true);
        verify(authority).current("course",42L,false);
        for (var invalid : java.util.List.of(
                new TutorController.Continuation("../invalid", "turn", 7L),
                new TutorController.Continuation("key", "", 7L),
                new TutorController.Continuation("key", "turn", null),
                new TutorController.Continuation("key", "turn", 3L))) {
            assertThatThrownBy(() -> controller.continueQuestion("course", "Bearer owner", invalid))
                .isInstanceOf(BusinessException.class);
        }
        when(authority.current("course",42L,false)).thenReturn(8L);
        assertThatThrownBy(() -> controller.continueQuestion("course","Bearer owner",selected))
            .isInstanceOf(BusinessException.class);
        verify(transport,times(2)).tutor(anyMap());
    }

    @Test void focusUsesServerIdentityAndPreservesZero() {
        controller.focusedTurn("course","session","Bearer owner",new TutorController.FocusedTurn("c","why?",false,0L));
        verify(transport).tutor(argThat(p -> p.get("owner_id").equals(42L) && p.get("revision").equals(7L)
            && p.get("anchor_ms").equals(0L)));
        assertThatThrownBy(() -> controller.focusedTurn("course","session","Bearer owner",
            new TutorController.FocusedTurn("c","why?",false,-1L))).isInstanceOf(BusinessException.class);
        verifyNoMoreInteractions(transport);
    }

    @Test void restrictedTurnNeedsMatchingServerRevisionAndAnExplicitPosition() {
        controller.passageTurn("course","session","Bearer owner",
            new TutorController.PassageTurn("c","why?",true,0L,7L));
        verify(transport).tutor(argThat(p -> p.get("owner_id").equals(42L) && p.get("revision").equals(7L)
            && p.get("anchor_ms").equals(0L) && Boolean.TRUE.equals(p.get("passage_only"))
            && !p.containsKey("passage_revision")));
        for (var invalid : java.util.List.of(
                new TutorController.PassageTurn("x","?",false,0L,6L),
                new TutorController.PassageTurn("x","?",false,0L,null),
                new TutorController.PassageTurn("x","?",false,null,7L))) {
            assertThatThrownBy(() -> controller.passageTurn("course","session","Bearer owner",invalid))
                .isInstanceOf(BusinessException.class);
        }
        verifyNoMoreInteractions(transport);
    }

    @Test void invalidTurnAndRequestIdsNeverForward() {
        for (var invalid : java.util.List.of(new TutorController.Turn("", "question",false),
                new TutorController.Turn("key"," ",false),new TutorController.Turn("key","x".repeat(2001),false))) {
            assertThatThrownBy(() -> controller.turn("course","session","Bearer owner",invalid)).isInstanceOf(BusinessException.class);
        }
        assertThatThrownBy(() -> controller.create("course","Bearer owner",new TutorController.Create("../invalid"))).isInstanceOf(BusinessException.class);
        verifyNoInteractions(transport,authority);
    }

    @Test void ownershipAndDeletionCheckBeforeAgentInvocation() {
        when(authority.current("course",42L,false)).thenThrow(new BusinessException(ErrorCode.TASK_NOT_FOUND));
        assertThatThrownBy(() -> controller.get("course","session","Bearer owner")).isInstanceOf(BusinessException.class);
        verifyNoInteractions(transport);
    }

    @Test void revisionRaceHidesAgentResponse() {
        when(authority.current("course",42L,false)).thenReturn(7L,8L);
        assertThatThrownBy(() -> controller.get("course","session","Bearer owner")).isInstanceOf(BusinessException.class);
    }

    @Test void disabledGatewayDoesNotCallAgent() {
        properties.setEnabled(false);
        assertThatThrownBy(() -> controller.list("course","Bearer owner")).isInstanceOf(BusinessException.class);
        verifyNoInteractions(transport,authority);
    }

    @Test void wireRoutesUseServerIdentityAndDoNotAcceptClientRevision() throws Exception {
        var mvc = org.springframework.test.web.servlet.setup.MockMvcBuilders.standaloneSetup(controller)
            .setControllerAdvice(new com.example.courselingo.common.web.GlobalExceptionHandler()).build();
        mvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post("/api/tasks/course/tutor/sessions/session/turns")
            .header("Authorization","Bearer owner").contentType("application/json")
            .content("{\"owner_id\":999,\"revision\":999,\"client_turn_id\":\"client\",\"text\":\"Why?\",\"socratic\":true}"))
            .andExpect(org.springframework.test.web.servlet.result.MockMvcResultMatchers.status().isOk());
        var captured = org.mockito.ArgumentCaptor.forClass(Map.class); verify(transport).tutor(captured.capture());
        assertThat(captured.getValue()).containsEntry("owner_id",42L).containsEntry("revision",7L);
    }

    @Test void visualTurnsKeepTheServerOwnerAndPinTheRequestedRevision() {
        var times = java.util.List.of(123L, 456L);
        controller.visualTurn("course","session","Bearer owner",
                new TutorController.VisualTurn("v","compare",false,times,false,7L));
        verify(transport).tutor(argThat(p -> p.get("owner_id").equals(42L) && p.get("revision").equals(7L)
                && p.get("frame_ms").equals(times) && p.get("find_frames").equals(false)));
        for (var bad : java.util.List.of(
                new TutorController.VisualTurn("v","compare",false,times,false,6L),
                new TutorController.VisualTurn("v","compare",false,java.util.List.of(),false,7L),
                new TutorController.VisualTurn("v","compare",false,java.util.List.of(5L,5L),true,7L))) {
            assertThatThrownBy(() -> controller.visualTurn("course","session","Bearer owner",bad))
                    .isInstanceOf(BusinessException.class);
        }
        verifyNoMoreInteractions(transport);
    }

    @Test void aRegionRequiresExactIntegerBoundsAndCannotAuthorizeAutomaticFramesOrSpeech() {
        var crop = new ObjectMapper().createObjectNode();
        var region = crop.putObject("region").put("width", 100).put("height", 80)
            .put("left", 0).put("right", 100).put("top", 40).put("bottom", 80);
        var ids = crop.putArray("frame_ids").add("e".repeat(64));
        var times = java.util.List.of(0L);
        var request = new TutorController.RegionTurn("v","look",false,times,false,7L,crop);
        controller.regionTurn("course","session","Bearer owner",request);
        verify(transport).tutor(argThat(p -> p.get("frame_crop").equals(crop) && p.get("frame_ms").equals(times)
            && p.get("frames_only").equals(true) && p.get("find_frames").equals(false)
            && p.get("owner_id").equals(42L) && p.get("revision").equals(7L)));
        assertThatThrownBy(() -> controller.regionTurn("course","session","Bearer owner",
            new TutorController.RegionTurn("v","look",false,times,true,7L,crop))).isInstanceOf(BusinessException.class);
        for (var edge : java.util.List.of(-1, 40.01, 80, 81)) {
            region.set("top", new ObjectMapper().valueToTree(edge));
            assertThatThrownBy(() -> controller.regionTurn("course","session","Bearer owner",request))
                .isInstanceOf(BusinessException.class);
        }
        region.put("top",40);
        ids.add("b".repeat(64));
        assertThatThrownBy(() -> controller.regionTurn("course","session","Bearer owner",request))
            .isInstanceOf(BusinessException.class);
        verifyNoMoreInteractions(transport);
    }

    @Test void frameOnlyQuestionsNeverFallBackToSendingConversationOrSpeech() {
        controller.framesOnly("course","session","Bearer owner",
                new TutorController.VisualTurn("v","read it",false,java.util.List.of(5L),true,7L));
        verify(transport).tutor(argThat(p -> p.get("owner_id").equals(42L) && p.get("revision").equals(7L)
                && p.get("frame_ms").equals(java.util.List.of(5L)) && p.get("find_frames").equals(true)
                && p.get("frames_only").equals(true)));
        assertThatThrownBy(() -> controller.framesOnly("course","session","Bearer owner",
                new TutorController.VisualTurn("v","read it",false,java.util.List.of(),false,7L)))
                .isInstanceOf(BusinessException.class);
        verifyNoMoreInteractions(transport);
    }

    @Test void planReadsAndEditsCannotSelectAnotherOwnerOrWriteThroughAnOldRevision() throws Exception {
        var list = new TutorController.Plan("LIST",null,null,null,null,null,null,null,null,null);
        controller.plan("course","Bearer owner",new TutorController.PlanRequest(null,list));
        var remember = new TutorController.Plan("REMEMBER",null,null,"r","attempt",null,"Hard","unsure",null,null);
        controller.plan("course","Bearer owner",new TutorController.PlanRequest(7L,remember));
        verify(transport,times(2)).tutor(argThat(p -> p.get("operation").equals("PLAN") && p.get("owner_id").equals(42L)
                && p.get("revision").equals(7L) && !p.containsKey("session_id")));
        assertThat(new ObjectMapper().valueToTree(list).size()).isEqualTo(1);
        assertThatThrownBy(() -> controller.plan("course","Bearer owner",new TutorController.PlanRequest(8L,remember)))
                .isInstanceOf(BusinessException.class);
        assertThatThrownBy(() -> controller.plan("course","Bearer owner",new TutorController.PlanRequest(null,remember)))
                .isInstanceOf(BusinessException.class);
        verifyNoMoreInteractions(transport);
    }

    @Test void missingSectionCannotEnrollTheEntireMap() {
        String part = "c".repeat(64);
        var save = new TutorController.Plan("REMEMBER_SECTION",null,null,"k",null,"turn","Hard","",null,part);
        controller.plan("course","Bearer owner",new TutorController.PlanRequest(7L,save));
        verify(transport).tutor(argThat(p -> p.get("plan").equals(save) && p.get("owner_id").equals(42L)));
        for (var plan : java.util.List.of(
                new TutorController.Plan("REMEMBER_SECTION",null,null,"k",null,"turn","Hard","",null,null),
                new TutorController.Plan("REMEMBER_SECTION",null,null,"k",null,"turn","Hard","",null,"fake"),
                new TutorController.Plan("REMEMBER",null,null,"k",null,"turn","Hard","",null,part),
                new TutorController.Plan("FIND",null,null,null,"attempt",null,null,null,null,part))) {
            assertThatThrownBy(() -> controller.plan("course","Bearer owner",new TutorController.PlanRequest(7L,plan)))
                .isInstanceOf(BusinessException.class);
        }
        verifyNoMoreInteractions(transport);
    }

    @Test void guidedTurnPassesOnlyThePinnedSelectionAndQuestion() {
        controller.guidedTurn("course","session","Bearer owner",
                new TutorController.GuidedTurn("r","help",7L,"topic",3));
        verify(transport).tutor(argThat(p -> p.get("guided").equals(Map.of("topic_id","topic","expected_version",3))
                && p.get("owner_id").equals(42L) && p.get("operation").equals("TURN")));
        assertThatThrownBy(() -> controller.guidedTurn("course","session","Bearer owner",
            new TutorController.GuidedTurn("r","help",6L,"topic",3))).isInstanceOf(BusinessException.class);
        verifyNoMoreInteractions(transport);
    }

    @Test void adaptiveTurnPinsThePreviousTurnUnderTheAuthenticatedRevision() {
        var body = new TutorController.AdaptiveTurn("return", "continue", 7L, "topic", 3, "old");
        controller.adaptiveTurn("course", "session", "Bearer owner", body);
        verify(transport).tutor(argThat(p -> p.get("guided").equals(
            Map.of("topic_id", "topic", "expected_version", 3, "focus", "adaptive", "previous_turn_id", "old"))
            && p.get("owner_id").equals(42L) && p.get("operation").equals("TURN")));
        assertThatThrownBy(() -> controller.adaptiveTurn("course", "session", "Bearer owner",
            new TutorController.AdaptiveTurn("r", "continue", 6L, "topic", 3, "old")))
            .isInstanceOf(BusinessException.class);
        verifyNoMoreInteractions(transport);
    }

    @Test void comparisonSelectsOnlyThePairAtThisRevision() {
        var body = new TutorController.GuidedTurn("compare-1", "compare my notes", 7L, "topic", 3);
        controller.comparisonTurn("course", "session", "Bearer owner", body);
        verify(transport).tutor(argThat(p -> p.get("guided").equals(
            Map.of("topic_id", "topic", "expected_version", 3, "focus", "comparison"))
            && p.get("owner_id").equals(42L) && p.get("operation").equals("TURN")));
        assertThatThrownBy(() -> controller.comparisonTurn("course", "session", "Bearer owner",
            new TutorController.GuidedTurn("r", "compare", 6L, "topic", 3))).isInstanceOf(BusinessException.class);
        verifyNoMoreInteractions(transport);
    }

    @Test void relatedTurnPassesOnlyTheCurrentOwnersPinnedNoteSelection() {
        var body = new TutorController.GuidedTurn("related-1", "find the method", 7L, "topic", 3);
        controller.relatedTurn("course", "session", "Bearer owner", body);
        verify(transport).tutor(argThat(p -> p.get("guided").equals(
            Map.of("topic_id", "topic", "expected_version", 3, "focus", "related"))
            && p.get("owner_id").equals(42L) && p.get("operation").equals("TURN")));
        assertThatThrownBy(() -> controller.relatedTurn("course", "session", "Bearer owner",
            new TutorController.GuidedTurn("r", "help", 6L, "topic", 3))).isInstanceOf(BusinessException.class);
        verifyNoMoreInteractions(transport);
    }

    @Test void reflectionTurnCannotFallBackToAnAnswerOrAcceptAnOldRevision() {
        var body = new TutorController.GuidedTurn("review-1", "check my note", 7L, "topic", 3);
        controller.reflectionTurn("course", "session", "Bearer owner", body);
        verify(transport).tutor(argThat(p -> p.get("guided").equals(
            Map.of("topic_id", "topic", "expected_version", 3, "focus", "reflection"))
            && p.get("owner_id").equals(42L) && p.get("operation").equals("TURN")));
        assertThatThrownBy(() -> controller.reflectionTurn("course", "session", "Bearer owner",
            new TutorController.GuidedTurn("r", "help", 6L, "topic", 3))).isInstanceOf(BusinessException.class);
        verifyNoMoreInteractions(transport);
    }
}
