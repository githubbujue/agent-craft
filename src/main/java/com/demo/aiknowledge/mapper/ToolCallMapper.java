package com.demo.aiknowledge.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.demo.aiknowledge.entity.ToolCall;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Select;

import java.util.List;

@Mapper
public interface ToolCallMapper extends BaseMapper<ToolCall> {

    @Select("SELECT * FROM tool_call WHERE run_id = #{runId} AND run_id IN (" + com.demo.aiknowledge.common.AdminPrivacy.VISIBLE_RUN_IDS + ") ORDER BY timestamp ASC")
    List<ToolCall> selectByRunId(String runId);

    @Select("SELECT * FROM tool_call WHERE status = 'failed' AND run_id IN (" + com.demo.aiknowledge.common.AdminPrivacy.VISIBLE_RUN_IDS + ") ORDER BY timestamp DESC LIMIT #{limit}")
    List<ToolCall> selectFailedToolCalls(int limit);
}
