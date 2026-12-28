package com.demo.aiknowledge.mapper;

import com.demo.aiknowledge.dto.GovernanceDtos;
import org.apache.ibatis.annotations.*;
import java.util.List;

/** Explicit private-data governance queries; normal knowledge ACL mappers are unchanged. */
@Mapper
public interface GovernanceMapper {
    String LIBRARY_FIELDS = "id,name,visibility,owner_id ownerId,status,description";
    String DOC_FIELDS = "d.id,d.kb_id kbId,d.doc_name docName,d.status,d.archived_from_status archiveFromStatus," +
        "d.create_time createTime,k.owner_id ownerId,k.visibility";
    String DOC_JOIN = " FROM knowledge_doc d JOIN knowledge_base k ON k.id=d.kb_id ";
    String AUDIT_FIELDS = "id,request_id requestId,actor_admin_id actorAdminId,action," +
        "target_owner_id targetOwnerId,target_kb_id targetKbId,target_doc_id targetDocId," +
        "phase,outcome,reason_code reasonCode,result_code resultCode,created_at createdAt";

    @Select("SELECT COUNT(*) FROM knowledge_base")
    long countLibraries();
    @Select("SELECT " + LIBRARY_FIELDS + " FROM knowledge_base ORDER BY id LIMIT #{size} OFFSET #{offset}")
    List<GovernanceDtos.Library> libraries(@Param("offset") long offset, @Param("size") int size);
    @Select("SELECT " + LIBRARY_FIELDS + " FROM knowledge_base WHERE id=#{id}")
    GovernanceDtos.Library library(@Param("id") long id);

    @Select("SELECT id,id kbId,owner_id ownerId FROM knowledge_base WHERE id=#{id}")
    GovernanceDtos.Target targetLibrary(@Param("id") long id);
    @Select("SELECT d.id,d.kb_id kbId,k.owner_id ownerId"+DOC_JOIN+"WHERE d.id=#{id}")
    GovernanceDtos.Target targetDocument(@Param("id") long id);

    @Select("SELECT COUNT(*) FROM knowledge_doc WHERE kb_id=#{id}")
    long countDocuments(@Param("id") long id);
    @Select("SELECT " + DOC_FIELDS + DOC_JOIN + "WHERE d.kb_id=#{id} ORDER BY d.id LIMIT #{size} OFFSET #{offset}")
    List<GovernanceDtos.Document> documents(@Param("id") long id, @Param("offset") long offset, @Param("size") int size);
    @Select("SELECT " + DOC_FIELDS + DOC_JOIN + "WHERE d.id=#{id}")
    GovernanceDtos.Document document(@Param("id") long id);
    @Select("SELECT " + DOC_FIELDS + ",d.file_path filePath" + DOC_JOIN + "WHERE d.id=#{id} FOR UPDATE")
    GovernanceDtos.FileRow lockDocument(@Param("id") long id);

    @Select("SELECT COUNT(*) FROM governance_audit")
    long countAudit();
    @Select("SELECT " + AUDIT_FIELDS + " FROM governance_audit ORDER BY id DESC LIMIT #{size} OFFSET #{offset}")
    List<GovernanceDtos.Audit> audit(@Param("offset") long offset,@Param("size") int size);

    @Insert("INSERT INTO governance_audit(request_id,actor_admin_id,action,target_owner_id,target_kb_id,target_doc_id," +
            "phase,outcome,reason_code,result_code,created_at) VALUES(#{requestId},#{actorAdminId},#{action}," +
            "#{targetOwnerId},#{targetKbId},#{targetDocId},#{phase},#{outcome},#{reasonCode},#{resultCode},NOW(6))")
    int appendAudit(GovernanceDtos.Audit entry);

    @Update("UPDATE knowledge_doc SET doc_name=#{name} WHERE id=#{id} AND kb_id=#{kbId} AND status=#{status}")
    int rename(@Param("id") long id,@Param("kbId") long kbId,@Param("status") String status,@Param("name") String name);

    @Update("UPDATE knowledge_doc SET archived_from_status=status,status='ARCHIVED' " +
            "WHERE id=#{id} AND kb_id=#{kbId} AND status=#{oldStatus}")
    int archive(@Param("id") long id,@Param("kbId") long kbId,@Param("oldStatus") String oldStatus);

    @Update("UPDATE knowledge_doc SET status=archived_from_status,archived_from_status=NULL " +
            "WHERE id=#{id} AND kb_id=#{kbId} AND status='ARCHIVED' AND archived_from_status=#{restoreStatus}")
    int restore(@Param("id") long id,@Param("kbId") long kbId,@Param("restoreStatus") String restoreStatus);

    @Update("UPDATE knowledge_doc SET status='DELETING' WHERE id=#{id} AND kb_id=#{kbId} AND status=#{oldStatus}")
    int claimDelete(@Param("id") long id,@Param("kbId") long kbId,@Param("oldStatus") String oldStatus);

    @Select("SELECT COUNT(*) FROM knowledge_chunk WHERE doc_id=#{id}")
    long remainingChunks(@Param("id") long id);
    @Delete("DELETE FROM doc_summary WHERE doc_id=#{id}")
    int deleteSummary(@Param("id") long id);
    @Delete("DELETE FROM doc_view_log WHERE doc_id=#{id}")
    int deleteViewLog(@Param("id") long id);
    @Delete("DELETE FROM knowledge_doc WHERE id=#{id} AND kb_id=#{kbId} AND status='DELETING'")
    int finishDelete(@Param("id") long id,@Param("kbId") long kbId);
}
