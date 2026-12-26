package com.demo.aiknowledge.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.demo.aiknowledge.entity.Conversation;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

@Mapper
public interface ConversationMapper extends BaseMapper<Conversation> {
    @Select("SELECT id, user_id, title, is_pinned, create_time FROM conversation WHERE id = #{id} FOR UPDATE")
    Conversation lockById(@Param("id") Long id);
}
