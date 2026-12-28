package com.demo.aiknowledge.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;
import java.time.LocalDateTime;

@Data
@TableName("qa_log")
public class QaLog {
    @TableId(type = IdType.AUTO)
    private Long id;
    private Long userId;
    /** Exact assistant message association; null for legacy or standalone logs. */
    private Long messageId;
    private String question;
    private String answer;
    @com.baomidou.mybatisplus.annotation.TableField(updateStrategy = com.baomidou.mybatisplus.annotation.FieldStrategy.NEVER)
    private Boolean privateContext;
    private String feedbackType; // 反馈类型（like/dislike）
    private LocalDateTime feedbackTime; // 反馈时间
    private LocalDateTime createTime;
}
