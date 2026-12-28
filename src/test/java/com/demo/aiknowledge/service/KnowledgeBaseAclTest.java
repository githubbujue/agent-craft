package com.demo.aiknowledge.service;
import com.demo.aiknowledge.entity.*;
import com.demo.aiknowledge.exception.KnowledgeUploadException;
import com.demo.aiknowledge.mapper.*;
import com.demo.aiknowledge.service.impl.KnowledgeServiceImpl;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.util.ReflectionTestUtils;
import org.junit.jupiter.api.io.TempDir;
import java.nio.file.Path;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
class KnowledgeBaseAclTest {
    @org.junit.jupiter.api.BeforeAll static void initMapperMetadata(){
        var assistant=new org.apache.ibatis.builder.MapperBuilderAssistant(new com.baomidou.mybatisplus.core.MybatisConfiguration(),"synthetic");
        assistant.setCurrentNamespace("synthetic.knowledge");
        com.baomidou.mybatisplus.core.metadata.TableInfoHelper.initTableInfo(assistant,KnowledgeDoc.class);
        com.baomidou.mybatisplus.core.metadata.TableInfoHelper.initTableInfo(assistant,KnowledgeBase.class);
    }
    KnowledgeBaseMapper mapper=mock(KnowledgeBaseMapper.class);
    KnowledgeBaseService acl=new KnowledgeBaseService(mapper);
    KnowledgeBase kb(long id,String visibility,Long owner,String status){KnowledgeBase k=new KnowledgeBase();k.setId(id);k.setVisibility(visibility);k.setOwnerId(owner);k.setStatus(status);when(mapper.selectById(id)).thenReturn(k);return k;}
    @Test void autoUsesOnlyAuthorizedActiveLibrariesAndOneDefault() {
        KnowledgeBase shared = kb(1,"SHARED",null,"ACTIVE");
        KnowledgeBase a = kb(2,"PERSONAL",7L,"ACTIVE");
        KnowledgeBase b = kb(3,"PERSONAL",8L,"ACTIVE");
        when(mapper.selectList(any())).thenReturn(List.of(shared,a),List.of(shared,b),List.of(shared));
        assertEquals(List.of(1L,2L),acl.authorizeAutoRead(7L,false));
        assertEquals(List.of(1L,3L),acl.authorizeAutoRead(8L,false));
        assertEquals(List.of(1L),acl.authorizeAutoRead(7L,true));
        when(mapper.selectList(any())).thenReturn(List.of(shared,b));
        assertThrows(KnowledgeUploadException.class,()->acl.authorizeAutoRead(7L,false));
    }
    @Test void defaultAndOwnerOnly(){kb(1,"SHARED",null,"ACTIVE");kb(2,"PERSONAL",7L,"ACTIVE");kb(3,"PERSONAL",8L,"ACTIVE");kb(4,"SHARED",null,"ARCHIVED");assertEquals(List.of(1L),acl.authorizeRead(null,7L,false));assertEquals(List.of(2L,1L),acl.authorizeRead(List.of(2L,1L,2L),7L,false));assertTrue(acl.isPersonalScope(List.of(2L)));assertFalse(acl.isPersonalScope(List.of(1L)));assertThrows(KnowledgeUploadException.class,()->acl.authorizeRead(List.of(1L,3L),7L,false));assertThrows(KnowledgeUploadException.class,()->acl.requireRead(4L,7L,false));assertThrows(KnowledgeUploadException.class,()->acl.requireRead(0L,7L,false));assertThrows(KnowledgeUploadException.class,()->acl.authorizeRead(List.of(1L,1L,1L,1L,1L,1L),7L,false));}
    @Test void adminCollisionCannotReadOrWritePersonal(){kb(1,"SHARED",null,"ACTIVE");kb(2,"PERSONAL",7L,"ACTIVE");assertNotNull(acl.requireWrite(1L,7L,true));assertNotNull(acl.requireWrite(2L,7L,false));assertThrows(KnowledgeUploadException.class,()->acl.requireRead(2L,7L,true));assertThrows(KnowledgeUploadException.class,()->acl.requireWrite(2L,7L,true));assertThrows(KnowledgeUploadException.class,()->acl.requireWrite(1L,7L,false));}
    @Test void creationCannotEscalate(){assertThrows(KnowledgeUploadException.class,()->acl.create("bad",null,"SHARED",7L,false));assertThrows(KnowledgeUploadException.class,()->acl.create("bad",null,"PERSONAL",7L,true));assertEquals(7L,acl.create("private",null,"PERSONAL",7L,false).getOwnerId());assertNull(acl.create("shared",null,"SHARED",7L,true).getOwnerId());kb(1,"SHARED",null,"ACTIVE");assertThrows(KnowledgeUploadException.class,()->acl.update(1L,"renamed",null,7L,true));}
    @Test void relativeUploadRootResolvesAbsoluteMultipartDestination(@TempDir Path temp) {
        kb(1,"SHARED",null,"ACTIVE"); KnowledgeDocMapper docs=mock(KnowledgeDocMapper.class);
        DocViewLogMapper logs=mock(DocViewLogMapper.class); AiService ai=mock(AiService.class);
        KnowledgeService service=new KnowledgeServiceImpl(docs,logs,ai,acl);
        String relative=Path.of("").toAbsolutePath().relativize(temp.toAbsolutePath()).toString();
        ReflectionTestUtils.setField(service,"uploadDir",relative);ReflectionTestUtils.setField(service,"qiniuAccessKey","");
        doAnswer(inv->{KnowledgeDoc doc=inv.getArgument(0);doc.setId(12L);return 1;}).when(docs).insert(any(KnowledgeDoc.class));
        MockMultipartFile multipart=new MockMultipartFile("file","fixture.txt","text/plain",new byte[]{1}) {
            @Override public void transferTo(java.io.File dest) throws java.io.IOException {
                assertTrue(dest.isAbsolute(),"Servlet multipart destination must be absolute"); super.transferTo(dest);
            }
        };
        service.uploadDoc(multipart,null,1L,7L,true);
        verify(ai).parseDocument(argThat(path->Path.of(path).isAbsolute()),eq(12L),eq(1L),eq(7L),eq(true));
    }
    @Test void failedDatabaseInsertRemovesOnlyNewLocalUpload(@TempDir Path temp) throws Exception {
        kb(1,"SHARED",null,"ACTIVE"); KnowledgeDocMapper docs=mock(KnowledgeDocMapper.class);
        AiService ai=mock(AiService.class); KnowledgeService service=new KnowledgeServiceImpl(docs,mock(DocViewLogMapper.class),ai,acl);
        ReflectionTestUtils.setField(service,"uploadDir",temp.toString());ReflectionTestUtils.setField(service,"qiniuAccessKey","");
        java.nio.file.Files.writeString(temp.resolve("existing.txt"),"existing fixture");
        when(docs.insert(any(KnowledgeDoc.class))).thenThrow(new IllegalStateException("fixture db unavailable"));
        assertThrows(IllegalStateException.class,()->service.uploadDoc(new MockMultipartFile("file","fixture.txt","text/plain",new byte[]{1}),null,1L,7L,true));
        try(var paths=java.nio.file.Files.list(temp)){assertEquals(List.of("existing.txt"),paths.map(x->x.getFileName().toString()).toList());}
        verifyNoInteractions(ai);
    }
    @Test void deniedDocumentCannotBeViewedOrDownloaded(@TempDir Path temp){kb(2,"PERSONAL",7L,"ACTIVE");KnowledgeDocMapper docs=mock(KnowledgeDocMapper.class);DocViewLogMapper logs=mock(DocViewLogMapper.class);AiService ai=mock(AiService.class);KnowledgeService svc=new KnowledgeServiceImpl(docs,logs,ai,acl);KnowledgeDoc doc=new KnowledgeDoc();doc.setId(11L);doc.setKbId(2L);doc.setFilePath(temp.resolve("fake.txt").toString());when(docs.selectById(11L)).thenReturn(doc);assertThrows(KnowledgeUploadException.class,()->svc.viewDoc(11L,8L,false));assertThrows(KnowledgeUploadException.class,()->svc.download(11L,7L,true));assertThrows(KnowledgeUploadException.class,()->svc.deleteDoc(11L,8L,false));verifyNoInteractions(ai,logs);assertNull(svc.viewDoc(11L,7L,false).getFilePath());}
    @Test void privateUploadAndFailureDeletion(@TempDir Path temp){kb(2,"PERSONAL",7L,"ACTIVE");KnowledgeDocMapper docs=mock(KnowledgeDocMapper.class);DocViewLogMapper logs=mock(DocViewLogMapper.class);AiService ai=mock(AiService.class);KnowledgeServiceImpl svc=new KnowledgeServiceImpl(docs,logs,ai,acl);ReflectionTestUtils.setField(svc,"uploadDir",temp.toString());ReflectionTestUtils.setField(svc,"qiniuAccessKey","synthetic-never-used");doAnswer(inv->{KnowledgeDoc d=inv.getArgument(0);d.setId(11L);return 1;}).when(docs).insert(any(KnowledgeDoc.class));KnowledgeDoc visible=svc.uploadDoc(new MockMultipartFile("file","synthetic.txt","text/plain",new byte[]{1}),null,2L,7L,false);assertNull(visible.getFilePath());verify(ai).parseDocument(argThat(p->p.contains("private-kb")),eq(11L),eq(2L),eq(7L),eq(false));KnowledgeDoc stored=new KnowledgeDoc();stored.setId(11L);stored.setKbId(2L);stored.setStatus("PROCESSING");when(docs.selectById(11L)).thenReturn(stored);assertEquals(HttpStatus.CONFLICT,assertThrows(KnowledgeUploadException.class,()->svc.deleteDoc(11L,7L,false)).getStatus());stored.setStatus("COMPLETED");when(docs.update(isNull(),any())).thenReturn(1);doThrow(new RuntimeException("synthetic")).when(ai).deleteDoc(11L,2L,7L,false);assertEquals(HttpStatus.BAD_GATEWAY,assertThrows(KnowledgeUploadException.class,()->svc.deleteDoc(11L,7L,false)).getStatus());verify(docs,never()).deleteById(11L);}
}
