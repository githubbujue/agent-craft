package com.demo.aiknowledge.service;

import com.demo.aiknowledge.controller.admin.GovernanceController;
import com.demo.aiknowledge.dto.GovernanceDtos.*;
import com.demo.aiknowledge.exception.GlobalExceptionHandler;
import com.demo.aiknowledge.exception.KnowledgeUploadException;
import com.demo.aiknowledge.mapper.AdminMapper;
import com.demo.aiknowledge.mapper.GovernanceMapper;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.http.HttpStatus;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;
import java.nio.file.*;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class GovernanceServiceTest {
    private static final String REASON="SECURITY_REVIEW";
    private static final long ADMIN=42L,DOC=81L,KB=7L,OWNER=42L;
    @TempDir Path root;
    private final AdminMapper admins=mock(AdminMapper.class);
    private final GovernanceMapper mapper=mock(GovernanceMapper.class);
    private final GovernanceDeleteBridge bridge=mock(GovernanceDeleteBridge.class);
    private final PlatformTransactionManager tm=mock(PlatformTransactionManager.class);
    private final GovernanceService service=new GovernanceService(admins,mapper,bridge,tm);
    private final List<Audit> records=new ArrayList<>();
    private FileRow file;
    private Path original;
    private MockMvc mvc;

    private void role(String role){SecurityContextHolder.getContext().setAuthentication(new UsernamePasswordAuthenticationToken(
            String.valueOf(ADMIN),"",List.of(new SimpleGrantedAuthority("ROLE_"+role))));}
    @BeforeEach void init() throws Exception {
        role("ADMIN");
        when(tm.getTransaction(any())).thenAnswer(i->new SimpleTransactionStatus());
        when(admins.isSuperAdmin(ADMIN)).thenReturn(true);
        when(admins.lockSuperAdmin(ADMIN)).thenReturn(true);
        when(mapper.appendAudit(any())).thenAnswer(i->{records.add(i.getArgument(0));return 1;});
        Target target=new Target();target.setId(DOC);target.setKbId(KB);target.setOwnerId(OWNER);
        when(mapper.targetDocument(DOC)).thenReturn(target);
        Path dir=Files.createDirectory(root.resolve("private-kb")); // Windows short aliases must resolve safely.
        original=Files.writeString(dir.resolve("fixture_original.txt"),"synthetic original");
        file=new FileRow();file.setId(DOC);file.setKbId(KB);file.setOwnerId(OWNER);file.setVisibility("PERSONAL");
        file.setDocName("original.txt");file.setFilePath(original.toString());file.setStatus("COMPLETED");
        when(mapper.lockDocument(DOC)).thenReturn(file);
        ReflectionTestUtils.setField(service,"uploadDir",root.toString());
        mvc=MockMvcBuilders.standaloneSetup(new GovernanceController(service)).setControllerAdvice(new GlobalExceptionHandler()).build();
    }
    @AfterEach void end(){SecurityContextHolder.clearContext();}
    private void succeeded(String action){
        assertEquals(2,records.size());assertEquals("ATTEMPT",records.get(0).getPhase());
        assertEquals("STARTED",records.get(0).getOutcome());assertEquals("STARTED",records.get(0).getResultCode());
        assertEquals("RESULT",records.get(1).getPhase());assertEquals("SUCCESS",records.get(1).getOutcome());
        assertEquals("OK",records.get(1).getResultCode());assertEquals(action,records.get(0).getAction());
        assertEquals(records.get(0).getRequestId(),records.get(1).getRequestId());
        assertEquals(ADMIN,records.get(1).getActorAdminId());
    }
    @Test void numericUserCollisionCannotReadFlagOrGovernance() throws Exception {
        role("USER");
        assertFalse(service.capability().superAdmin());
        mvc.perform(get("/api/admin/governance/libraries")).andExpect(status().isForbidden());
        verifyNoInteractions(admins,mapper,bridge);assertTrue(records.isEmpty());
    }
    @Test void ordinaryAdminRevocationSameJwtFailsFreshAndAuditsDenied() {
        assertTrue(service.capability().superAdmin());
        when(admins.isSuperAdmin(ADMIN)).thenReturn(false);
        assertFalse(service.capability().superAdmin());
        KnowledgeUploadException e=assertThrows(KnowledgeUploadException.class,()->service.libraries(1,20));
        assertEquals(HttpStatus.FORBIDDEN,e.getStatus());verify(mapper,never()).libraries(anyLong(),anyInt());
        assertEquals("DENIED",records.get(1).getOutcome());assertEquals("NOT_SUPER_ADMIN",records.get(1).getResultCode());
    }
    @Test void revocationBetweenAttemptAndReadDenied() {
        when(admins.lockSuperAdmin(ADMIN)).thenReturn(false);
        assertThrows(KnowledgeUploadException.class,()->service.original(DOC,REASON,true));
        verify(mapper,never()).lockDocument(DOC);assertEquals("DENIED",records.get(1).getOutcome());
    }
    @Test void previewOriginalBodyAndNoStoreAfterAudit() throws Exception {
        mvc.perform(post("/api/admin/governance/documents/"+DOC+"/preview").contentType("application/json")
                .content("{\"reasonCode\":\"SECURITY_REVIEW\"}"))
                .andExpect(status().isOk()).andExpect(content().string("synthetic original"))
                .andExpect(header().string("Cache-Control","private, no-store"))
                .andExpect(header().string("X-Content-Type-Options","nosniff"));
        succeeded("PREVIEW");
        assertEquals(DOC,records.get(0).getTargetDocId());assertEquals(KB,records.get(0).getTargetKbId());
        assertEquals(OWNER,records.get(0).getTargetOwnerId());assertEquals(REASON,records.get(0).getReasonCode());
        var order=inOrder(mapper,admins);
        order.verify(mapper).appendAudit(argThat(x->"ATTEMPT".equals(x.getPhase())));
        order.verify(admins).lockSuperAdmin(ADMIN);
        order.verify(mapper).lockDocument(DOC);
        order.verify(mapper).appendAudit(argThat(x->"RESULT".equals(x.getPhase())));
    }
    @Test void invalidReasonNeverUsedAsAuditContent(){
        assertThrows(KnowledgeUploadException.class,()->service.original(DOC,"free text",true));
        verify(mapper,never()).lockDocument(DOC);
        assertEquals("GOVERNANCE_REVIEW",records.get(0).getReasonCode());
        assertEquals("INVALID_REASON",records.get(1).getResultCode());
    }
    @Test void failedAttemptPreventsAnyFileReadOrMutation(){
        when(mapper.appendAudit(any())).thenThrow(new IllegalStateException("synthetic failure"));
        KnowledgeUploadException e=assertThrows(KnowledgeUploadException.class,()->service.original(DOC,REASON,true));
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE,e.getStatus());verify(mapper,never()).lockDocument(DOC);
        verifyNoInteractions(bridge);
    }
    @Test void failedSuccessAuditWithholdsPreviewBody() throws Exception {
        doAnswer(i->{Audit z=i.getArgument(0);
            if("SUCCESS".equals(z.getOutcome()))throw new IllegalStateException("synthetic audit failure");
            records.add(z);return 1;
        }).when(mapper).appendAudit(any());
        mvc.perform(post("/api/admin/governance/documents/"+DOC+"/preview").contentType("application/json")
                .content("{\"reasonCode\":\"SECURITY_REVIEW\"}"))
                .andExpect(status().isServiceUnavailable())
                .andExpect(content().string(org.hamcrest.Matchers.not(org.hamcrest.Matchers.containsString("synthetic original"))));
        assertEquals("FAILED",records.get(1).getOutcome());assertEquals("AUDIT_FAILED",records.get(1).getResultCode());
    }
    @Test void privateFileNeverPointsOutsideExactPrivateStorage() throws Exception {
        file.setFilePath(Files.writeString(root.resolve("wrong.txt"),"not allowed").toString());
        KnowledgeUploadException e=assertThrows(KnowledgeUploadException.class,()->service.original(DOC,REASON,false));
        assertEquals(HttpStatus.FORBIDDEN,e.getStatus());assertEquals("FILE_UNAVAILABLE",records.get(1).getResultCode());
    }
    @Test void remoteOriginalNeverRedirected(){
        file.setFilePath("https://example.invalid/synthetic.txt");
        assertThrows(KnowledgeUploadException.class,()->service.original(DOC,REASON,false));
        assertEquals("FILE_UNAVAILABLE",records.get(1).getResultCode());
    }
    @Test void unsafePdfSignatureAndDocxPreviewDenied(){
        file.setDocName("original.pdf");
        assertEquals(HttpStatus.UNSUPPORTED_MEDIA_TYPE,assertThrows(KnowledgeUploadException.class,
                ()->service.original(DOC,REASON,true)).getStatus());
        records.clear();file.setDocName("original.docx");
        assertEquals(HttpStatus.UNSUPPORTED_MEDIA_TYPE,assertThrows(KnowledgeUploadException.class,
                ()->service.original(DOC,REASON,true)).getStatus());
        assertEquals("UNSUPPORTED_PREVIEW",records.get(1).getResultCode());
        records.clear();assertNotNull(service.original(DOC,REASON,false).getBody());succeeded("DOWNLOAD");
    }
    @Test void renameOnlyMetadataAndPreservesExtension() throws Exception {
        when(mapper.rename(DOC,KB,"COMPLETED","renamed.txt")).thenReturn(1);
        mvc.perform(patch("/api/admin/governance/documents/"+DOC+"/rename").contentType("application/json")
                .content("{\"name\":\"renamed.txt\",\"reasonCode\":\"SECURITY_REVIEW\"}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.docName").value("renamed.txt"))
                .andExpect(jsonPath("$.data.filePath").doesNotExist());
        succeeded("RENAME");assertTrue(Files.exists(original));
        for(String invalid:List.of("../escape.txt","CON.txt","renamed.pdf"," trailing.txt")){
            records.clear();assertThrows(KnowledgeUploadException.class,()->service.rename(DOC,invalid,REASON));
            assertEquals("INVALID_NAME",records.get(1).getResultCode());
        }
        verify(mapper,times(1)).rename(anyLong(),anyLong(),anyString(),anyString());
    }
    @Test void archiveRestoreFailedAndCompletedExactState(){
        for(String old:List.of("FAILED","COMPLETED")){
            file.setStatus(old);file.setArchiveFromStatus(null);records.clear();
            when(mapper.archive(DOC,KB,old)).thenReturn(1);
            Document archived=service.archive(DOC,REASON);
            assertEquals("ARCHIVED",archived.getStatus());assertEquals(old,archived.getArchiveFromStatus());succeeded("ARCHIVE");
            records.clear();when(mapper.restore(DOC,KB,old)).thenReturn(1);
            Document restored=service.restore(DOC,REASON);
            assertEquals(old,restored.getStatus());assertNull(restored.getArchiveFromStatus());succeeded("RESTORE");
        }
    }
    @Test void busyDocumentCannotArchiveOrDelete(){
        file.setStatus("PROCESSING");
        assertThrows(KnowledgeUploadException.class,()->service.archive(DOC,REASON));
        records.clear();assertThrows(KnowledgeUploadException.class,()->service.delete(DOC,REASON,true));
        verify(mapper,never()).claimDelete(anyLong(),anyLong(),anyString());verifyNoInteractions(bridge);
    }
    @Test void deleteRequiresExplicitConfirmation(){
        assertThrows(KnowledgeUploadException.class,()->service.delete(DOC,REASON,false));
        verify(mapper,never()).claimDelete(anyLong(),anyLong(),anyString());
        assertTrue(Files.exists(original));verifyNoInteractions(bridge);
    }
    @Test void vectorFailureDoesNotDeleteFileOrRestoreCompleted(){
        when(mapper.claimDelete(DOC,KB,"COMPLETED")).thenReturn(1);
        doThrow(new IllegalStateException("synthetic unconfirmed")).when(bridge).delete(eq(ADMIN),eq(DOC),eq(KB),anyString());
        KnowledgeUploadException e=assertThrows(KnowledgeUploadException.class,()->service.delete(DOC,REASON,true));
        assertEquals(HttpStatus.BAD_GATEWAY,e.getStatus());assertEquals("VECTOR_DELETE_FAILED",records.get(1).getResultCode());
        assertTrue(Files.exists(original));verify(mapper,never()).finishDelete(anyLong(),anyLong());
        verify(mapper,never()).restore(anyLong(),anyLong(),anyString());
    }
    @Test void terminalDeleteAuditFailureKeepsOriginalAndNonsearchableClaim() {
        when(mapper.claimDelete(DOC,KB,"COMPLETED")).thenReturn(1);
        doAnswer(i->{file.setStatus("DELETING");return null;}).when(bridge).delete(eq(ADMIN),eq(DOC),eq(KB),anyString());
        doAnswer(i->{Audit z=i.getArgument(0);
            if("SUCCESS".equals(z.getOutcome()))throw new IllegalStateException("synthetic audit failure");
            records.add(z);return 1;
        }).when(mapper).appendAudit(any());
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE,assertThrows(KnowledgeUploadException.class,
                ()->service.delete(DOC,REASON,true)).getStatus());
        assertTrue(Files.exists(original));verify(mapper,never()).finishDelete(anyLong(),anyLong());
        assertEquals("DELETING",file.getStatus());assertEquals("AUDIT_FAILED",records.get(1).getResultCode());
    }
    @Test void successfulDeleteUsesSeparateScopedBridgeThenFinalAudit(){
        when(mapper.claimDelete(DOC,KB,"COMPLETED")).thenReturn(1);
        doAnswer(i->{assertEquals(records.get(0).getRequestId(),i.getArgument(3));file.setStatus("DELETING");return null;})
                .when(bridge).delete(eq(ADMIN),eq(DOC),eq(KB),anyString());
        when(mapper.finishDelete(DOC,KB)).thenReturn(1);
        service.delete(DOC,REASON,true);succeeded("DELETE");assertFalse(Files.exists(original));
        var order=inOrder(mapper,bridge);
        order.verify(mapper).appendAudit(argThat(r->r.getPhase().equals("ATTEMPT")));
        order.verify(mapper).claimDelete(DOC,KB,"COMPLETED");
        order.verify(bridge).delete(eq(ADMIN),eq(DOC),eq(KB),anyString());
        order.verify(mapper).appendAudit(argThat(r->r.getOutcome().equals("SUCCESS")));
        order.verify(mapper).finishDelete(DOC,KB);
    }
}
