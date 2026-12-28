package com.demo.aiknowledge.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.demo.aiknowledge.entity.Conversation;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

@Mapper
public interface ConversationMapper extends BaseMapper<Conversation> {
    @Select("SELECT id, user_id, title, is_pinned, private_context, create_time FROM conversation WHERE id = #{id} FOR UPDATE")
    Conversation lockById(@Param("id") Long id);

    @org.apache.ibatis.annotations.Update("UPDATE qa_log q JOIN message m ON q.message_id=m.id " +
            "SET q.private_context=TRUE WHERE m.conversation_id=#{id} AND q.user_id=#{owner}")
    int markExistingQaPrivate(@Param("id") Long id, @Param("owner") Long owner);

    @org.apache.ibatis.annotations.Update("UPDATE agent_run SET private_context=TRUE " +
            "WHERE conversation_id=#{id} AND user_id=#{owner}")
    int markExistingRunsPrivate(@Param("id") String id, @Param("owner") String owner);
}
