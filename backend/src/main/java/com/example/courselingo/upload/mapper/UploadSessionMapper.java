package com.example.courselingo.upload.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.example.courselingo.upload.entity.UploadSession;
import java.util.Collection;
import java.util.List;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

@Mapper
public interface UploadSessionMapper extends BaseMapper<UploadSession> {

    // An upload behind a deleted course must never come back as an unfinished draft.
    @Select("""
        SELECT u.id, u.filename, u.size_bytes, u.updated_at FROM upload_session u
        WHERE u.user_id=#{owner} AND u.status='STORED'
          AND NOT EXISTS (SELECT 1 FROM analysis_task t WHERE t.upload_id=u.id)
        ORDER BY u.updated_at DESC, u.id DESC LIMIT #{limit} OFFSET #{offset}
        """)
    List<UploadSession> pending(@Param("owner") long owner, @Param("offset") long offset, @Param("limit") int limit);

    default UploadSession lockForFirstTask(String id, Long userId) {
        return selectOne(Wrappers.<UploadSession>lambdaQuery()
            .eq(UploadSession::getId, id)
            .eq(UploadSession::getUserId, userId)
            .last("FOR UPDATE"));
    }

    default UploadSession selectByIdAndUserId(String id, Long userId) {
        return selectOne(Wrappers.<UploadSession>lambdaQuery()
            .eq(UploadSession::getId, id)
            .eq(UploadSession::getUserId, userId));
    }

    default List<UploadSession> selectByIdsAndUserId(Collection<String> ids, Long userId) {
        return selectList(Wrappers.<UploadSession>lambdaQuery()
            .select(UploadSession::getId, UploadSession::getUserId, UploadSession::getFilename)
            .in(UploadSession::getId, ids)
            .eq(UploadSession::getUserId, userId));
    }

    default int updateStatusByIdAndUserId(String id, Long userId, String status) {
        return update(Wrappers.<UploadSession>lambdaUpdate()
            .eq(UploadSession::getId, id)
            .eq(UploadSession::getUserId, userId)
            .in(UploadSession::getStatus, "CREATED", "UPLOADING")
            .set(UploadSession::getStatus, status));
    }
}
