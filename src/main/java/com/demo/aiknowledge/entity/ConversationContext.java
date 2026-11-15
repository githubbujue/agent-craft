package com.demo.aiknowledge.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 对话上下文实体
 * 用于管理对话的短期记忆和长期记忆
 */
@Data
@TableName("conversation_context")
public class ConversationContext {

    @TableId(type = IdType.AUTO)
    private Long id;

    /**
     * 对话ID
     */
    private Long conversationId;

    /**
     * 用户ID
     */
    private Long userId;

    /**
     * 对话摘要（长期记忆）
     * 存储对话的核心内容和关键信息
     */
    private String summary;

    /**
     * 摘要向量（{@link com.demo.aiknowledge.util.VectorMath#toJson} 序列化的数组，1536 维）。
     *
     * <p>写入时机：摘要生成成功后（{@code runSummaryTask} / {@code saveLongTermMemory}）；
     * 向量生成失败时显式写 NULL —— 不允许"旧向量 + 新摘要"的错配留在库里，
     * 那种错配不会报错，只会让召回命中已经过时的历史会话。
     *
     * <p>读取时机：跨会话召回（{@code recallByVector}）优先用余弦相似度排序；
     * 候选缺向量时批量补齐并回写（存量数据靠这一步自动收敛）；
     * 向量不可用或全部低于阈值时，回退到 {@code util/TextSimilarity} 的 2-gram 匹配。
     */
    private String embedding;

    /**
     * 摘要覆盖到的最后一条消息ID（游标）
     * 用于增量摘要：只处理 id 大于该值的消息
     */
    private Long summaryMsgId;

    /**
     * 摘要版本号，每次重新生成 +1
     */
    private Integer summaryVersion;

    /**
     * 摘要状态：none / generating / ready / failed
     */
    private String summaryStatus;

    /**
     * 摘要最后生成时间
     */
    private LocalDateTime summaryUpdateTime;

    /**
     * 上下文窗口大小
     */
    private Integer windowSize;

    /**
     * 重要性评分
     * 用于决定哪些对话需要长期保存
     */
    private Double importanceScore;

    /**
     * 最后更新时间
     */
    private LocalDateTime updateTime;

    /**
     * 创建时间
     */
    private LocalDateTime createTime;

    /**
     * 内部类：对话消息
     */
    @Data
    public static class ContextMessage {
        private String role; // user or assistant
        private String content;
        private String sources; // 来源信息，JSON格式
        private LocalDateTime timestamp;
        private Double importance; // 消息重要性评分
    }

    /**
     * 内部类：对话摘要
     */
    @Data
    public static class ConversationSummary {
        private String keyTopics; // 关键话题
        private String keyDecisions; // 关键决策
        private String userPreferences; // 用户偏好
        private String actionItems; // 待办事项
        private LocalDateTime lastUpdated;
    }
}