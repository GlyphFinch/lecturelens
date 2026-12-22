package com.example.courselingo.upload.service;

import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.upload.entity.UploadSession;
import com.example.courselingo.upload.mapper.UploadSessionMapper;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.locks.ReentrantReadWriteLock;
import java.util.function.Function;
import java.util.regex.Pattern;
import org.springframework.stereotype.Component;

@Component
public class UploadSessionOwnerGuard {

    private static final Pattern UPLOAD_ID_PATTERN = Pattern.compile("^up_[A-Za-z0-9_-]+$");
    // The resume endpoint returns every index in a single JSON response.
    // 10,000 indices keep both arrays together below 64 KiB (~98 GiB at
    // the browser's 10 MiB part size) and bound the filesystem walk.
    static final int MAX_CHUNKS = 10_000;

    static void checkCount(Integer count) {
        if (count == null || count < 1 || count > MAX_CHUNKS)
            throw new BusinessException(ErrorCode.UPLOAD_INVALID_CHUNK);
    }

    private final UploadSessionMapper uploadSessionMapper;
    private final ConcurrentHashMap<Scope, Staging> active = new ConcurrentHashMap<>();

    private record Scope(String uploadId, Long owner) {}

    private static final class Staging {
        final ReentrantReadWriteLock lock = new ReentrantReadWriteLock(true);
        int users;
    }

    public UploadSessionOwnerGuard(UploadSessionMapper uploadSessionMapper) {
        this.uploadSessionMapper = uploadSessionMapper;
    }

    public UploadSession requireOwner(String uploadId, Long currentUserId) {
        validateScope(uploadId, currentUserId);
        UploadSession uploadSession = uploadSessionMapper.selectByIdAndUserId(uploadId, currentUserId);
        if (uploadSession == null) {
            throw new BusinessException(ErrorCode.UPLOAD_SESSION_NOT_FOUND);
        }
        return uploadSession;
    }

    <T> T withChunks(String uploadId, Long userId, Function<UploadSession, T> action) {
        return access(uploadId, userId, false, action);
    }

    <T> T withCompletion(String uploadId, Long userId, Function<UploadSession, T> action) {
        return access(uploadId, userId, true, action);
    }

    // Staging is local to one server. Concurrent chunks publish atomically,
    // but assembly must see a stable set all the way through the storage ACK.
    // Acquire before loading the status so a late writer sees STORED. No DB
    // transaction spans either the file copies or the storage request.
    private <T> T access(String uploadId, Long userId, boolean exclusive, Function<UploadSession, T> action) {
        validateScope(uploadId, userId);
        var key = new Scope(uploadId, userId);
        var staging = active.compute(key, (ignored, current) -> {
            var entry = current == null ? new Staging() : current;
            entry.users++;
            return entry;
        });
        var lock = exclusive ? staging.lock.writeLock() : staging.lock.readLock();
        try {
            lock.lockInterruptibly();
            try {
                var session = requireOwner(uploadId, userId);
                checkCount(session.getTotalChunks());
                return action.apply(session);
            } finally {
                lock.unlock();
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new BusinessException(exclusive ? ErrorCode.UPLOAD_MERGE_FAILED : ErrorCode.UPLOAD_CHUNK_SAVE_FAILED, e);
        } finally {
            // Include waiters in the count so a third caller cannot race the
            // last unlock and create an independent lock for this upload.
            active.compute(key, (ignored, entry) -> --entry.users == 0 ? null : entry);
        }
    }

    public void updateStatus(String uploadId, Long currentUserId, String status) {
        validateScope(uploadId, currentUserId);
        if (status == null || status.isBlank()) {
            throw new BusinessException(ErrorCode.COMMON_VALIDATION_FAILED);
        }
        int updated = uploadSessionMapper.updateStatusByIdAndUserId(uploadId, currentUserId, status);
        if (updated != 1) {
            throw new BusinessException(ErrorCode.UPLOAD_SESSION_STATUS_INVALID);
        }
    }

    private void validateScope(String uploadId, Long currentUserId) {
        if (uploadId == null || !UPLOAD_ID_PATTERN.matcher(uploadId).matches()) {
            throw new BusinessException(ErrorCode.UPLOAD_INVALID_SESSION_ID);
        }
        if (currentUserId == null || currentUserId <= 0) {
            throw new BusinessException(ErrorCode.COMMON_UNAUTHORIZED);
        }
    }
}
