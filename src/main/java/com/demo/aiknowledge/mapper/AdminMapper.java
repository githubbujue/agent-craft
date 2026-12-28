package com.demo.aiknowledge.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.demo.aiknowledge.entity.Admin;
import org.apache.ibatis.annotations.Mapper;

@Mapper
public interface AdminMapper extends BaseMapper<Admin> {
    /** Governance capability is database-authoritative, never a JWT claim. */
    @org.apache.ibatis.annotations.Select("SELECT is_super_admin FROM admin WHERE id=#{id}")
    Boolean isSuperAdmin(@org.apache.ibatis.annotations.Param("id") Long id);

    @org.apache.ibatis.annotations.Select("SELECT is_super_admin FROM admin WHERE id=#{id} FOR UPDATE")
    Boolean lockSuperAdmin(@org.apache.ibatis.annotations.Param("id") Long id);
}
