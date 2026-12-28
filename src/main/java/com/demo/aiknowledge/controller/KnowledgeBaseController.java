package com.demo.aiknowledge.controller;
import com.demo.aiknowledge.common.*;
import com.demo.aiknowledge.entity.KnowledgeBase;
import com.demo.aiknowledge.service.KnowledgeBaseService;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.*;
import java.util.List;
@RestController @RequestMapping("/api/knowledge/bases") @RequiredArgsConstructor
public class KnowledgeBaseController {
    private final KnowledgeBaseService service;
    public record CreateRequest(String name,String description,String visibility){}
    public record UpdateRequest(String name,String description){}
    @GetMapping public Result<List<KnowledgeBase>> list(){return Result.success(service.list(SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin()));}
    @PostMapping public Result<KnowledgeBase> create(@RequestBody CreateRequest r){return Result.success(service.create(r.name(),r.description(),r.visibility(),SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin()));}
    @PutMapping("/{kbId}") public Result<KnowledgeBase> update(@PathVariable Long kbId,@RequestBody UpdateRequest r){return Result.success(service.update(kbId,r.name(),r.description(),SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin()));}
}
