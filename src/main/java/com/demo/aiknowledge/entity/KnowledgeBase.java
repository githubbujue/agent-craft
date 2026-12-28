package com.demo.aiknowledge.entity;
import com.baomidou.mybatisplus.annotation.*;
import lombok.Data;
import java.time.LocalDateTime;
@Data @TableName("knowledge_base")
public class KnowledgeBase {
    @TableId(type=IdType.AUTO) private Long id;
    private String name;
    private String description;
    private String visibility;
    private Long ownerId;
    private String status;
    private LocalDateTime createTime;
    private LocalDateTime updateTime;
}
