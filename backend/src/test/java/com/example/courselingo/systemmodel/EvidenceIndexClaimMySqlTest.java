package com.example.courselingo.systemmodel;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import com.example.courselingo.evidence.CourseEvidenceService;
import com.example.courselingo.evidence.EvidenceIndexClient;
import com.example.courselingo.evidence.EvidenceIndexSynchronizer;
import java.util.Properties;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

@EnabledIfEnvironmentVariable(named = "SYSTEM_MODEL_TEST_JDBC_URL", matches = ".+")
class EvidenceIndexClaimMySqlTest {
    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void concurrentPublicationDoesNotBlockAnotherCourseOrLoseTheNewSequence(boolean deleted)
            throws Exception {
        try (var db = new SystemModelMySqlFixture()) {
            var settings = new Properties();
            settings.setProperty("sessionVariables", "innodb_lock_wait_timeout=2");
            db.dataSource.setConnectionProperties(settings);
            long owner = db.user();
            String busy = db.task(owner), other = db.task(owner);
            if (deleted) db.jdbc.update("UPDATE analysis_task SET deleted_at=CURRENT_TIMESTAMP WHERE user_id=?", owner);
            db.jdbc.update("""
                INSERT INTO evidence_index_sync(task_id,user_id,desired_sequence,available_at,updated_at)
                VALUES (?,?,1,CURRENT_TIMESTAMP - INTERVAL 2 MINUTE,CURRENT_TIMESTAMP),
                       (?,?,2,CURRENT_TIMESTAMP - INTERVAL 1 MINUTE,CURRENT_TIMESTAMP)
                """, busy, owner, other, owner);
            var client = mock(EvidenceIndexClient.class);
            when(client.enabled()).thenReturn(true);
            when(client.sync(anyString(), eq(owner), anyLong(), anyLong(), anyList(), eq(deleted))).thenReturn("v1");
            var sync = new EvidenceIndexSynchronizer(
                    db.jdbc, mock(CourseEvidenceService.class), client, db.transactions);
            Runnable poll = deleted ? sync::synchronizeDeletes : sync::synchronize;

            // Source publication takes the course lock before it touches the index outbox.
            try (var writer = db.dataSource.getConnection();
                 var lock = writer.prepareStatement("SELECT id FROM analysis_task WHERE id=? FOR UPDATE");
                 var append = writer.prepareStatement(
                         "UPDATE evidence_index_sync SET desired_sequence=3 WHERE task_id=?")) {
                writer.setAutoCommit(false);
                lock.setString(1, busy);
                try (var row = lock.executeQuery()) {
                    assertThat(row.next()).isTrue();
                }
                poll.run();
                verify(client).sync(eq(other), eq(owner), anyLong(), eq(2L), anyList(), eq(deleted));
                verify(client, never()).sync(eq(busy), anyLong(), anyLong(), anyLong(), anyList(), anyBoolean());
                append.setString(1, busy);
                assertThat(append.executeUpdate()).isOne();
                writer.commit();
            }
            poll.run();
            verify(client).sync(eq(busy), eq(owner), anyLong(), eq(3L), anyList(), eq(deleted));
            assertThat(db.jdbc.queryForObject("""
                SELECT COUNT(*) FROM evidence_index_sync WHERE synced_sequence=desired_sequence
                    AND claim_id IS NULL AND status=?
                """, Integer.class, deleted ? "DELETED" : "READY")).isEqualTo(2);
        }
    }
}
