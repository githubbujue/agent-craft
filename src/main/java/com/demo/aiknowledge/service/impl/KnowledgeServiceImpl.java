package com.demo.aiknowledge.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.demo.aiknowledge.entity.DocViewLog;
import com.demo.aiknowledge.entity.KnowledgeDoc;
import com.demo.aiknowledge.mapper.DocViewLogMapper;
import com.demo.aiknowledge.mapper.KnowledgeDocMapper;
import com.demo.aiknowledge.service.AiService;
import com.demo.aiknowledge.service.KnowledgeService;
import com.demo.aiknowledge.service.KnowledgeBaseService;
import com.demo.aiknowledge.entity.KnowledgeBase;
import com.demo.aiknowledge.exception.KnowledgeUploadException;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import org.springframework.http.*;
import org.springframework.core.io.*;
import java.nio.file.*;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import com.demo.aiknowledge.service.KnowledgeUploadPolicy;
import com.qiniu.common.QiniuException;
import com.qiniu.http.Response;
import com.qiniu.storage.Configuration;
import com.qiniu.storage.Region;
import com.qiniu.storage.UploadManager;
import com.qiniu.storage.BucketManager;
import com.qiniu.util.Auth;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.time.LocalDateTime;
import java.util.List;
import java.util.UUID;

@Service
@Slf4j
@RequiredArgsConstructor
public class KnowledgeServiceImpl implements KnowledgeService {

    private final KnowledgeDocMapper knowledgeDocMapper;
    private final DocViewLogMapper docViewLogMapper;
    private final AiService aiService;
    private final KnowledgeBaseService bases;

    // Qiniu Cloud Kodo 配置
    @Value("${qiniu.accessKey:}")
    private String qiniuAccessKey;
    @Value("${qiniu.secretKey:}")
    private String qiniuSecretKey;
    @Value("${qiniu.bucket:}")
    private String qiniuBucket;
    @Value("${qiniu.domain:}")
    private String qiniuDomain;

    // 本地存储路径（未配置七牛云时使用）
    @Value("${upload.dir:./uploads}")
    private String uploadDir;

    @Override
    public KnowledgeDoc uploadDoc(MultipartFile file, Long categoryId, Long kbId, Long actorId, boolean admin) {
        String fileName = KnowledgeUploadPolicy.validate(file);
        KnowledgeBase kb=bases.requireWrite(kbId,actorId,admin);
        boolean personal="PERSONAL".equals(kb.getVisibility());
        String uuid = UUID.randomUUID().toString();
        String savedFileName = uuid + "_" + fileName;
        String filePath;
        Path localSaved = null;

        // 判断是否配置了 Qiniu，如果配置了则上传到 Qiniu，否则保存到本地
        if (!personal && qiniuAccessKey != null && !qiniuAccessKey.isEmpty()) {
            try {
                uploadToQiniu("documents/" + savedFileName, file.getInputStream());
                // Qiniu 文件路径 (URL)
                // 确保 domain 结尾没有 /
                String domain = qiniuDomain.endsWith("/") ? qiniuDomain.substring(0, qiniuDomain.length() - 1) : qiniuDomain;
                // 强制添加协议头，如果未配置
                if (!domain.startsWith("http://") && !domain.startsWith("https://")) {
                    domain = "http://" + domain;
                }
                filePath = domain + "/documents/" + savedFileName;
            } catch (IOException e) {
                log.error("Qiniu upload failed", e);
                throw new RuntimeException("Qiniu upload failed");
            }
        } else {
            // 保存到本地
            try {
                // Servlet transferTo resolves relative paths under its multipart temp directory.
                // Resolve the configured upload root first, for both shared and personal files.
                Path configuredRoot = Paths.get(uploadDir).toAbsolutePath().normalize();
                Files.createDirectories(configuredRoot);
                Path root = configuredRoot.toRealPath();
                Path expectedDir = personal ? root.resolve("private-kb") : root;
                Files.createDirectories(expectedDir);
                Path dir = expectedDir.toRealPath();
                if (!dir.equals(expectedDir) || !dir.startsWith(root)) {
                    throw new IOException("Upload directory outside configured root");
                }
                Path candidate = dir.resolve(savedFileName).normalize();
                if (!candidate.getParent().equals(dir) || Files.exists(candidate)) {
                    throw new IOException("Invalid upload destination");
                }
                localSaved = candidate;
                file.transferTo(candidate.toFile());
                filePath = candidate.toString();
            } catch (IOException e) {
                cleanupNewUpload(localSaved);
                log.error("Local file save failed", e);
                throw new RuntimeException("Local file save failed");
            }
        }

        // 2. 记录到数据库
        KnowledgeDoc doc = new KnowledgeDoc();
        doc.setDocName(fileName);
        doc.setFilePath(filePath);
        doc.setCategoryId(categoryId);
        doc.setKbId(kbId);
        doc.setStatus("PENDING");
        doc.setCreateTime(LocalDateTime.now());
        try { knowledgeDocMapper.insert(doc); }
        catch (RuntimeException e) { cleanupNewUpload(localSaved); throw e; }

        // 3. 异步调用 AI 服务解析文档
        aiService.parseDocument(filePath,doc.getId(),kbId,actorId,admin);

        return visible(doc,personal);
    }

    private void cleanupNewUpload(Path path) {
        if (path != null) {
            try { Files.deleteIfExists(path); }
            catch (IOException e) { log.warn("New upload cleanup failed: {}", e.getClass().getSimpleName()); }
        }
    }

    private void uploadToQiniu(String objectName, InputStream inputStream) {
        // 构造一个带指定 Region 对象的配置类
        Configuration cfg = new Configuration(Region.autoRegion());
        UploadManager uploadManager = new UploadManager(cfg);
        Auth auth = Auth.create(qiniuAccessKey, qiniuSecretKey);
        String upToken = auth.uploadToken(qiniuBucket);

        try {
            Response response = uploadManager.put(inputStream, objectName, upToken, null, null);
            // 解析上传成功的结果
            // DefaultPutRet putRet = new Gson().fromJson(response.bodyString(), DefaultPutRet.class);
            log.info("Qiniu upload success: {}", response.bodyString());
        } catch (QiniuException ex) {
            log.error("Qiniu upload failed", ex);
            if (ex.response != null) {
                log.error("Qiniu error response: {}", ex.response.toString());
            }
            throw new RuntimeException("Qiniu upload failed");
        }
    }

    private KnowledgeDoc visible(KnowledgeDoc doc,boolean personal){
        if(personal){doc.setFilePath(null);if(doc.getErrorMessage()!=null)doc.setErrorMessage("Document processing failed");}
        return doc;
    }
    private KnowledgeUploadException denied(){return new KnowledgeUploadException(HttpStatus.FORBIDDEN,"Document unavailable");}
    @Override public KnowledgeDoc requireDocument(Long id,Long actorId,boolean admin){
        if(id==null||id<=0)throw denied();KnowledgeDoc doc=knowledgeDocMapper.selectById(id);
        if(doc==null)throw denied();bases.requireRead(doc.getKbId(),actorId,admin);return doc;
    }
    @Override public List<KnowledgeDoc> listDocs(Long categoryId,Long kbId,Long actorId,boolean admin){
        KnowledgeBase kb=bases.requireRead(kbId,actorId,admin);
        LambdaQueryWrapper<KnowledgeDoc> q=new LambdaQueryWrapper<KnowledgeDoc>().eq(KnowledgeDoc::getKbId,kbId);
        if(categoryId!=null)q.eq(KnowledgeDoc::getCategoryId,categoryId);
        List<KnowledgeDoc> docs=knowledgeDocMapper.selectList(q.orderByDesc(KnowledgeDoc::getCreateTime));
        return docs.stream().map(d->visible(d,"PERSONAL".equals(kb.getVisibility()))).toList();
    }
    @Override public void retryParse(Long id,Long actorId,boolean admin){
        KnowledgeDoc doc=requireDocument(id,actorId,admin);bases.requireWrite(doc.getKbId(),actorId,admin);
        int changed=knowledgeDocMapper.update(null,new LambdaUpdateWrapper<KnowledgeDoc>().eq(KnowledgeDoc::getId,id).eq(KnowledgeDoc::getKbId,doc.getKbId()).eq(KnowledgeDoc::getStatus,"FAILED").set(KnowledgeDoc::getStatus,"PENDING"));
        if(changed!=1)throw new KnowledgeUploadException(HttpStatus.CONFLICT,"Document is not retryable");
        aiService.parseDocument(doc.getFilePath(),id,doc.getKbId(),actorId,admin);
    }
    @Override public void deleteDoc(Long id,Long actorId,boolean admin){
        KnowledgeDoc doc=requireDocument(id,actorId,admin);KnowledgeBase kb=bases.requireWrite(doc.getKbId(),actorId,admin);
        String original=doc.getStatus();
        if(!java.util.Set.of("COMPLETED","FAILED").contains(original))throw new KnowledgeUploadException(HttpStatus.CONFLICT,"Document is busy");
        int changed=knowledgeDocMapper.update(null,new LambdaUpdateWrapper<KnowledgeDoc>().eq(KnowledgeDoc::getId,id).eq(KnowledgeDoc::getKbId,doc.getKbId()).eq(KnowledgeDoc::getStatus,original).set(KnowledgeDoc::getStatus,"DELETING"));
        if(changed!=1)throw new KnowledgeUploadException(HttpStatus.CONFLICT,"Document is busy");
        try{aiService.deleteDoc(id,doc.getKbId(),actorId,admin);}catch(Exception e){
            knowledgeDocMapper.update(null,new LambdaUpdateWrapper<KnowledgeDoc>().eq(KnowledgeDoc::getId,id).eq(KnowledgeDoc::getStatus,"DELETING").set(KnowledgeDoc::getStatus,original));
            throw new KnowledgeUploadException(HttpStatus.BAD_GATEWAY,"Vector deletion failed; document retained");
        }
        // Delete local file only within the approved upload root. Legacy public shared objects are separate.
        try{
            if(doc.getFilePath()!=null&&doc.getFilePath().startsWith("http")&&"SHARED".equals(kb.getVisibility())&&qiniuAccessKey!=null&&!qiniuAccessKey.isEmpty()){
                URI u=URI.create(doc.getFilePath());String key=u.getPath();if(key!=null&&key.startsWith("/documents/"))deleteFromQiniu(key.substring(1));
            }else if(doc.getFilePath()!=null){boolean personal="PERSONAL".equals(kb.getVisibility());if(Files.exists(Paths.get(doc.getFilePath())))Files.deleteIfExists(localPath(doc,personal));}
        }catch(Exception e){log.warn("Document file cleanup failed; vector removed, document row retained for retry");knowledgeDocMapper.update(null,new LambdaUpdateWrapper<KnowledgeDoc>().eq(KnowledgeDoc::getId,id).eq(KnowledgeDoc::getStatus,"DELETING").set(KnowledgeDoc::getStatus,"FAILED"));throw new KnowledgeUploadException(HttpStatus.INTERNAL_SERVER_ERROR,"File cleanup failed; document retained");}
        knowledgeDocMapper.deleteById(id);
    }
    private Path localPath(KnowledgeDoc doc,boolean personal) throws IOException{
        Path root=Paths.get(uploadDir,personal?"private-kb":"").toRealPath();Path file=Paths.get(doc.getFilePath()).toRealPath();
        if(!file.startsWith(root)||(!personal&&file.startsWith(root.resolve("private-kb")))||!Files.isRegularFile(file))throw denied();return file;
    }
    @Override public ResponseEntity<Resource> download(Long id,Long actorId,boolean admin){
        KnowledgeDoc doc=requireDocument(id,actorId,admin);KnowledgeBase kb=bases.requireRead(doc.getKbId(),actorId,admin);boolean personal="PERSONAL".equals(kb.getVisibility());
        try{
            if(!personal&&doc.getFilePath()!=null&&doc.getFilePath().startsWith("http")){URI u=URI.create(doc.getFilePath());if(!java.util.Set.of("http","https").contains(u.getScheme()))throw denied();return ResponseEntity.status(HttpStatus.FOUND).location(u).build();}
            Resource resource=new FileSystemResource(localPath(doc,personal));
            return ResponseEntity.ok().header(HttpHeaders.CONTENT_DISPOSITION,ContentDisposition.attachment().filename(doc.getDocName(),StandardCharsets.UTF_8).build().toString()).header(HttpHeaders.CACHE_CONTROL,"private, no-store").contentType(MediaType.APPLICATION_OCTET_STREAM).body(resource);
        }catch(IOException|IllegalArgumentException e){throw denied();}
    }
    private void deleteFromQiniu(String key) {
        Configuration cfg = new Configuration(Region.autoRegion());
        Auth auth = Auth.create(qiniuAccessKey, qiniuSecretKey);
        BucketManager bucketManager = new BucketManager(auth, cfg);
        try {
            bucketManager.delete(qiniuBucket, key);
        } catch (QiniuException ex) {
            log.error("Qiniu delete failed", ex);
            // 如果是 612 (文件不存在)，可以忽略
            if (ex.code() != 612) {
                throw new RuntimeException("Qiniu delete failed");
            }
        }
    }

    @Override public KnowledgeDoc viewDoc(Long id,Long actorId,boolean admin){
        KnowledgeDoc doc=requireDocument(id,actorId,admin);KnowledgeBase kb=bases.requireRead(doc.getKbId(),actorId,admin);
        if(!admin){DocViewLog log=new DocViewLog();log.setDocId(id);log.setUserId(actorId);log.setCreateTime(LocalDateTime.now());docViewLogMapper.insert(log);}
        return visible(doc,"PERSONAL".equals(kb.getVisibility()));
    }
}
