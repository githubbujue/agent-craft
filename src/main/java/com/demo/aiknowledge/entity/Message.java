package com.demo.aiknowledge.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.Data;
import java.time.LocalDateTime;

@Data
@TableName("message")
public class Message {
    @TableId(type = IdType.AUTO)
    private Long id;
    private Long conversationId;
    private String role; // user or assistant
    private String content;
    @com.baomidou.mybatisplus.annotation.TableField(exist = false)
    @com.fasterxml.jackson.annotation.JsonIgnore
    private Boolean privateContext;
    private String sources; // JSON string
    private String taskType; // 任务类型（chitchat/knowledge_qa/admin_copilot/knowledge_inspection）
    private Double importanceScore; // 消息重要性评分（0-1）
    private String feedbackType; // 反馈类型（like/dislike）
    private LocalDateTime feedbackTime; // 反馈时间
    private LocalDateTime createTime;

    /** Exact decimal id for browser feedback, including values beyond JS safe integer range. */
    @JsonProperty(access = JsonProperty.Access.READ_ONLY)
    public String getPersistedMessageId() {
        return id == null ? null : id.toString();
    }
}