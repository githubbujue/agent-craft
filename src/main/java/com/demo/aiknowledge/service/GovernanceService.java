package com.demo.aiknowledge.service;

import com.demo.aiknowledge.common.SecurityUtils;
import com.demo.aiknowledge.dto.GovernanceDtos.*;
import com.demo.aiknowledge.exception.KnowledgeUploadException;
import com.demo.aiknowledge.mapper.AdminMapper;
import com.demo.aiknowledge.mapper.GovernanceMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.*;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;

import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.charset.*;
import java.nio.file.*;
import java.text.Normalizer;
import java.util.*;
import java.util.function.Function;
import java.util.function.Supplier;

/** Super-administrator governance is intentionally separate from ordinary chat/knowledge authorization. */
@Service
public class GovernanceService {
    public enum Reason {GOVERNANCE_REVIEW,OWNER_REQUEST,SUPPORT_REQUEST,SECURITY_REVIEW,CONTENT_GOVERNANCE,LEGAL_COMPLIANCE}
    private enum Action {LIST_LIBRARIES,LIST_DOCUMENTS,AUDIT_LIST,PREVIEW,DOWNLOAD,RENAME,ARCHIVE,RESTORE,DELETE}
    private enum Code {STARTED,OK,NOT_SUPER_ADMIN,TARGET_NOT_FOUND,INVALID_REASON,INVALID_CONFIRMATION,
        INVALID_PAGINATION,BUSY,INVALID_NAME,UNSUPPORTED_PREVIEW,FILE_UNAVAILABLE,FILE_LIMIT,
        VECTOR_DELETE_FAILED,STATE_CONFLICT,INTERNAL_ERROR,AUDIT_FAILED}
    private static final Set<String> MUTABLE=Set.of("COMPLETED","FAILED","ARCHIVED");
    private static final Set<String> ARCHIVABLE=Set.of("COMPLETED","FAILED");
    private static final int MAX_BYTES=50*1024*1024;
    private final AdminMapper admins;
    private final GovernanceMapper mapper;
    private final GovernanceDeleteBridge bridge;
    private final TransactionTemplate tx;
    @Value("${upload.dir:./uploads}") private String uploadDir;

    public GovernanceService(AdminMapper admins,GovernanceMapper mapper,GovernanceDeleteBridge bridge,
                             PlatformTransactionManager manager) {
        this.admins=admins;this.mapper=mapper;this.bridge=bridge;
        this.tx=new TransactionTemplate(manager);
        this.tx.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRES_NEW);
    }

    private static Long actorOrNull(){
        Authentication auth=SecurityContextHolder.getContext().getAuthentication();
        if(auth==null||!auth.isAuthenticated()||!SecurityUtils.isAdmin())return null;
        try{Long id=SecurityUtils.getCurrentUserId();return id>0?id:null;}
        catch(RuntimeException e){return null;}
    }
    private static long actor(){
        Long id=actorOrNull();if(id==null)throw new KnowledgeUploadException(HttpStatus.FORBIDDEN,"Governance unavailable");
        return id;
    }
    public Capability capability(){
        Long id=actorOrNull();
        return new Capability(id!=null&&Boolean.TRUE.equals(admins.isSuperAdmin(id)));
    }

    private record Attempt(String id,long actor,Action action,Reason reason,boolean validReason,
                           boolean initiallyAllowed,Long kbId,Long docId,Long ownerId){}
    private static final class Failure extends RuntimeException {
        final HttpStatus status;final Code code;final String outcome;
        Failure(HttpStatus status,Code code,String outcome){this.status=status;this.code=code;this.outcome=outcome;}
    }
    private static Failure fail(HttpStatus status,Code code){
        return new Failure(status,code,status==HttpStatus.FORBIDDEN?"DENIED":"FAILED");
    }
    private static Failure notAllowed(){return fail(HttpStatus.FORBIDDEN,Code.NOT_SUPER_ADMIN);}
    private static Failure notFound(){return fail(HttpStatus.NOT_FOUND,Code.TARGET_NOT_FOUND);}
    private static Failure conflict(){return fail(HttpStatus.CONFLICT,Code.STATE_CONFLICT);}
    private static Failure busy(){return fail(HttpStatus.CONFLICT,Code.BUSY);}
    private static Failure fileUnavailable(){return fail(HttpStatus.FORBIDDEN,Code.FILE_UNAVAILABLE);}
    private static Failure auditUnavailable(){return fail(HttpStatus.SERVICE_UNAVAILABLE,Code.AUDIT_FAILED);}
    private static KnowledgeUploadException outward(Failure e){
        String msg=switch(e.code){
            case INVALID_REASON -> "A valid governance reason is required";
            case INVALID_CONFIRMATION -> "Explicit deletion confirmation is required";
            case INVALID_PAGINATION -> "Invalid governance pagination";
            case INVALID_NAME -> "Invalid document name or changed extension";
            case UNSUPPORTED_PREVIEW -> "Preview unsupported; download the original instead";
            case FILE_LIMIT -> "Original exceeds the governance file-size limit";
            case BUSY -> "Document is busy or not in an eligible state";
            case STATE_CONFLICT -> "Document state changed; operation stopped";
            case AUDIT_FAILED -> "Governance audit unavailable; operation stopped";
            case VECTOR_DELETE_FAILED -> "Vector deletion not confirmed; document remains nonsearchable";
            case TARGET_NOT_FOUND,NOT_SUPER_ADMIN,FILE_UNAVAILABLE -> "Governance resource unavailable";
            default -> "Governance operation failed";
        };
        return new KnowledgeUploadException(e.status,msg);
    }
    private void append(Attempt a,String phase,String outcome,Code code){
        Audit e=new Audit();
        e.setRequestId(a.id);e.setActorAdminId(a.actor);e.setAction(a.action.name());
        e.setTargetKbId(a.kbId);e.setTargetDocId(a.docId);e.setTargetOwnerId(a.ownerId);
        e.setPhase(phase);e.setOutcome(outcome);e.setReasonCode(a.reason.name());e.setResultCode(code.name());
        try{if(mapper.appendAudit(e)!=1)throw auditUnavailable();}
        catch(Failure f){throw f;}catch(RuntimeException ex){throw auditUnavailable();}
    }
    private Attempt begin(Action action,Long kbId,Long docId,String requestedReason){
        long id=actor();
        Reason reason=Reason.GOVERNANCE_REVIEW;boolean valid=true;
        try{reason=Reason.valueOf(requestedReason);}catch(IllegalArgumentException|NullPointerException e){valid=false;}
        // Only an ADMIN with a current DB capability may resolve target ownership.
        // These pre-audit projections contain identifiers only, not content/path/name.
        boolean allowed=Boolean.TRUE.equals(admins.isSuperAdmin(id));
        Target target=null;
        if(allowed){
            if(docId!=null&&docId>0)target=mapper.targetDocument(docId);
            else if(kbId!=null&&kbId>0)target=mapper.targetLibrary(kbId);
        }
        Attempt a=new Attempt(UUID.randomUUID().toString(),id,action,reason,valid,allowed,
                target==null?kbId:target.getKbId(),docId,target==null?null:target.getOwnerId());
        try{tx.executeWithoutResult(s->append(a,"ATTEMPT","STARTED",Code.STARTED));}
        catch(RuntimeException e){throw outward(auditUnavailable());}
        return a;
    }
    private void authorize(Attempt a){
        // Acquire the current admin-row lock before any sensitive DB/file operation.
        if(!a.initiallyAllowed||!Boolean.TRUE.equals(admins.lockSuperAdmin(a.actor)))throw notAllowed();
        if(!a.validReason)throw fail(HttpStatus.BAD_REQUEST,Code.INVALID_REASON);
    }
    private void failureTerminal(Attempt a,Failure e){
        try{tx.executeWithoutResult(s->append(a,"RESULT",e.outcome,e.code));}
        catch(RuntimeException unavailable){throw outward(auditUnavailable());}
    }
    private <T> T perform(Action action,Long kbId,Long docId,String reason,Function<Attempt,T> op){
        Attempt a=begin(action,kbId,docId,reason);
        try{return tx.execute(s->{authorize(a);T response=op.apply(a);append(a,"RESULT","SUCCESS",Code.OK);return response;});}
        catch(Failure e){failureTerminal(a,e);throw outward(e);}
        catch(RuntimeException e){Failure f=fail(HttpStatus.INTERNAL_SERVER_ERROR,Code.INTERNAL_ERROR);failureTerminal(a,f);throw outward(f);}
    }
    private static long offset(int page,int size){
        if(page<1||size<1||size>100)throw fail(HttpStatus.BAD_REQUEST,Code.INVALID_PAGINATION);
        return ((long)page-1)*size;
    }
    public Page<Library> libraries(int page,int size){
        return perform(Action.LIST_LIBRARIES,null,null,Reason.GOVERNANCE_REVIEW.name(),a->{
            long o=offset(page,size);return new Page<>(mapper.libraries(o,size),mapper.countLibraries(),page,size);});
    }
    public Page<Document> documents(long kbId,int page,int size){
        return perform(Action.LIST_DOCUMENTS,kbId,null,Reason.GOVERNANCE_REVIEW.name(),a->{
            long o=offset(page,size);if(kbId<=0||mapper.library(kbId)==null)throw notFound();
            return new Page<>(mapper.documents(kbId,o,size),mapper.countDocuments(kbId),page,size);});
    }
    public Page<Audit> audit(int page,int size){
        return perform(Action.AUDIT_LIST,null,null,Reason.GOVERNANCE_REVIEW.name(),a->{
            long o=offset(page,size);return new Page<>(mapper.audit(o,size),mapper.countAudit(),page,size);});
    }
    private FileRow locked(Attempt a){
        if(a.docId==null||a.docId<=0)throw notFound();
        FileRow d=mapper.lockDocument(a.docId);
        if(d==null)throw notFound();
        if(a.kbId==null||!Objects.equals(d.getKbId(),a.kbId)||!Objects.equals(d.getOwnerId(),a.ownerId))throw conflict();
        return d;
    }
    private static void mutable(FileRow d){if(d.getStatus()==null||!MUTABLE.contains(d.getStatus()))throw busy();}
    private static Document safe(FileRow d){
        Document out=new Document();out.setId(d.getId());out.setKbId(d.getKbId());out.setDocName(d.getDocName());
        out.setStatus(d.getStatus());out.setArchiveFromStatus(d.getArchiveFromStatus());out.setCreateTime(d.getCreateTime());
        out.setOwnerId(d.getOwnerId());out.setVisibility(d.getVisibility());return out;
    }

    private static String extension(String name){
        int i=name==null?-1:name.lastIndexOf('.');
        return i>0&&i<name.length()-1?name.substring(i+1).toLowerCase(Locale.ROOT):"";
    }
    private static boolean safeName(String name){
        if(name==null||name.isBlank()||name.length()>255||!name.equals(name.strip())||name.endsWith(".")
                ||name.chars().anyMatch(c->Character.isISOControl(c)||c==92||c==34||"/:<>|?*#%".indexOf(c)>=0))return false;
        // Windows aliases (including extension variants) and dot-segments are not acceptable metadata names.
        String stem=name.indexOf('.')>=0?name.substring(0,name.indexOf('.')):name;
        return !stem.equals(".")&&!stem.isBlank()&&!stem.matches("(?i)CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]")&&!extension(name).isEmpty();
    }
    private static String renameName(String requested,String old){
        if(requested==null)throw fail(HttpStatus.BAD_REQUEST,Code.INVALID_NAME);
        String name=Normalizer.normalize(requested,Normalizer.Form.NFC);
        if(!safeName(name)||!extension(name).equals(extension(old)))throw fail(HttpStatus.BAD_REQUEST,Code.INVALID_NAME);
        return name;
    }
    public Document rename(long id,String name,String reason){
        return perform(Action.RENAME,null,id,reason,a->{
            FileRow d=locked(a);mutable(d);String next=renameName(name,d.getDocName());
            if(!next.equals(d.getDocName())){
                if(mapper.rename(id,d.getKbId(),d.getStatus(),next)!=1)throw conflict();
                d.setDocName(next);
            }
            return safe(d);});
    }
    public Document archive(long id,String reason){
        return perform(Action.ARCHIVE,null,id,reason,a->{
            FileRow d=locked(a);
            if(d.getStatus()==null||!ARCHIVABLE.contains(d.getStatus())||d.getArchiveFromStatus()!=null)throw busy();
            String old=d.getStatus();if(mapper.archive(id,d.getKbId(),old)!=1)throw conflict();
            d.setStatus("ARCHIVED");d.setArchiveFromStatus(old);return safe(d);});
    }
    public Document restore(long id,String reason){
        return perform(Action.RESTORE,null,id,reason,a->{
            FileRow d=locked(a);String old=d.getArchiveFromStatus();
            if(!"ARCHIVED".equals(d.getStatus())||old==null||!ARCHIVABLE.contains(old))throw busy();
            if(mapper.restore(id,d.getKbId(),old)!=1)throw conflict();
            d.setStatus(old);d.setArchiveFromStatus(null);return safe(d);});
    }

    private Path localPath(FileRow d){
        String raw=d.getFilePath();
        if(raw==null||raw.isBlank()||raw.startsWith("\\")||raw.startsWith("//")
                ||raw.matches("(?is)^[a-z][a-z0-9+.-]*://.*"))throw fileUnavailable();
        try{
            Path configured=Path.of(uploadDir).toAbsolutePath().normalize();
            Path root=configured.toRealPath();
            if(!configured.toRealPath(LinkOption.NOFOLLOW_LINKS).equals(root))throw fileUnavailable();
            if(root.toString().startsWith("\\")||root.toString().startsWith("//"))throw fileUnavailable();
            Path original=Path.of(raw);
            for(Path component:original)if("..".equals(component.toString()))throw fileUnavailable();
            Path input=original.toAbsolutePath().normalize();
            Path file=input.toRealPath();
            // NOFOLLOW resolves ordinary Windows long/short spelling aliases without
            // following symlinks/junction redirections. Compare both resolutions.
            if(!file.equals(input.toRealPath(LinkOption.NOFOLLOW_LINKS))
                    ||!Files.isRegularFile(file,LinkOption.NOFOLLOW_LINKS)||!file.startsWith(root))throw fileUnavailable();
            Path privateRoot=root.resolve("private-kb");
            if("PERSONAL".equals(d.getVisibility())){
                if(!privateRoot.equals(file.getParent()))throw fileUnavailable();
            }else if(!"SHARED".equals(d.getVisibility())||file.startsWith(privateRoot))throw fileUnavailable();
            return file;
        }catch(IOException|InvalidPathException|SecurityException e){throw fileUnavailable();}
    }
    private static byte[] boundedRead(Path p){
        try{
            if(Files.size(p)>MAX_BYTES)throw fail(HttpStatus.PAYLOAD_TOO_LARGE,Code.FILE_LIMIT);
            try(InputStream input=Files.newInputStream(p,StandardOpenOption.READ,LinkOption.NOFOLLOW_LINKS)){
                byte[] b=input.readNBytes(MAX_BYTES+1);
                if(b.length>MAX_BYTES)throw fail(HttpStatus.PAYLOAD_TOO_LARGE,Code.FILE_LIMIT);
                return b;
            }
        }catch(IOException e){throw fileUnavailable();}
    }
    private static boolean start(byte[] b,int...sig){
        if(b.length<sig.length)return false;
        for(int i=0;i<sig.length;i++)if((b[i]&255)!=sig[i])return false;
        return true;
    }
    private static MediaType previewType(String name,byte[] bytes){
        return switch(extension(name)){
            case "pdf" -> {if(!start(bytes,37,80,68,70,45))throw fail(HttpStatus.UNSUPPORTED_MEDIA_TYPE,Code.UNSUPPORTED_PREVIEW);yield MediaType.APPLICATION_PDF;}
            case "png" -> {if(!start(bytes,137,80,78,71,13,10,26,10))throw fail(HttpStatus.UNSUPPORTED_MEDIA_TYPE,Code.UNSUPPORTED_PREVIEW);yield MediaType.IMAGE_PNG;}
            case "jpg","jpeg" -> {if(!start(bytes,255,216,255))throw fail(HttpStatus.UNSUPPORTED_MEDIA_TYPE,Code.UNSUPPORTED_PREVIEW);yield MediaType.IMAGE_JPEG;}
            case "txt","md","csv" -> {
                try{
                    var text=StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                            .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(bytes));
                    for(int i=0;i<text.length();i++){
                        char c=text.charAt(i);if(Character.isISOControl(c)&&c!='\r'&&c!='\n'&&c!='\t')
                            throw fail(HttpStatus.UNSUPPORTED_MEDIA_TYPE,Code.UNSUPPORTED_PREVIEW);
                    }
                }catch(CharacterCodingException e){throw fail(HttpStatus.UNSUPPORTED_MEDIA_TYPE,Code.UNSUPPORTED_PREVIEW);}
                yield new MediaType("text","plain",StandardCharsets.UTF_8);
            }
            default -> throw fail(HttpStatus.UNSUPPORTED_MEDIA_TYPE,Code.UNSUPPORTED_PREVIEW);
        };
    }
    public ResponseEntity<byte[]> original(long id,String reason,boolean preview){
        return perform(preview?Action.PREVIEW:Action.DOWNLOAD,null,id,reason,a->{
            FileRow d=locked(a);mutable(d);
            if(preview&&!Set.of("pdf","png","jpg","jpeg","txt","md","csv").contains(extension(d.getDocName())))
                throw fail(HttpStatus.UNSUPPORTED_MEDIA_TYPE,Code.UNSUPPORTED_PREVIEW);
            byte[] bytes=boundedRead(localPath(d)); // fully materialized before committed audit SUCCESS
            MediaType type=preview?previewType(d.getDocName(),bytes):MediaType.APPLICATION_OCTET_STREAM;
            String filename=safeName(d.getDocName())?d.getDocName():"document";
            ContentDisposition cd=(preview?ContentDisposition.inline():ContentDisposition.attachment())
                    .filename(filename,StandardCharsets.UTF_8).build();
            return ResponseEntity.ok().contentType(type).contentLength(bytes.length)
                    .header(HttpHeaders.CONTENT_DISPOSITION,cd.toString())
                    .header(HttpHeaders.CACHE_CONTROL,"private, no-store")
                    .header("Pragma","no-cache").header("X-Content-Type-Options","nosniff")
                    .header("Content-Security-Policy","sandbox; default-src 'none'").body(bytes);
        });
    }

    public void delete(long id,String reason,Boolean confirm){
        Attempt a=begin(Action.DELETE,null,id,reason);
        try{
            // Claim and commit DELETING before remote vector deletion. No DB transaction spans HTTP.
            FileRow claimed=tx.execute(s->{
                authorize(a);if(!Boolean.TRUE.equals(confirm))throw fail(HttpStatus.BAD_REQUEST,Code.INVALID_CONFIRMATION);
                FileRow d=locked(a);mutable(d);localPath(d); // no external or unverified target may be claimed
                if(mapper.claimDelete(id,d.getKbId(),d.getStatus())!=1)throw conflict();
                return d;
            });
            try{bridge.delete(a.actor,id,claimed.getKbId(),a.id);}
            catch(RuntimeException e){throw fail(HttpStatus.BAD_GATEWAY,Code.VECTOR_DELETE_FAILED);}
            tx.executeWithoutResult(s->{
                authorize(a);FileRow current=locked(a);
                if(!"DELETING".equals(current.getStatus())||!Objects.equals(current.getFilePath(),claimed.getFilePath()))throw conflict();
                if(mapper.remainingChunks(id)!=0)throw fail(HttpStatus.BAD_GATEWAY,Code.VECTOR_DELETE_FAILED);
                Path original=localPath(current);
                // Insert the terminal result before the irreversible filesystem operation.
                // This insert and the scoped DB cleanup commit together. Audit insertion
                // failure therefore preserves the original even if vectors were removed.
                append(a,"RESULT","SUCCESS",Code.OK);
                // File deletion cannot itself roll back: a later failure leaves the
                // already-committed DELETING row nonsearchable for manual reconciliation.
                try{Files.delete(original);}catch(IOException e){throw fileUnavailable();}
                mapper.deleteSummary(id);mapper.deleteViewLog(id);
                if(mapper.finishDelete(id,current.getKbId())!=1)throw conflict();
            });
        }catch(Failure e){failureTerminal(a,e);throw outward(e);}
        catch(RuntimeException e){Failure f=fail(HttpStatus.INTERNAL_SERVER_ERROR,Code.INTERNAL_ERROR);failureTerminal(a,f);throw outward(f);}
    }
}
