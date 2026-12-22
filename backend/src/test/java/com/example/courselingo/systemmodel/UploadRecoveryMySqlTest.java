package com.example.courselingo.systemmodel;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.example.courselingo.auth.dto.CurrentUserResponse;
import com.example.courselingo.auth.service.CurrentUserService;
import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.mq.AnalysisTaskMessageProducer;
import com.example.courselingo.task.dto.CreateAnalysisTaskRequest;
import com.example.courselingo.task.mapper.AnalysisTaskMapper;
import com.example.courselingo.task.mapper.TaskLogMapper;
import com.example.courselingo.task.ratelimit.AnalysisRateLimitResult;
import com.example.courselingo.task.ratelimit.AnalysisRateLimitService;
import com.example.courselingo.task.service.AnalysisTaskStateService;
import com.example.courselingo.task.service.TaskCreationService;
import com.example.courselingo.task.service.TaskCreationServiceImpl;
import com.example.courselingo.upload.mapper.UploadSessionMapper;
import com.example.courselingo.upload.service.UploadSessionServiceImpl;
import java.time.Clock;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.apache.ibatis.session.SqlSession;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.aop.framework.ProxyFactory;
import org.springframework.transaction.annotation.AnnotationTransactionAttributeSource;
import org.springframework.transaction.interceptor.TransactionInterceptor;

@EnabledIfEnvironmentVariable(named = "SYSTEM_MODEL_TEST_JDBC_URL", matches = ".+")
class UploadRecoveryMySqlTest {
    private SqlSession mappers(SystemModelMySqlFixture db) throws Exception {
        var config = new MybatisConfiguration();
        config.addMapper(UploadSessionMapper.class);
        config.addMapper(AnalysisTaskMapper.class);
        var factory = new MybatisSqlSessionFactoryBean();
        factory.setDataSource(db.dataSource);
        factory.setConfiguration(config);
        return new SqlSessionTemplate(factory.getObject());
    }

    private void upload(SystemModelMySqlFixture db, long owner, String id, String status) {
        db.jdbc.update("""
            INSERT INTO upload_session
            (id,user_id,filename,ext,total_chunks,chunk_size_bytes,size_bytes,file_md5,status,storage_type,object_key,updated_at)
            VALUES (?,?,'实验课.webm','webm',1,420,420,'test',?,'MINIO','private','2026-12-01 00:00:00')
            """, id, owner, status);
    }

    @Test
    void onlyUnprocessedStoredUploadsOfTheCurrentUserAppearEvenAfterSoftDeletion() throws Exception {
        try (var db = new SystemModelMySqlFixture()) {
            long owner = db.user(), other = db.user();
            var users = mock(CurrentUserService.class);
            when(users.currentUser("owner")).thenReturn(new CurrentUserResponse(owner, "owner@example.invalid", "ACTIVE"));
            var service = new UploadSessionServiceImpl(users, mappers(db).getMapper(UploadSessionMapper.class));
            db.task(owner);
            db.jdbc.update("UPDATE analysis_task SET deleted_at=NOW() WHERE id=?", db.task(owner));
            upload(db, other, "someone_else", "STORED");
            upload(db, owner, "half", "UPLOADING");
            assertThat(service.pending("owner", 1).items()).isEmpty();
            assertThatThrownBy(() -> service.pending("owner", 0)).isInstanceOf(BusinessException.class);
            for (int n = 0; n < 8; n++) upload(db, owner, "demo_" + n, "STORED");
            var first = service.pending("owner", 1);
            var next = service.pending("owner", 2);
            assertThat(first.hasMore()).isTrue();
            assertThat(next.hasMore()).isFalse();
            var rows = java.util.stream.Stream.concat(first.items().stream(), next.items().stream()).toList();
            assertThat(rows).hasSize(8).allSatisfy(row -> {
                assertThat(row.filename()).isEqualTo("实验课.webm");
                assertThat(row.sizeBytes()).isEqualTo(420);
                assertThat(row.uploadedAt()).isNotNull();
            });
            for (int n = 0; n < rows.size(); n++) assertThat(rows.get(n).uploadId()).isEqualTo("demo_" + (7 - n));
        }
    }

    @Test
    void parallelConfirmationSendsOneMessageAndNeverRevivesADeletedCourse() throws Exception {
        try (var db = new SystemModelMySqlFixture(); var pool = Executors.newFixedThreadPool(2)) {
            long owner = db.user();
            upload(db, owner, "course", "STORED");
            var session = mappers(db);
            var users = mock(CurrentUserService.class);
            var auth = new CurrentUserResponse(owner, "owner@example.invalid", "ACTIVE");
            var both = new CyclicBarrier(2);
            when(users.currentUser("parallel")).thenAnswer(call -> {
                // Authentication must open a read before either tab can take the upload lock.
                db.jdbc.queryForObject("SELECT id FROM user_account WHERE id=?", Long.class, owner);
                both.await(10, TimeUnit.SECONDS);
                return auth;
            });
            when(users.currentUser("later")).thenReturn(auth);
            var rate = mock(AnalysisRateLimitService.class);
            when(rate.checkAndConsume(owner)).thenReturn(AnalysisRateLimitResult.allowed(10, 9));
            var messages = mock(AnalysisTaskMessageProducer.class);
            var target = new TaskCreationServiceImpl(users, session.getMapper(UploadSessionMapper.class), rate,
                session.getMapper(AnalysisTaskMapper.class), mock(AnalysisTaskStateService.class),
                messages, mock(TaskLogMapper.class), Clock.systemUTC());
            var proxy = new ProxyFactory(target);
            var interceptor = new TransactionInterceptor();
            interceptor.setTransactionManager(db.transactions);
            interceptor.setTransactionAttributeSource(new AnnotationTransactionAttributeSource());
            proxy.addAdvice(interceptor);
            var service = (TaskCreationService) proxy.getProxy();
            var request = new CreateAnalysisTaskRequest("course", "zh-CN", "zh", true);
            var first = pool.submit(() -> service.create(request, "parallel"));
            var second = pool.submit(() -> service.create(request, "parallel"));
            var task = first.get(15, TimeUnit.SECONDS).taskId();
            assertThat(second.get(15, TimeUnit.SECONDS).taskId()).isEqualTo(task);
            assertThatThrownBy(() -> service.create(
                new CreateAnalysisTaskRequest("course", "zh-CN", "en", true), "later"))
                .isInstanceOf(BusinessException.class).extracting("errorCode").isEqualTo(ErrorCode.UPLOAD_ALREADY_PROCESSED);
            db.jdbc.update("UPDATE analysis_task SET deleted_at=NOW() WHERE id=?", task);
            assertThatThrownBy(() -> service.create(request, "later")).isInstanceOf(BusinessException.class)
                .extracting("errorCode").isEqualTo(ErrorCode.UPLOAD_ALREADY_PROCESSED);
            verify(rate).checkAndConsume(owner);
            verify(messages).send(any(), any());
            assertThat(db.jdbc.queryForObject("SELECT COUNT(*) FROM analysis_task", Integer.class)).isOne();
        }
    }
}
