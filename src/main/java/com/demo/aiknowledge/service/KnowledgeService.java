package com.demo.aiknowledge.service;
import com.demo.aiknowledge.common.SecurityUtils;
import com.demo.aiknowledge.entity.KnowledgeDoc;
import org.springframework.web.multipart.MultipartFile;
import java.util.List;
public interface KnowledgeService {
    KnowledgeDoc uploadDoc(MultipartFile file,Long categoryId,Long kbId,Long actorId,boolean admin);
    List<KnowledgeDoc> listDocs(Long categoryId,Long kbId,Long actorId,boolean admin);
    void deleteDoc(Long docId,Long actorId,boolean admin);
    KnowledgeDoc viewDoc(Long docId,Long actorId,boolean admin);
    KnowledgeDoc requireDocument(Long docId,Long actorId,boolean admin);
    void retryParse(Long docId,Long actorId,boolean admin);
    org.springframework.http.ResponseEntity<org.springframework.core.io.Resource> download(Long docId,Long actorId,boolean admin);
    default KnowledgeDoc uploadDoc(MultipartFile file,Long categoryId){KnowledgeUploadPolicy.validate(file);return uploadDoc(file,categoryId,1L,SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin());}
    default KnowledgeDoc saveDoc(MultipartFile file,Long categoryId){return uploadDoc(file,categoryId);}
    default List<KnowledgeDoc> listDocs(Long categoryId){return listDocs(categoryId,1L,SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin());}
    default void deleteDoc(Long id){deleteDoc(id,SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin());}
    default KnowledgeDoc viewDoc(Long id,Long ignored){return viewDoc(id,SecurityUtils.getCurrentUserId(),SecurityUtils.isAdmin());}
}
