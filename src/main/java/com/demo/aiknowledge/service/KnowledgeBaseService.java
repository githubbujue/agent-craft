package com.demo.aiknowledge.service;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.demo.aiknowledge.entity.KnowledgeBase;
import com.demo.aiknowledge.mapper.KnowledgeBaseMapper;
import com.demo.aiknowledge.exception.KnowledgeUploadException;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import java.time.LocalDateTime;
import java.util.*;
@Service @RequiredArgsConstructor
public class KnowledgeBaseService {
    public static final long DEFAULT_ID=1L;
    private final KnowledgeBaseMapper mapper;
    private static KnowledgeUploadException forbidden(){return new KnowledgeUploadException(HttpStatus.FORBIDDEN,"Knowledge base unavailable");}
    private static void actor(Long id){if(id==null||id<=0)throw forbidden();}
    public List<Long> authorizeRead(List<Long> kbIds,Long userId,boolean admin){
        actor(userId);
        List<Long> requested=kbIds==null||kbIds.isEmpty()?List.of(DEFAULT_ID):kbIds;
        if(requested.size()>5)throw new KnowledgeUploadException(HttpStatus.BAD_REQUEST,"At most five knowledge bases");
        LinkedHashSet<Long> result=new LinkedHashSet<>();
        for(Long id:requested){requireRead(id,userId,admin);result.add(id);}
        return List.copyOf(result);
    }
    /** Automatic retrieval searches authorized collections, never a model-selected ACL. */
    public List<Long> authorizeAutoRead(Long userId, boolean admin) {
        List<KnowledgeBase> allowed = list(userId, admin);
        if (allowed.size() > 32) throw new KnowledgeUploadException(HttpStatus.BAD_REQUEST,
                "Too many active knowledge bases for automatic retrieval; use advanced selection");
        List<Long> ids = allowed.stream().map(KnowledgeBase::getId).toList();
        if (!ids.contains(DEFAULT_ID)) throw forbidden();
        for (Long id : ids) requireRead(id, userId, admin);
        return List.copyOf(ids);
    }
    public KnowledgeBase requireRead(Long kbId,Long userId,boolean admin){
        actor(userId);if(kbId==null||kbId<=0)throw forbidden();
        KnowledgeBase kb=mapper.selectById(kbId);
        if(kb==null||!"ACTIVE".equals(kb.getStatus()))throw forbidden();
        if(kbId==DEFAULT_ID&&(!"SHARED".equals(kb.getVisibility())||kb.getOwnerId()!=null))throw forbidden();
        if("SHARED".equals(kb.getVisibility())&&kb.getOwnerId()==null)return kb;
        if(!admin&&"PERSONAL".equals(kb.getVisibility())&&Objects.equals(userId,kb.getOwnerId()))return kb;
        throw forbidden();
    }
    public KnowledgeBase requireWrite(Long kbId,Long userId,boolean admin){
        KnowledgeBase kb=requireRead(kbId,userId,admin);
        if(admin&&"SHARED".equals(kb.getVisibility())||!admin&&"PERSONAL".equals(kb.getVisibility()))return kb;
        throw forbidden();
    }
    /** Only pass IDs that have just been authorized by authorizeRead. */
    public boolean isPersonalScope(List<Long> authorizedKbIds){
        if(authorizedKbIds==null||authorizedKbIds.isEmpty())throw forbidden();
        boolean personal=false;
        for(Long id:authorizedKbIds){KnowledgeBase kb=mapper.selectById(id);if(kb==null||!"ACTIVE".equals(kb.getStatus()))throw forbidden();personal|="PERSONAL".equals(kb.getVisibility());}
        return personal;
    }
    public List<KnowledgeBase> list(Long userId,boolean admin){
        actor(userId);
        LambdaQueryWrapper<KnowledgeBase> q=new LambdaQueryWrapper<KnowledgeBase>().eq(KnowledgeBase::getStatus,"ACTIVE");
        q.and(x->{x.eq(KnowledgeBase::getVisibility,"SHARED").isNull(KnowledgeBase::getOwnerId);if(!admin)x.or(y->y.eq(KnowledgeBase::getVisibility,"PERSONAL").eq(KnowledgeBase::getOwnerId,userId));});
        return mapper.selectList(q.orderByAsc(KnowledgeBase::getId));
    }
    private static String name(String n){if(n==null||n.isBlank()||n.strip().length()>100)throw new KnowledgeUploadException(HttpStatus.BAD_REQUEST,"Invalid library name");return n.strip();}
    private static String description(String d){if(d!=null&&d.length()>1000)throw new KnowledgeUploadException(HttpStatus.BAD_REQUEST,"Description too long");return d;}
    public KnowledgeBase create(String name,String description,String visibility,Long userId,boolean admin){
        actor(userId);if(!(admin?"SHARED":"PERSONAL").equals(visibility))throw forbidden();
        KnowledgeBase kb=new KnowledgeBase();kb.setName(name(name));kb.setDescription(description(description));kb.setVisibility(visibility);kb.setOwnerId(admin?null:userId);kb.setStatus("ACTIVE");kb.setCreateTime(LocalDateTime.now());kb.setUpdateTime(kb.getCreateTime());mapper.insert(kb);return kb;
    }
    public KnowledgeBase update(Long id,String name,String description,Long userId,boolean admin){
        KnowledgeBase kb=requireWrite(id,userId,admin);if(id==DEFAULT_ID)throw forbidden();
        kb.setName(name(name));kb.setDescription(description(description));kb.setUpdateTime(LocalDateTime.now());mapper.updateById(kb);return kb;
    }
}
