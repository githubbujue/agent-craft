package com.demo.aiknowledge.controller;
import com.demo.aiknowledge.common.*;
import com.demo.aiknowledge.entity.KnowledgeDoc;
import com.demo.aiknowledge.service.KnowledgeService;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.http.ResponseEntity;
import org.springframework.core.io.Resource;
import java.util.List;
@RestController @RequestMapping("/api/knowledge") @RequiredArgsConstructor
public class KnowledgeController {
    private final KnowledgeService knowledgeService;
    @PostMapping("/upload") public Result<KnowledgeDoc> upload(@RequestParam("file") MultipartFile file,@RequestParam(required=false) Long categoryId,@RequestParam(defaultValue="1") Long kbId){return Result.success(knowledgeService.uploadDoc(file,categoryId,kbId,SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin()));}
    @GetMapping("/list") public Result<List<KnowledgeDoc>> list(@RequestParam(required=false) Long categoryId,@RequestParam(defaultValue="1") Long kbId){return Result.success(knowledgeService.listDocs(categoryId,kbId,SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin()));}
    @PostMapping("/{id}/retry-parse") public Result<Void> retry(@PathVariable Long id){knowledgeService.retryParse(id,SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin());return Result.success(null);}
    @DeleteMapping("/{id}") public Result<String> delete(@PathVariable Long id){knowledgeService.deleteDoc(id,SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin());return Result.success("Deleted successfully");}
    @GetMapping("/view/{id}") public Result<KnowledgeDoc> view(@PathVariable Long id){return Result.success(knowledgeService.viewDoc(id,SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin()));}
    @GetMapping("/download/{id}") public ResponseEntity<Resource> download(@PathVariable Long id){return knowledgeService.download(id,SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin());}
}
