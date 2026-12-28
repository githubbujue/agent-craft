package com.demo.aiknowledge.controller.admin;

import com.demo.aiknowledge.common.Result;
import com.demo.aiknowledge.dto.GovernanceDtos.*;
import com.demo.aiknowledge.service.GovernanceService;
import lombok.RequiredArgsConstructor;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/admin/governance")
@RequiredArgsConstructor
public class GovernanceController {
    private final GovernanceService service;

    private static <T> ResponseEntity<Result<T>> response(T data) {
        return ResponseEntity.ok().header("Cache-Control","private, no-store")
                .header("X-Content-Type-Options","nosniff").body(Result.success(data));
    }

    @GetMapping("/capability")
    public ResponseEntity<Result<Capability>> capability(){return response(service.capability());}

    @GetMapping("/libraries")
    public ResponseEntity<Result<Page<Library>>> libraries(@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="20") int size){
        return response(service.libraries(page,size));
    }
    @GetMapping("/libraries/{kbId}/documents")
    public ResponseEntity<Result<Page<Document>>> documents(@PathVariable long kbId,@RequestParam(defaultValue="1") int page,
                                             @RequestParam(defaultValue="20") int size){
        return response(service.documents(kbId,page,size));
    }
    @GetMapping("/audit")
    public ResponseEntity<Result<Page<Audit>>> audit(@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="20") int size){
        return response(service.audit(page,size));
    }
    @PostMapping("/documents/{id}/preview")
    public ResponseEntity<byte[]> preview(@PathVariable long id,@RequestBody ReasonRequest request){
        return service.original(id,request==null?null:request.reasonCode(),true);
    }
    @PostMapping("/documents/{id}/download")
    public ResponseEntity<byte[]> download(@PathVariable long id,@RequestBody ReasonRequest request){
        return service.original(id,request==null?null:request.reasonCode(),false);
    }
    @PatchMapping("/documents/{id}/rename")
    public ResponseEntity<Result<Document>> rename(@PathVariable long id,@RequestBody RenameRequest request){
        return response(service.rename(id,request==null?null:request.name(),request==null?null:request.reasonCode()));
    }
    @PostMapping("/documents/{id}/archive")
    public ResponseEntity<Result<Document>> archive(@PathVariable long id,@RequestBody ReasonRequest request){
        return response(service.archive(id,request==null?null:request.reasonCode()));
    }
    @PostMapping("/documents/{id}/restore")
    public ResponseEntity<Result<Document>> restore(@PathVariable long id,@RequestBody ReasonRequest request){
        return response(service.restore(id,request==null?null:request.reasonCode()));
    }
    @DeleteMapping("/documents/{id}")
    public ResponseEntity<Result<Void>> delete(@PathVariable long id,@RequestBody DeleteRequest request){
        service.delete(id,request==null?null:request.reasonCode(),request==null?null:request.confirm());
        return response(null);
    }
}
