package com.demo.aiknowledge.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.demo.aiknowledge.entity.ConversationContext;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import java.util.List;

@Mapper
public interface ConversationContextMapper extends BaseMapper<ConversationContext> {
    // Active parent ownership is authoritative, not a potentially orphaned/stale context.user_id.
    @Select("""
            <script>
            SELECT cc.* FROM conversation_context cc
            INNER JOIN conversation c ON c.id = cc.conversation_id
            WHERE c.user_id = #{userId} AND cc.user_id = #{userId}
              AND c.private_context = FALSE
              AND cc.summary IS NOT NULL
            <if test="excludeId != null">
              AND cc.conversation_id != #{excludeId}
            </if>
            ORDER BY cc.importance_score DESC, cc.update_time DESC
            LIMIT #{limit}
            </script>
            """)
    List<ConversationContext> selectActiveRecallCandidates(@Param("userId") Long userId,
                    @Param("excludeId") Long excludeId, @Param("limit") int limit);
}