package com.example.courselingo.qa;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.example.courselingo.auth.dto.CurrentUserResponse;
import com.example.courselingo.auth.service.CurrentUserService;
import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.evidence.*;
import com.example.courselingo.evidence.retrieval.DenseEvidenceClient;
import com.example.courselingo.evidence.retrieval.DenseRetrievalProperties;
import com.example.courselingo.qa.service.*;
import com.example.courselingo.study.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

class StudyAuthorityTest {
    JdbcTemplate jdbc;
    CourseEvidenceService evidence;
    EvidenceIndexSynchronizer indexes;
    DenseEvidenceClient dense;
    StudyEvidenceAuthority authority;
    @BeforeEach void setup() {
        jdbc=new JdbcTemplate(new DriverManagerDataSource("jdbc:h2:mem:"+UUID.randomUUID()+";DB_CLOSE_DELAY=-1", "sa", ""));
        jdbc.execute("CREATE TABLE analysis_task(id VARCHAR(64),user_id BIGINT,content_revision BIGINT,status VARCHAR(32),deleted_at TIMESTAMP,learning_ready_at TIMESTAMP)");
        jdbc.update("INSERT INTO analysis_task VALUES ('task',42,1,'SUCCEEDED',NULL,NULL)");
        evidence=mock(CourseEvidenceService.class); indexes=mock(EvidenceIndexSynchronizer.class); dense=mock(DenseEvidenceClient.class);
        when(indexes.status("task",42L)).thenReturn(new EvidenceIndexSynchronizer.IndexStatus("READY",1,1L,"v1",0,null,null));
        when(evidence.current("task",42L)).thenReturn(List.of(item("e1",0),item("e2",1000),item("e3",2000)));
        when(evidence.selected(eq("task"),eq(42L),any())).thenAnswer(call->{
            LearningScope selection=call.getArgument(2);
            return evidence.current("task",42L).stream().filter(e->selection.evidence_ids().contains(e.evidenceId())).toList();
        });
        authority=new StudyEvidenceAuthority(jdbc,evidence,indexes,dense);
    }
    CourseEvidence item(String id,long start) {
        return item(id,start,"SUBTITLE");
    }
    CourseEvidence item(String id,long start,String type) {
        return new CourseEvidence(id,"task",42L,1,type,id,List.of(id),start,start+1000,"en","source","source",null,false,"v1",id,true,"source",null,false);
    }
    StudyEvidenceAuthority.Request request(String action,List<String> ids,String id) {
        return new StudyEvidenceAuthority.Request(42L,"task",1,action,"stopping condition",null,null,ids,id);
    }
    @Test void timelineIsOriginalChronologicalWholeCourseOnlyAndFenced() {
        var request = new StudyEvidenceAuthority.Request(42L, "task", 1, "TUTOR_TIMELINE", null, null, null, null, null);
        when(evidence.current("task", 42L)).thenReturn(List.of(
            item("late", 9000), item("translation", 0, "SUBTITLE_TRANSLATION"), item("early", 0),
            item("screen", 9600, "OCR"), item("notes", 0, "NOTE")));
        var response = authority.execute(request);
        assertThat(response.get("complete")).isEqualTo(true);
        var rows = (List<Map<String, Object>>) response.get("evidence");
        assertThat(rows).extracting(row -> row.get("evidence_id")).containsExactly("early", "late");
        var hints = (List<Map<String, Object>>) response.get("navigation");
        assertThat(hints).extracting(row -> row.get("evidence_id")).containsExactlyInAnyOrder("screen", "translation");
        assertThat(authority.execute(request("READ", List.of("early"), null))).doesNotContainKey("navigation");
        var scoped = new StudyEvidenceAuthority.Request(42L, "task", 1, "TUTOR_TIMELINE", null, null, null, null, null,
            new LearningScope(1, "segments", "strict", 1, List.of("early")), null);
        assertThatThrownBy(() -> authority.execute(scoped)).isInstanceOf(BusinessException.class);
        assertThatThrownBy(() -> authority.execute(request("TUTOR_TIMELINE", null, null))).isInstanceOf(BusinessException.class);
        when(evidence.current("task", 42L)).thenAnswer(call -> {
            jdbc.update("UPDATE analysis_task SET content_revision=2");
            return List.of(item("stale", 0));
        });
        assertThatThrownBy(() -> authority.execute(request)).isInstanceOf(BusinessException.class);
        verifyNoInteractions(dense);
    }
    @Test void timelineDropsOversizedHintsBeforeSpeechAndNeverReturnsPartialSpeech() {
        var request = new StudyEvidenceAuthority.Request(42L, "task", 1, "TUTOR_TIMELINE", null, null, null, null, null);
        var oversized = "\\".repeat(1024 * 1024);
        var hint = new CourseEvidence("hint", "task", 42L, 1, "OCR", "hint", List.of("hint"),
            0, 1000, "en", oversized, oversized, null, true, "v1", "hint", true, "source", null, false);
        var speech = new CourseEvidence("big", "task", 42L, 1, "SUBTITLE", "big", List.of("big"),
            0, 1000, "en", oversized, oversized, null, false, "v1", "big", true, "source", null, false);
        when(evidence.current("task", 42L)).thenReturn(List.of(item("original", 0), hint));
        assertThat(authority.execute(request)).containsEntry("complete", true).containsEntry("navigation", List.of());
        when(evidence.current("task", 42L)).thenReturn(List.of(item("original", 0), speech, item("screen", 0, "OCR")));
        assertThat(authority.execute(request)).containsEntry("complete", false)
            .containsEntry("evidence", List.of()).containsEntry("navigation", List.of());
    }
    @Test void focusUsesHalfOpenOriginalSubtitlesAndRejectsScopeDrift() {
        when(evidence.current("task",42L)).thenReturn(List.of(
            item("translation",1000,"SUBTITLE_TRANSLATION"),item("earlier",0),item("current",1000),item("later",2000)));
        var result = authority.execute(new StudyEvidenceAuthority.Request(
            42L,"task",1,"TUTOR_FOCUS",null,1000L,null,null,null));
        var rows = (List<Map<String,Object>>)result.get("evidence");
        assertThat(rows.stream().map(row -> row.get("evidence_id"))).containsExactly("current","earlier","later");
        var gap = authority.execute(new StudyEvidenceAuthority.Request(
            42L,"task",1,"TUTOR_FOCUS",null,3000L,null,null,null));
        assertThat((List<?>)gap.get("evidence")).isEmpty();
        jdbc.update("UPDATE analysis_task SET content_revision=2");
        assertThatThrownBy(() -> authority.execute(new StudyEvidenceAuthority.Request(
            42L,"task",1,"TUTOR_FOCUS",null,1000L,null,null,null))).isInstanceOf(BusinessException.class);
        verifyNoInteractions(dense);
    }

    @Test void rejectsCrossOwnerDeletedAndStaleBeforeReadingSource() {
        assertThatThrownBy(()->authority.current("task",99L,false)).isInstanceOf(BusinessException.class);
        jdbc.update("UPDATE analysis_task SET content_revision=2");
        assertThatThrownBy(()->authority.execute(request("READ",List.of("e1"),null))).isInstanceOf(BusinessException.class);
        jdbc.update("UPDATE analysis_task SET deleted_at=CURRENT_TIMESTAMP");
        assertThatThrownBy(()->authority.current("task",42L,false)).isInstanceOf(BusinessException.class);
        verifyNoInteractions(evidence);
    }
    @Test void readAndNeighborToolsAreBoundedAndRejectUnknownReferences() {
        var result=authority.execute(request("WINDOW",null,"e2"));
        assertThat((List<?>)result.get("evidence")).hasSize(3);
        assertThatThrownBy(()->authority.execute(request("READ",List.of("foreign-id"),null))).isInstanceOf(BusinessException.class);
        assertThatThrownBy(()->authority.execute(request("HTTP",List.of(),null))).isInstanceOf(BusinessException.class);
    }
    @Test void sourceChangeDuringDenseCallPreventsReturningContext() {
        when(dense.retrieve(eq("task"),eq(42L),anyList(),anyString(),isNull(),isNull(),eq(4))).thenAnswer(call->{
            jdbc.update("UPDATE analysis_task SET content_revision=2");
            return List.of(item("e1",0));
        });
        assertThatThrownBy(()->authority.execute(request("SEARCH",null,null))).isInstanceOf(BusinessException.class);
    }
    @SuppressWarnings("unchecked")
    List<String> ids(Map<String,Object> response) {
        return ((List<Map<String,Object>>)response.get("evidence")).stream().map(e->(String)e.get("evidence_id")).toList();
    }
    @Test void searchUsesOriginalSpeechAndCompletesAdjacentContextWithoutDuplicateTranslation() {
        var original=item("e2",1000); var translation=item("t2",1000,"SUBTITLE_TRANSLATION");
        when(evidence.current("task",42L)).thenReturn(List.of(item("e3",2000),translation,item("e1",0),original));
        when(dense.retrieve(eq("task"),eq(42L),anyList(),anyString(),isNull(),isNull(),eq(4)))
            .thenReturn(List.of(translation,original));
        assertThat(ids(authority.execute(request("SEARCH",null,null)))).containsExactly("e2","e3","e1");
    }
    @Test void tutorSearchRanksCanonicalEvidenceAndRechecksRevisionAfterDenseRetrieval() {
        var original=item("e2",1000);
        var translation=item("t2",1000,"SUBTITLE_TRANSLATION");
        var all=List.of(item("e3",2000),translation,item("e1",0),original);
        when(evidence.current("task",42L)).thenReturn(all);
        when(dense.retrieve("task",42L,all,"source",null,null,8)).thenReturn(List.of(translation,original));
        var request=new StudyEvidenceAuthority.Request(42L,"task",1,"TUTOR_SEARCH","source",
            null,null,null,null,null,null,StudyEvidenceAuthority.TutorStrategy.HYBRID_8_NEIGHBORS);
        assertThat(ids(authority.execute(request))).containsExactly("e2","e1","e3");

        var practice=new StudyEvidenceAuthority.Request(42L,"task",1,"SEARCH","source",
            null,null,null,null,null,null,StudyEvidenceAuthority.TutorStrategy.HYBRID_8_NEIGHBORS);
        assertThat(ids(authority.execute(practice))).containsExactly("e2","e1","e3");
        var window=new StudyEvidenceAuthority.Request(42L,"task",1,"SEARCH","source",
            0L,1000L,null,null,null,null,StudyEvidenceAuthority.TutorStrategy.HYBRID_8_NEIGHBORS);
        assertThatThrownBy(()->authority.execute(window)).isInstanceOf(BusinessException.class);

        when(dense.retrieve("task",42L,all,"source",null,null,8)).thenAnswer(call->{
            jdbc.update("UPDATE analysis_task SET content_revision=2");
            return List.of(translation,original);
        });
        assertThatThrownBy(()->authority.execute(request)).isInstanceOf(BusinessException.class);
    }
    @Test void windowUsesSameModalityInTimeOrderAndDoesNotWrapToTranslation() {
        when(evidence.current("task",42L)).thenReturn(List.of(item("e3",2000),item("e1",0),item("e2",1000),item("t1",0,"SUBTITLE_TRANSLATION")));
        assertThat(ids(authority.execute(request("WINDOW",null,"e3")))).containsExactly("e2","e3");
    }
    @Test void searchContextKeepsVisualSourcesAndRequestedTimeBoundary() {
        var visual=item("ocr",1000,"OCR"); var first=item("e1",0);
        when(evidence.current("task",42L)).thenReturn(List.of(first,item("e2",1000),item("e3",2000),visual));
        when(dense.retrieve(eq("task"),eq(42L),anyList(),anyString(),eq(1000L),eq(1999L),eq(4)))
            .thenReturn(List.of(item("e2",1000),visual));
        var bounded=new StudyEvidenceAuthority.Request(42L,"task",1,"SEARCH","topic",1000L,1999L,null,null);
        assertThat(ids(authority.execute(bounded))).containsExactly("e2","ocr","e1");
    }
    @Test void unreadyIndexBlocksSourceButAllowsCancellationAuthorityCheck() {
        when(indexes.status("task",42L)).thenReturn(new EvidenceIndexSynchronizer.IndexStatus("FAILED",1,null,null,1,null,null));
        assertThat(authority.execute(request("CHECK",null,null)).get("revision")).isEqualTo(1L);
        assertThatThrownBy(()->authority.execute(request("SEARCH",null,null))).isInstanceOf(BusinessException.class);
    }
    @Test void runningCourseIsStudiableOnlyAfterItsSubtitlesOpenedLearning() {
        jdbc.update("UPDATE analysis_task SET status='RUNNING'");
        assertThatThrownBy(()->authority.current("task",42L,false)).isInstanceOf(BusinessException.class)
            .extracting("errorCode").isEqualTo(ErrorCode.TASK_INVALID_STATUS);
        jdbc.update("UPDATE analysis_task SET learning_ready_at=CURRENT_TIMESTAMP");
        assertThat(authority.execute(request("WINDOW",null,"e2")).get("evidence")).asList().hasSize(3);
        for (String ended : List.of("FAILED","CANCELED","QUEUED")) {
            jdbc.update("UPDATE analysis_task SET status=?",ended);
            assertThatThrownBy(()->authority.current("task",42L,false)).isInstanceOf(BusinessException.class);
        }
    }
    @Test void sameRevisionIndexCatchUpKeepsStudyAvailable() {
        when(indexes.status("task",42L)).thenReturn(new EvidenceIndexSynchronizer.IndexStatus("PENDING",1,1L,"v1",0,null,null));
        assertThat(authority.execute(request("WINDOW",null,"e2")).get("evidence")).asList().hasSize(3);
        when(indexes.status("task",42L)).thenReturn(new EvidenceIndexSynchronizer.IndexStatus("INDEXING",1,1L,"v1",0,null,null));
        assertThat(authority.execute(request("WINDOW",null,"e2")).get("evidence")).asList().hasSize(3);
        // An index built for another revision is never served.
        when(indexes.status("task",42L)).thenReturn(new EvidenceIndexSynchronizer.IndexStatus("PENDING",1,0L,"v1",0,null,null));
        assertThatThrownBy(()->authority.execute(request("WINDOW",null,"e2"))).isInstanceOf(BusinessException.class)
            .extracting("errorCode").isEqualTo(ErrorCode.STUDY_INDEX_NOT_READY);
    }
    @Test void passageResolvesOnlyExactOwnedSpeechAndChecksVersionAfterReading() {
        when(evidence.current("task",42L)).thenReturn(List.of(item("third",2000),item("first",0),
            item("translated",1000,"SUBTITLE_TRANSLATION"),item("second",1000),item("fourth",3000)));
        var passage = authority.passage("task",42,1000,2000);
        assertThat(passage.revision()).isEqualTo(1);
        assertThat(passage.sources()).extracting(StudyEvidenceAuthority.Line::evidence_id)
            .containsExactly("first","second","third");
        assertThat(authority.passage("task",42,0,1000).sources()).hasSize(2);
        assertThatThrownBy(()->authority.passage("task",42,1000,1999)).isInstanceOf(BusinessException.class);
        assertThatThrownBy(()->authority.passage("task",43,1000,2000)).isInstanceOf(BusinessException.class);
        when(evidence.current("task",42L)).thenReturn(List.of(item("a",0),item("b",0)));
        assertThatThrownBy(()->authority.passage("task",42,0,1000)).extracting("errorCode").isEqualTo(ErrorCode.STUDY_CONFLICT);
        when(evidence.current("task",42L)).thenAnswer(call -> {
            jdbc.update("UPDATE analysis_task SET content_revision=2");
            return List.of(item("a",0));
        });
        assertThatThrownBy(()->authority.passage("task",42,0,1000)).extracting("errorCode").isEqualTo(ErrorCode.STUDY_CONFLICT);
        verifyNoInteractions(dense,indexes);
    }

    @Test void betweenIsBoundToOwnedOriginalSpeechAndRechecksTheCourse() {
        when(evidence.current("task",42L)).thenReturn(List.of(item("right",3000),item("left",0),
                item("translated",1000,"SUBTITLE_TRANSLATION"),item("slide",1500,"OCR"),item("middle",1000)));
        var gap = authority.between("task",42,1,"left","right");
        assertThat(gap.total()).isOne();
        assertThat(gap.sources()).extracting(StudyEvidenceAuthority.Line::evidence_id).containsExactly("middle");
        assertThat(authority.between("task",42,1,"left","middle").sources()).isEmpty();
        assertThatThrownBy(() -> authority.between("task",42,1,"right","left")).isInstanceOf(BusinessException.class);
        assertThatThrownBy(() -> authority.between("task",42,1,"left","translated")).isInstanceOf(BusinessException.class);
        assertThatThrownBy(() -> authority.between("task",43,1,"left","right")).extracting("errorCode").isEqualTo(ErrorCode.TASK_NOT_FOUND);
        assertThatThrownBy(() -> authority.between("task",42,0,"left","right")).extracting("errorCode").isEqualTo(ErrorCode.STUDY_CONFLICT);
        when(evidence.current("task",42L)).thenAnswer(call -> {
            jdbc.update("UPDATE analysis_task SET deleted_at=CURRENT_TIMESTAMP");
            return List.of(item("left",0),item("middle",1000),item("right",2000));
        });
        assertThatThrownBy(() -> authority.between("task",42,1,"left","right")).extracting("errorCode").isEqualTo(ErrorCode.TASK_NOT_FOUND);
        verifyNoInteractions(dense,indexes);
    }

    @Test void betweenPagesResumeAfterTheLastVisibleId() {
        int limit = LearningScope.MAX_SEGMENTS;
        var material = java.util.stream.IntStream.rangeClosed(0, limit+2)
                .mapToObj(i -> item("p"+i,i*1000L)).toList();
        when(evidence.current("task",42L)).thenReturn(material);
        String last = material.getLast().evidenceId();
        var gap = authority.between("task",42,1,"p0",last);
        assertThat(gap.total()).isEqualTo(limit+1);
        assertThat(gap.sources()).hasSize(limit);
        var rest = authority.between("task",42,1,gap.sources().getLast().evidence_id(),last);
        assertThat(rest.sources()).extracting(StudyEvidenceAuthority.Line::evidence_id).containsExactly("p"+(limit+1));
    }

    @Test void withoutIndexOnlyDirectSingleAndItsFrozenContinuationsCanRun() throws Exception {
        when(indexes.status("task",42L)).thenReturn(new EvidenceIndexSynchronizer.IndexStatus("FAILED",1,null,null,1,null,null));
        var users=mock(CurrentUserService.class);
        when(users.currentUser("auth")).thenReturn(new CurrentUserResponse(42L,"owner@test.invalid","ACTIVE"));
        var properties=new StudyProperties(); properties.setEnabled(true);
        var transport=mock(StudyTransport.class);
        var json=new ObjectMapper();
        var controller=new StudyController(users,properties,authority,transport,json);
        var saved=json.createObjectNode();
        var run=saved.putObject("run").put("session_id","s").put("run_id","r").put("practice_format","single");
        run.set("learning_scope",json.valueToTree(scope("strict","e2")));
        var calls=new java.util.ArrayList<String>();
        when(transport.command(anyMap())).thenAnswer(call->{
            Map<String,Object> body=call.getArgument(0);
            assertThat(body).containsEntry("owner_id",42L).containsEntry("course_id","task").containsEntry("revision",1L);
            calls.add((String)body.get("operation"));
            if ("READ".equals(body.get("operation"))) {
                assertThat(body).containsEntry("session_id","s").containsEntry("run_id","r");
                return saved;
            }
            return json.createObjectNode();
        });
        controller.command("task","auth",new StudyController.Command("CREATE_SESSION",null,null,"key",null,0));
        var start=json.createObjectNode().put("operation","START").put("session_id","s").put("request_key","key")
            .put("goal","practice").put("practice_format","single");
        start.set("learning_scope",run.get("learning_scope"));
        controller.scopedCommand("task","auth",json.treeToValue(start,StudyController.Command.class));
        assertThat(calls).containsExactly("CREATE_SESSION","START");
        calls.clear();
        for (var format: List.of("open","choice")) {
            start.put("practice_format",format);
            assertThatThrownBy(()->controller.scopedCommand("task","auth",json.treeToValue(start,StudyController.Command.class)))
                .extracting("errorCode").isEqualTo(ErrorCode.STUDY_INDEX_NOT_READY);
        }
        start.put("practice_format","single");
        for (var denied: List.of(scope("course","e2"),scope("strict","missing"),scope("strict"),
            new LearningScope(1,"course","strict",1,List.of()),new LearningScope(1,"segments","strict",2,List.of("e2")))) {
            start.set("learning_scope",json.valueToTree(denied));
            assertThatThrownBy(()->controller.scopedCommand("task","auth",json.treeToValue(start,StudyController.Command.class)))
                .isInstanceOf(BusinessException.class);
        }
        assertThat(calls).isEmpty();
        var feedback=new StudyController.Command("START_FEEDBACK","s","r","key",null,0,"a",0,null,null,null,"attempt",null,null,null);
        for (var continuation: List.of(feedback,
                new StudyController.Command("SAVE_ATTEMPT","s","r","key",null,0,"a",0,"answer",0,null),
                new StudyController.Command("ANSWERS","s","r",null,null,0),
                new StudyController.Command("DECIDE_APPROVAL","s","r","key",null,0,null,null,null,null,null,null,null,null,null,null,"approve",null))) {
            controller.command("task","auth",continuation);
            assertThat(calls).containsExactly("READ",continuation.operation());
            calls.clear();
        }
        for (var invalid: List.of(scope("course","e2"),scope("strict","unknown"),
                new LearningScope(1,"segments","strict",0,List.of("e2")))) {
            run.set("learning_scope",json.valueToTree(invalid));
            assertThatThrownBy(()->controller.command("task","auth",feedback)).isInstanceOf(BusinessException.class);
            assertThat(calls).containsExactly("READ");
            calls.clear();
        }
        run.set("learning_scope",json.valueToTree(scope("strict","e2")));
        run.put("run_id","other");
        assertThatThrownBy(()->controller.command("task","auth",feedback)).isInstanceOf(BusinessException.class);
        jdbc.update("UPDATE analysis_task SET deleted_at=CURRENT_TIMESTAMP");
        assertThatThrownBy(()->controller.command("task","auth",feedback)).extracting("errorCode").isEqualTo(ErrorCode.TASK_NOT_FOUND);
        assertThat(calls).containsExactly("READ");
        verifyNoInteractions(dense);
    }

    @Test void strictReadWorksBeyondIndexCapacityButSearchAndOtherReadsStillRequireIndex() {
        when(indexes.status("task",42L)).thenReturn(new EvidenceIndexSynchronizer.IndexStatus("FAILED",1,null,null,1,null,null));
        when(evidence.current("task",42L)).thenReturn(java.util.stream.IntStream.rangeClosed(0,2000)
            .mapToObj(i -> item("e"+i,i*1000L)).toList());
        var selection=scope("strict","e2000");
        assertThat(ids(authority.execute(scoped("READ",selection,false,List.of("e2000"),null)))).containsExactly("e2000");
        assertThatThrownBy(()->authority.execute(scoped("READ",selection,false,List.of("e1"),null)))
            .extracting("errorCode").isEqualTo(ErrorCode.STUDY_NOT_FOUND);
        for (var blocked : List.of(scoped("SEARCH",selection,false,null,null),scoped("WINDOW",selection,false,null,"e2000"),
                scoped("READ",scope("course","e2000"),false,List.of("e2000"),null),request("READ",List.of("e2000"),null))) {
            assertThatThrownBy(()->authority.execute(blocked)).extracting("errorCode")
                .isEqualTo(ErrorCode.STUDY_INDEX_NOT_READY);
        }
        verifyNoInteractions(dense);
    }

    @Test void serviceSignatureBindsPathTimeAndBody() throws Exception {
        var config=new DenseRetrievalProperties();config.setServiceSecret("test-study-context-secret-32-bytes-minimum");
        try(var client=new StudyTransport(config,new ObjectMapper())) {
            String path="/internal/v1/study/evidence", timestamp=Long.toString(Instant.now().getEpochSecond());
            byte[] body="{\"owner_id\":42}".getBytes(StandardCharsets.UTF_8);
            String signature=client.signature(path,timestamp,body);
            client.verify(path,timestamp,signature,body);
            assertThatThrownBy(()->client.verify("/internal/v1/retrieve",timestamp,signature,body)).isInstanceOf(BusinessException.class);
            assertThatThrownBy(()->client.verify(path,timestamp,signature,"{}".getBytes(StandardCharsets.UTF_8))).isInstanceOf(BusinessException.class);
            assertThatThrownBy(()->client.verify(path,"0",signature,body)).isInstanceOf(BusinessException.class);
        }
    }
    LearningScope scope(String policy,String... ids) { return new LearningScope(1,"segments",policy,1,List.of(ids)); }
    StudyEvidenceAuthority.Request scoped(String action, LearningScope scope, boolean expand, List<String> ids, String anchor) {
        return new StudyEvidenceAuthority.Request(42L,"task",1,action,"topic",null,null,ids,anchor,scope,expand);
    }
    @Test void strictScopeBoundsSearchReadAndNeighborsBeforeRetrieval() {
        var selection=scope("strict","e2");
        when(dense.retrieve(eq("task"),eq(42L),anyList(),anyString(),isNull(),isNull(),eq(4))).thenAnswer(call->{
            List<CourseEvidence> pool=call.getArgument(2);
            assertThat(pool).extracting(CourseEvidence::evidenceId).containsExactly("e2");return pool;
        });
        assertThat(ids(authority.execute(scoped("SEARCH",selection,false,null,null)))).containsExactly("e2");
        assertThat(ids(authority.execute(scoped("WINDOW",selection,false,null,"e2")))).containsExactly("e2");
        assertThatThrownBy(()->authority.execute(scoped("READ",selection,false,List.of("e1"),null))).isInstanceOf(BusinessException.class);
        assertThatThrownBy(()->authority.execute(scoped("WINDOW",selection,false,null,"e1"))).isInstanceOf(BusinessException.class);
        assertThatThrownBy(()->authority.execute(scoped("SEARCH",selection,true,null,null))).isInstanceOf(BusinessException.class);
        assertThat(authority.execute(scoped("CHECK",selection,false,null,null)).get("learning_scope")).isEqualTo(selection);
    }
    @Test void expansionRequiresUserPermissionAndExplicitSearchIntent() {
        when(dense.retrieve(anyString(),anyLong(),anyList(),anyString(),isNull(),isNull(),anyInt()))
            .thenAnswer(call->{List<CourseEvidence> pool=call.getArgument(2);return List.of(pool.getFirst());});
        assertThat(ids(authority.execute(scoped("SEARCH",scope("course","e2"),false,null,null)))).containsExactly("e2");
        assertThat(ids(authority.execute(scoped("SEARCH",scope("course","e2"),true,null,null)))).contains("e1");
        // Course expansion is an explicit learner permission, not a per-READ search flag.
        assertThat(ids(authority.execute(scoped("READ",scope("course","e2"),false,List.of("e1"),null)))).containsExactly("e1");
        assertThat(ids(authority.execute(scoped("WINDOW",scope("course","e2"),false,null,"e1")))).containsExactly("e1","e2");
        assertThatThrownBy(()->authority.execute(scoped("READ",scope("course","e2"),false,List.of("foreign-id"),null))).isInstanceOf(BusinessException.class);
    }
    @Test void ownershipRevokedDuringScopedSourceReadStopsTheResponse() {
        when(evidence.current("task",42L)).thenAnswer(call->{
            jdbc.update("UPDATE analysis_task SET user_id=99 WHERE id='task'");
            return List.of(item("e2",1000));
        });
        assertThatThrownBy(()->authority.execute(scoped("READ",scope("strict","e2"),false,List.of("e2"),null)))
            .isInstanceOf(BusinessException.class);
        verifyNoInteractions(dense);
    }
    @Test void malformedStaleAndCrossCourseSelectionsFailBeforeRetrieval() {
        for(var selection:List.of(scope("strict"),scope("strict","foreign"),scope("strict","e1","e1"),
                new LearningScope(1,"segments","strict",2,List.of("e1")))) {
            assertThatThrownBy(()->authority.execute(scoped("CHECK",selection,false,null,null))).isInstanceOf(BusinessException.class);
        }
        assertThatThrownBy(()->authority.execute(new StudyEvidenceAuthority.Request(99L,"task",1,"CHECK",null,null,null,null,null,scope("strict","e1"),false))).isInstanceOf(BusinessException.class);
        verifyNoInteractions(dense);
    }

}
