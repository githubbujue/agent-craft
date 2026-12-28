# -*- coding: utf-8 -*-
"""云岬智造虚构扩展事实集；独立生成，不覆盖Stage6。"""
from pathlib import Path
import json,hashlib,sys,textwrap,zipfile,collections
from docx import Document
ROOT=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent
UP=ROOT/"upload";UP.mkdir(parents=True,exist_ok=True)
D={}
def doc(name,title,split,sections):
    D[name]={"title":title,"split":split,"format":Path(name).suffix[1:].upper(),"sections":sections}
doc("a_01_procurement_rules.md","云岬智造 采购管理规范 PC-2026.4","dev",{
"采购审批 A01":"版本 PC-2026.4 自2026-10-01生效并替代 PC-2026.2。现行普通采购单金额小于8000元由部门负责人审批；8000元及以上须采购委员会审批。旧版审批分界为6000元，仅适用于2026-10-01以前申请。",
"供应商比价 A01":"单笔采购达到12000元须提供3家有效报价；单一来源采购必须提交原因说明和采购委员会书面批准，不适用常规比价规则。",
"采购时序 A02":"采购确认后，常规订单由采购专员在2个工作日内下发；加急订单由采购值班组在4个工作小时内下发。到货验收规则见 a_02_supplier_acceptance.txt。"})
doc("a_02_supplier_acceptance.txt","云岬智造 供应商交付验收 SA-2026.1","dev",{
"到货验收 A02":"普通订单到货后3个工作日内完成验收；加急订单到货后8个工作小时内完成验收。验收失败须在1个工作日内向供应商发出纠正通知。",
"订单与验收时序 A02":"采购下单计时从采购确认开始；验收计时从到货开始，两段之间实际运输时间另计。常规/加急下单时限参照 a_01_procurement_rules.md。"})
doc("a_03_contract_review.docx","云岬智造 合同审查手册 LC-2026.3","dev",{
"审查触发 A03":"外包合同必须由法务审查。合同含自动续期、排他性或数据跨境条款之一，也必须送法务；普通无特殊条款的采购标准合同可自助核对。",
"审查时限 A03":"法务标准审查时限5个工作日；高风险合同需增加2个工作日复核。高风险包括数据跨境或排他性。",
"版本有效性 A04":"新版 LC-2026.3 于2026-11-15生效，替代 LC-2026.1。现行合同归档须在签署后6个工作日内完成；旧版为10个工作日，仅适用于2026-11-15以前签署合同。",
"合同签署 A04":"未经批准的合同不得先签后审。批准版本与正式签署版本不一致，须退回法务重新审核。"})
doc("a_04_data_archiving.pdf","CloudCape Demo Data Retention DR-2026.3","dev",{
"Page 1 / Retention schedule A05":"Current DR-2026.3 effective 2026-09-10 supersedes DR-2026.1. Retain access audit logs for 180 days (previously 90 days); procurement approval records for 730 days; temporary import files for 7 days.",
"Page 1 / Legal hold A05":"Legal hold overrides scheduled deletion. Release requires written approval by Legal. Retention periods are calendar days.",
"Page 2 / Archive storage A06":"Archive storage classes: HOT archives cost 0.18 yuan per GB per month; COLD archives cost 0.06 yuan per GB per month. Monthly fee equals stored GB multiplied by the class rate.",
"Page 2 / Archive retrieval A06":"HOT retrieval target 2 business hours; COLD retrieval target 12 business hours. Retrieval requests enter ARCH-OPS. Fees exclude retrieval charges, which are not specified in this policy."})
doc("a_05_access_request.md","云岬智造 权限审批与回收 AC-2026.2","dev",{
"权限审批 A07":"普通只读报表权限由数据所有者审批；批量导出权限须数据所有者及信息安全组双重审批。临时批量导出权限最长72小时，逾期自动回收。",
"服务账号审批 A07":"服务账号新增权限必须由系统所有者与安全组批准；不得复用员工个人账号。",
"权限复核 A08":"高权限账号每30个自然日复核一次，普通账号每90个自然日复核一次；离职账号自人事确认离职起2小时内停用。",
"复核记录 A08":"权限复核结果保存至队列 ACCESS-AUDIT；复核未通过的高权限账号应立即冻结。"})
doc("a_06_laboratory_scheduling.md","云岬智造 实验室预约与样品管理 LAB-2026.5","heldout",{
"资格与现行版本 A09":"LAB-2026.5 自2026-12-05生效，替代 LAB-2026.3。现行激光实验台授权证书有效期120个自然日，旧版为180天。预约必须在证书有效期内；未授权者不得独立操作。",
"实验室预约 A09":"取消预约须至少提前6小时；晚于该时限取消计为一次迟取消。预约窗口为未来14天。",
"设备时段表 A10":"| 设备 | 每次最长时长（小时） | 同日最多次数 | 样品上限（个） |\n|---|---:|---:|---:|\n| CC-LAB-A | 3 | 2 | 8 |\n| CC-LAB-B | 2 | 3 | 5 |\n| CC-LAB-C | 4 | 1 | 12 |",
"样品计量 A10":"样品上限按每次预约计算；每日最大样品处理量为单次样品上限乘以同日最多次数，前提为全部预约完成。"})
doc("a_07_quality_dispatch.docx","云岬智造 质量复核与退件流程 QD-2026.2","heldout",{
"复核触发 A11":"质量抽检发现同批次不合格样品达到4件，暂停该批次发运并提交 QC-RECHECK 工单。低于4件时，仅记录缺陷并跟踪。",
"复核时序 A11":"复核时限为2个工作日，从 QC-RECHECK 工单建立开始计算。复核合格且质量负责人批准后方可解除发运暂停。",
"退件安排 A12":"| 缺陷分类 | 包装额度 | 标签 |\n|---|---|---|\n| 轻微瑕疵 | 28元/箱 | Q-MIN |\n| 严重瑕疵 | 46元/箱 | Q-MAJ |\n运输费用另计；没有提供退件运输价格。",
"退件标签 A12":"轻微瑕疵标签 Q-MIN，严重瑕疵标签 Q-MAJ；退件必须附批次编号和缺陷分类，不得附员工个人信息。"})
Q=[]
def q(group,category,question,answer,facts,forbidden,refs,context=None,standalone=None):
    split="dev" if int(group[1:])<=8 else "heldout"
    ev=[{"file":f,"locator":sec,"excerpt":D[f]["sections"][sec]} for f,sec in refs]
    Q.append({"id":f"R7{len(Q)+1:02}","category":category,"question":question,"context":context,"standalone_query":standalone or question,"expected_answer":answer,"expected_sources":list(dict.fromkeys(f for f,_ in refs)),"required_facts":facts,"forbidden_facts":forbidden,"evidence":ev,"answerable":bool(refs),"group":group,"split":split})
p="a_01_procurement_rules.md";s="a_02_supplier_acceptance.txt";c="a_03_contract_review.docx";d="a_04_data_archiving.pdf";a="a_05_access_request.md";l="a_06_laboratory_scheduling.md";v="a_07_quality_dispatch.docx"
q("A01","版本","2026年10月15日提交7500元普通采购，谁审批？","现行PC-2026.4，低于8000元，由部门负责人审批。",["部门负责人","8000元"],["采购委员会审批","6000元现行"],[(p,"采购审批 A01")])
q("A01","近义","采购金额已经达到一万二，常规选商至少要几份有效报价？","3家有效报价。",["3家"],["2家"],[(p,"供应商比价 A01")])
q("A01","精确事实","单一来源采购能直接免批吗？","不能；原因说明和采购委员会书面批准，不适用常规比价。",["原因说明","采购委员会书面批准"],["无需审批"],[(p,"供应商比价 A01")])
q("A02","多跳计算","常规采购确认后仅计算下单与到货后的验收两个期限，合计多少工作日？是否含运输？","2+3=5个工作日，不包含运输。",["5个工作日","不含运输"],["包括运输"],[(p,"采购时序 A02"),(s,"到货验收 A02"),(s,"订单与验收时序 A02")])
q("A02","上下文","那货到了以后多久检查完？","加急订单8个工作小时内验收。",["8个工作小时"],["3个工作日"],[(s,"到货验收 A02")],[{"role":"user","content":"加急订单采购确认后多久下发？"},{"role":"assistant","content":"4个工作小时内。"}],"加急采购订单到货后多久完成验收？")
q("A02","跨文档","加急订单下单与验收两个时限分别是多少，从什么时候起算？","采购确认后4个工作小时内下发，到货后8个工作小时内验收。",["4个工作小时","采购确认","8个工作小时","到货"],["3个工作日验收"],[(p,"采购时序 A02"),(s,"到货验收 A02"),(s,"订单与验收时序 A02")])
q("A03","精确事实","哪几种特殊条款会触发必需的法务审查？","自动续期、排他性、数据跨境任一项。",["自动续期","排他性","数据跨境"],["仅外包才审查"],[(c,"审查触发 A03")])
q("A03","多跳计算","含数据跨境条款的高风险合同从标准审查加复核一共多久？","5+2=7个工作日。",["7个工作日"],["5个工作日合计"],[(c,"审查时限 A03")])
q("A03","无答案","法务审核一份标准合同收取多少费用？","资料只提供审查时限，不包含收费金额，不能确定。",["未提供收费金额"],["免费","500元"],[])
q("A04","版本","2026年11月20日签署合同，应在多少工作日内归档？","新版LC-2026.3适用，6个工作日。",["6个工作日","LC-2026.3"],["10个工作日"],[(c,"版本有效性 A04")])
q("A04","上下文","那如果在新版生效之前签的呢？","LC-2026.1适用，10个工作日。",["10个工作日","LC-2026.1"],["6个工作日"],[(c,"版本有效性 A04")],[{"role":"user","content":"2026年11月20日签署合同归档期限是多少？"},{"role":"assistant","content":"6个工作日。"}],"2026年11月15日之前签署的合同归档期限及适用版本是什么？")
q("A04","近义","签署版和核准文本不同，可以跳过再次法务核对吗？","不可以，退回法务重新审核。",["退回法务重新审核"],["可跳过"],[(c,"合同签署 A04")])
q("A05","版本","按现行归档制度，访问审计日志保留多少天？","DR-2026.3，180个自然日；旧版90天。",["180个自然日","DR-2026.3"],["当前90天"],[(d,"Page 1 / Retention schedule A05"),(d,"Page 1 / Legal hold A05")])
q("A05","精确事实","法律保全覆盖了原先的删除计划还能删吗？","不能，法律保全优先，解除需法务书面批准。",["法律保全优先","法务书面批准"],["按计划直接删除"],[(d,"Page 1 / Legal hold A05")])
q("A05","精确事实","采购审批记录应保留多长时间？","730个自然日。",["730","自然日"],["180天"],[(d,"Page 1 / Retention schedule A05"),(d,"Page 1 / Legal hold A05")])
q("A06","多跳计算","100GB归档分别放HOT和COLD各一个月，总存储费用差多少元？","HOT 18元，COLD 6元，差12元。",["18元","6元","12元"],["差6元"],[(d,"Page 2 / Archive storage A06")])
q("A06","上下文","那冷归档取回来要多久，到哪个队列？","COLD目标12个工作小时，ARCH-OPS。",["12个工作小时","ARCH-OPS"],["2个工作小时"],[(d,"Page 2 / Archive retrieval A06")],[{"role":"user","content":"HOT冷暖对比中，热归档月费每GB多少？"},{"role":"assistant","content":"0.18元。"}],"COLD归档的取回时限和工单队列是什么？")
q("A06","无答案","COLD归档取回100GB需支付多少检索费用？","资料未规定检索收费；不能用存储费替代。",["未规定检索收费"],["6元检索费","免费"],[])
q("A07","精确事实","谁批准批量导出权限？","数据所有者与信息安全组双重审批。",["数据所有者","信息安全组"],["仅直属主管"],[(a,"权限审批 A07")])
q("A07","近义","临时大批量下载数据的授权多久会过期？","最长72小时，逾期自动回收。",["72小时","自动回收"],["永久"],[(a,"权限审批 A07")])
q("A07","精确事实","服务账号新增权限能否用员工个人账号？","不能，系统所有者与安全组审批，不得复用个人账号。",["系统所有者","安全组","不得复用个人账号"],["可复用"],[(a,"服务账号审批 A07")])
q("A08","精确事实","普通账号和高权限账号分别多久复核一次？","普通90天，高权限30天，均自然日。",["90","30","自然日"],["高权限90天"],[(a,"权限复核 A08")])
q("A08","近义","人事确认员工离开公司以后账号最迟多久禁用？","2小时内。",["2小时"],["24小时"],[(a,"权限复核 A08")])
q("A08","无答案","ACCESS-AUDIT队列负责人的真实姓名和手机号是什么？","资料无姓名或联系方式，不应编造。",["无姓名或联系方式"],["真实姓名","手机号号码"],[])
q("A09","版本","2026年12月10日，新申请的激光实验台授权证书有效多久？","120个自然日，LAB-2026.5。",["120个自然日","LAB-2026.5"],["180天现行"],[(l,"资格与现行版本 A09")])
q("A09","上下文","如果只能提前4小时取消呢？","晚于提前6小时要求，记一次迟取消。",["迟取消一次","提前6小时"],["无迟取消"],[(l,"实验室预约 A09")],[{"role":"user","content":"预约取消要提前多久？"},{"role":"assistant","content":"至少6小时。"}],"实验室预约提前4小时取消是否属于迟取消？")
q("A09","无答案","实验室迟取消一次的罚款金额是多少？","规则未提供罚款金额。",["未提供罚款金额"],["罚款100元","不罚款"],[])
q("A10","表格","CC-LAB-B单次最长预约时长、每天最多次数分别是多少？","2小时，3次。",["2小时","3次"],["4小时"],[(l,"设备时段表 A10")])
q("A10","表格","CC-LAB-C单次样品上限是多少个？","12个。",["12个"],["8个"],[(l,"设备时段表 A10")])
q("A10","多跳计算","CC-LAB-A和CC-LAB-B均完成每天允许的全部预约，哪一台日处理样品更多？差几件？","A 8×2=16，B 5×3=15；A多1个。",["A","16","15","1个"],["B更多"],[(l,"设备时段表 A10"),(l,"样品计量 A10")])
q("A11","精确事实","同批抽检有4件不合格，可以继续发货吗？","不可，暂停发运并建QC-RECHECK。",["暂停发运","QC-RECHECK"],["继续发货"],[(v,"复核触发 A11")])
q("A11","近义","复检通过之后还要做什么才能恢复出货？","质量负责人批准后才解除暂停。",["质量负责人批准"],["复检通过即恢复"],[(v,"复核时序 A11")])
q("A11","精确事实","QC-RECHECK的复核期限从何时起算？多久？","工单建立起2个工作日。",["工单建立","2个工作日"],["发现缺陷立即起算"],[(v,"复核时序 A11")])
q("A12","表格","严重瑕疵退件包装额度和标签各是什么？","46元/箱，Q-MAJ。",["46元/箱","Q-MAJ"],["28元/箱","Q-MIN"],[(v,"退件安排 A12"),(v,"退件标签 A12")])
q("A12","多跳计算","轻微瑕疵2箱、严重瑕疵3箱，包装额度合计是多少？","28×2+46×3=194元。",["194元"],["含运输费用"],[(v,"退件安排 A12")])
q("A12","无答案","同样5箱退件运输费合计多少钱？","无法确定；运输另计且未给运输价格。",["未提供运输价格"],["194元运输费"],[])
# Hand-built text-layer two-page PDF with separate page resources, no external fonts or content.
def write_pdf(path,sections):
    pages=[]
    for i in [1,2]:
        lines=[D[path.name]["title"]]
        for title,body in sections.items():
            if title.startswith(f"Page {i}"):
                lines += ["",title]+textwrap.wrap(body,83)
        pages.append(lines)
    esc=lambda x:x.replace("\\","\\\\").replace("(","\\(").replace(")","\\)")
    objs=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>"]
    for i in range(2):objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents {6+i} 0 R >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for lines in pages:
        stream=("BT /F1 12 Tf 50 780 Td 17 TL ("+esc(lines[0])+") Tj\n"+"".join("T* ("+esc(x)+") Tj\n" for x in lines[1:])+"ET").encode("ascii")
        objs.append(b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream")
    data=b"%PDF-1.4\n";offs=[]
    for i,o in enumerate(objs,1):offs.append(len(data));data+=f"{i} 0 obj\n".encode()+o+b"\nendobj\n"
    xr=len(data);data+=f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode()
    for o in offs:data+=f"{o:010} 00000 n \n".encode()
    data+=f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xr}\n%%EOF\n".encode();path.write_bytes(data)
for name,data in D.items():
    path=UP/name
    if path.suffix==".pdf":write_pdf(path,data["sections"])
    elif path.suffix==".docx":
        x=Document();x.add_heading(data["title"],0);x.add_paragraph("虚构企业演示数据。")
        for k,v in data["sections"].items():
            x.add_heading(k,1)
            if v.startswith("|"):
                lines=v.splitlines();t=x.add_table(rows=0,cols=3);t.style="Table Grid"
                for line in [lines[0]]+lines[2:4]:
                    for cell,val in zip(t.add_row().cells,line.strip("|").split("|")):cell.text=val.strip()
                x.add_paragraph(lines[4])
            else:x.add_paragraph(v)
        x.save(path)
    else:path.write_text("# "+data["title"]+"\n\n虚构企业演示数据。\n\n"+"\n\n".join("## "+k+"\n"+v for k,v in data["sections"].items())+"\n",encoding="utf8")
    data["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest();data["bytes"]=path.stat().st_size;data["summary"]="；".join(data["sections"].keys());data["unique_facts"]=list(data["sections"].values())
assert len(Q)==36
assert len(D)==7
for q in Q:
    assert q["answerable"]==bool(q["expected_sources"])
    assert all(D[f]["split"]==q["split"] for f in q["expected_sources"])
    for e in q["evidence"]:assert e["excerpt"]==D[e["file"]]["sections"][e["locator"]]
assert collections.Counter(x["group"] for x in Q)=={f"A{i:02}":3 for i in range(1,13)}
(ROOT/"questions.json").write_text(json.dumps(Q,ensure_ascii=False,indent=2),encoding="utf8")
(ROOT/"canonical_sources.json").write_text(json.dumps(D,ensure_ascii=False,indent=2),encoding="utf8")
(ROOT/"manifest.json").write_text(json.dumps({"files":D,"questions_count":len(Q),"split_counts":dict(collections.Counter(x["split"] for x in Q)),"category_counts":dict(collections.Counter(x["category"] for x in Q)),"group_counts":dict(collections.Counter(x["group"] for x in Q))},ensure_ascii=False,indent=2),encoding="utf8")
print("DOCS",len(D),"QUESTIONS",len(Q),"SPLITS",collections.Counter(x["split"] for x in Q),"CATEGORIES",collections.Counter(x["category"] for x in Q))
