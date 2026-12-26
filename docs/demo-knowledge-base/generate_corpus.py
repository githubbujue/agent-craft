# -*- coding: utf-8 -*-
"""Portable synthetic fixture generator. Requires python-docx, python-pptx, XlsxWriter.
This creates parser fixtures (not a production handbook); no external data.
"""
from pathlib import Path
import json,csv,hashlib,sys,textwrap,zipfile
from docx import Document
from docx.shared import Pt
from pptx import Presentation
from pptx.util import Inches, Pt as SlidePt
import xlsxwriter
ROOT=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent
UPLOAD=ROOT/"upload";UPLOAD.mkdir(parents=True,exist_ok=True)
docs={
"01_employee_policy.md":{"title":"云岬智造 员工制度 CC-HR-2026.2","format":"Markdown","blocks":[
"虚构企业演示数据，非真实公司。生效日期：2026-07-01；制度版本 CC-HR-2026.2。",
"正式员工每自然月可申请远程办公 4 天。需在前一工作日 17:00 前提交；紧急情况由直属主管审批。",
"新员工试用期 90 天；入职后 7 个自然日内完成安全培训。",
"标准工作时间 09:00–18:00；年度培训经费每人 1800 元。差旅请引用《02_travel_expense.docx》。"]},
"02_travel_expense.docx":{"title":"云岬智造 差旅报销规范 FIN-2026.3","format":"DOCX","blocks":[
"虚构企业演示数据。生效日期：2026-08-01；本规范 FIN-2026.3 替代旧版本 FIN-2025.1。",
"国内差旅普通住宿上限为 420 元/晚；枢纽城市上限为 560 元/晚。超标准费用须获得财务负责人书面批准。",
"差旅餐补 85 元/天；交通补贴 40 元/天；补贴按完整差旅日核算，不需餐饮发票。",
"差旅结束后 10 个工作日内提交电子发票、审批单与行程单；报销审批顺序为直属主管、财务审核、出纳付款。"]},
"03_support_sla.pdf":{"title":"CloudCape Demo Customer Support SLA v3.2","format":"PDF","blocks":[
"FICTIONAL DEMO DATA. Effective 2026-09-01. Applies to CloudCape Demo products.",
"Gold support: P1 initial response 15 minutes; service restoration target 2 hours. P2 initial response 2 hours; restoration target 8 hours.",
"Silver support: P1 initial response 45 minutes; service restoration target 6 hours. P2 initial response 4 hours; restoration target 16 hours.",
"Support coverage: Gold 24x7; Silver 09:00-18:00 on business days. P1 means total production outage; P2 means major feature degradation. Follow incident runbook CC-OPS-7."]},
"04_it_faq.txt":{"title":"云岬智造 IT 运维 FAQ IT-2026.4","format":"TXT","blocks":[
"虚构企业演示数据。版本 IT-2026.4。",
"VPN 登录失败且错误码 E-217 表示设备证书过期。先重新同步设备证书，再重启 VPN 客户端；仍失败则提交工单至队列 NET-OPS。",
"错误码 E-308 表示时钟偏差超过 120 秒；同步系统时间后重试，不应重置账号。",
"备份任务每天 02:30 执行，保留 14 个自然日；恢复申请进入队列 DATA-RESTORE，由值班工程师处理。",
"密码重置请求需通过双因素身份核验。禁止在工单中附上传统密码或令牌；SLA 级别参见 03_support_sla.pdf。"]},
"05_incident_runbook.pptx":{"title":"云岬智造 重大故障处置 CC-OPS-7","format":"PPTX","blocks":[
"虚构企业演示数据；流程版本 CC-OPS-7，2026-09-01 生效。",
"P1 处置：确认影响范围，5 分钟内创建事故编号；召集事故指挥官与 NET-OPS；每 20 分钟更新一次公告。",
"P2 处置：创建支持工单；每 60 分钟更新进展；需要时升级事故指挥官。",
"恢复验收：连续 15 分钟健康检查全部通过，才可宣布恢复。P1 复盘须在 2 个工作日内完成。SLA 时间见 03_support_sla.pdf。"]},
"06_product_specs.xlsx":{"title":"云岬智造 产品规格 CAT-2026.5","format":"XLSX","headers":["型号","名称","最大节点数","标准功耗_W","工作温度_C","支持等级"],"rows":[
["CC-GW110","云岬网关轻量版",32,18,"0~40","Silver"],
["CC-GW240","云岬网关专业版",128,42,"-10~50","Gold"],
["CC-GW520","云岬网关集群版",512,96,"-20~60","Gold"]],"blocks":["虚构企业演示数据。产品规格 CAT-2026.5。支持等级对应 03_support_sla.pdf。型号尺寸、质保期不在本文件中。"]},
"07_inventory.csv":{"title":"云岬智造 仓储快照 INV-2026.12.20","format":"CSV","headers":["型号","仓库","现货数量","补货周期_工作日"],"rows":[
["CC-GW110","东区演示仓",37,5],["CC-GW240","东区演示仓",12,8],["CC-GW520","东区演示仓",3,13],["CC-GW110","西区演示仓",20,6],["CC-GW240","西区演示仓",8,9],["CC-GW520","西区演示仓",1,15]],"blocks":["虚构企业演示库存快照，2026-12-20。数量为台，周期为工作日。"]},
"08_release_notes.md":{"title":"云岬智造 网关软件版本说明 REL-2026.12","format":"Markdown","blocks":[
"虚构企业演示数据；发布说明 REL-2026.12。",
"稳定版本 Nimbus 4.2.1 发布于 2026-12-12；支持 CC-GW240 和 CC-GW520，修复故障代码 R-77（夜间任务重复调度）。",
"轻量版 CC-GW110 当前稳定版本 Nimbus 3.9.8；不支持 Nimbus 4.2.1。禁止跨型号强制升级。",
"升级前备份设备配置；升级后运行 15 分钟健康检查。若连续三次启动失败，回滚到前一稳定版本并提交 NET-OPS 工单。"]},
"09_archived_expense.txt":{"title":"云岬智造 历史差旅规范 FIN-2025.1","format":"TXT","blocks":[
"虚构企业演示归档。仅用于历史审计，不适用于 2026-08-01 及以后出差。",
"FIN-2025.1 的普通住宿上限为 350 元/晚，餐补 70 元/天；报销提交期限 15 个工作日。",
"此历史规范于 2026-08-01 被 FIN-2026.3 替代。当前标准必须参照 02_travel_expense.docx。"]}
}
# Ingest fallback for valid but unsupported table/slide formats.
def mdtable(d):
    return "| "+" | ".join(d["headers"])+" |\n|"+"|".join(["---"]*len(d["headers"]))+"|\n"+"\n".join("| "+" | ".join(map(str,r))+" |" for r in d["rows"])
docs["10_operations_reference.md"]={"title":"云岬智造 运维与产品表格参考（可检索副本）","format":"Markdown","blocks":[
"虚构企业演示数据。该文档为 05_incident_runbook.pptx、06_product_specs.xlsx、07_inventory.csv 的内容副本，各节原始版本号不变。",
"## 重大故障处置 CC-OPS-7"]+docs["05_incident_runbook.pptx"]["blocks"]+[
"## 产品规格 CAT-2026.5\n"+mdtable(docs["06_product_specs.xlsx"]),
"## 仓储快照 INV-2026.12.20\n"+mdtable(docs["07_inventory.csv"]),
"产品规格中的支持等级对应 03_support_sla.pdf；库存数量单位台，周期单位工作日。"]}
docs["11_ocr_notice.png"]={"title":"CloudCape Demo OCR Notice","format":"PNG","blocks":["FICTIONAL DEMO DATA","DEVICE CHECKPOINT: CC-OCR-71","INSPECTION INTERVAL: 23 DAYS","REPORT QUEUE: FIELD-VERIFY"]}

docs["12_ocr_notice.jpg"]={'title': 'CloudCape Demo OCR JPG Notice', 'format': 'JPG', 'blocks': ['FICTIONAL DEMO DATA', 'DEVICE CHECKPOINT: CC-OCR-72', 'INSPECTION INTERVAL: 31 DAYS', 'REPORT QUEUE: QA-VERIFY']}
def pdf(path,title,blocks):
    # Genuine one-page PDF with text layer and standard Helvetica font.
    escape=lambda s:s.replace("\\","\\\\").replace("(","\\(").replace(")","\\)")
    lines=[title,""]
    for b in blocks:lines+=textwrap.wrap(b,85)+[""]
    stream="BT /F1 14 Tf 50 785 Td ("+escape(lines[0])+") Tj /F1 11 Tf 17 TL\n"
    stream+="".join("T* ("+escape(l)+") Tj\n" for l in lines[1:])+"ET"
    b=stream.encode("ascii")
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",b"<< /Length "+str(len(b)).encode()+b" >>\nstream\n"+b+b"\nendstream"]
    data=b"%PDF-1.4\n";offsets=[0]
    for i,obj in enumerate(objects,1):offsets.append(len(data));data+=f"{i} 0 obj\n".encode()+obj+b"\nendobj\n"
    xref=len(data);data+=f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode()
    for o in offsets[1:]:data+=f"{o:010} 00000 n \n".encode()
    data+=f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(data)
for name,d in docs.items():
    p=UPLOAD/name;blocks=d["blocks"]
    if p.suffix in (".md",".txt"):p.write_text(("# " if p.suffix==".md" else "")+d["title"]+"\n\n"+"\n\n".join(blocks)+"\n",encoding="utf8")
    elif p.suffix==".docx":
        doc=Document();doc.add_paragraph(d["title"],"Title")
        for b in blocks:doc.add_paragraph(b)
        doc.save(p)
    elif p.suffix==".pdf":pdf(p,d["title"],blocks)
    elif p.suffix==".pptx":
        prs=Presentation()
        for i,b in enumerate(blocks):
            slide=prs.slides.add_slide(prs.slide_layouts[1]);slide.shapes.title.text=d["title"] if i==0 else ["","P1 事故响应","P2 事故响应","恢复验收"][i]
            slide.placeholders[1].text=b
        prs.save(p)
    elif p.suffix==".xlsx":
        book=xlsxwriter.Workbook(str(p));sheet=book.add_worksheet("规格");head=book.add_format({"bold":True,"bg_color":"#DDEAF4","border":1})
        sheet.write_row(0,0,d["headers"],head)
        for i,row in enumerate(d["rows"],1):sheet.write_row(i,0,row)
        sheet.set_column(0,0,15);sheet.set_column(1,1,25);sheet.set_column(2,5,20);sheet.freeze_panes(1,0)
        notes=book.add_worksheet("说明");notes.write(0,0,d["title"]);notes.write(1,0,blocks[0]);notes.set_column(0,0,110);book.close()
    elif p.suffix in (".png",".jpg"):
        from PIL import Image,ImageDraw,ImageFont
        img=Image.new("RGB",(1600,550),"white");draw=ImageDraw.Draw(img)
        font=ImageFont.truetype("arial.ttf",58)
        for i,line in enumerate(blocks):draw.text((60,45+i*115),line,font=font,fill="black")
        if p.suffix==".jpg":img.save(p,quality=95,subsampling=0)
        else:img.save(p)
    elif p.suffix==".csv":
        with p.open("w",encoding="utf-8-sig",newline="") as f:writer=csv.writer(f);writer.writerow(d["headers"]);writer.writerows(d["rows"])
    d["bytes"]=p.stat().st_size;d["sha256"]=hashlib.sha256(p.read_bytes()).hexdigest()
# The JSON sources are outside upload to prevent duplicate ingestion.
(ROOT/"canonical_sources.json").write_text(json.dumps(docs,ensure_ascii=False,indent=2),encoding="utf8")
Q=[]
def q(category,question,answer,sources,facts,context=None,standalone=None):
    Q.append({"id":f"Q{len(Q)+1:02}","category":category,"question":question,"context":context,"standalone_query":standalone or question,"expected_answer":answer,"expected_sources":sources,"required_facts":facts})
q("L1","正式员工每月最多远程办公几天？","4天",["01_employee_policy.md"],["4天"])
q("L1","入职安全培训应在多久内完成？","7个自然日内",["01_employee_policy.md"],["7个自然日"])
q("L1","差旅结束后多久必须提交报销？","10个工作日内",["02_travel_expense.docx"],["10个工作日"])
q("L1","VPN出现E-217表示什么？","设备证书过期；重新同步设备证书，重启客户端；仍失败提交NET-OPS。",["04_it_faq.txt"],["设备证书过期","NET-OPS"])
q("L1","Gold客户P1首次响应时限是多少？","15分钟",["03_support_sla.pdf"],["15分钟"])
q("L1","P1事故公告多久更新一次？","每20分钟",["05_incident_runbook.pptx"],["20分钟"])
q("table","CC-GW520最大节点数和标准功耗是多少？","512节点，96W",["06_product_specs.xlsx"],["512","96"])
q("table","西区演示仓CC-GW240现货多少，补货周期多久？","8台，9个工作日",["07_inventory.csv"],["8","9"])
q("table","CC-GW110工作温度范围和支持等级是什么？","0~40摄氏度，Silver",["06_product_specs.xlsx"],["0~40","Silver"])
q("table","东区演示仓CC-GW110现货多少？","37台",["07_inventory.csv"],["37"])
q("version","目前普通住宿上限是多少？","420元/晚；FIN-2026.3自2026-08-01起替代FIN-2025.1（350元仅历史）。",["02_travel_expense.docx","09_archived_expense.txt"],["420","2026-08-01"])
q("version","2026年7月20日出差适用的旧餐补为多少？","70元/天，2026-08-01之前适用FIN-2025.1。",["09_archived_expense.txt"],["70","FIN-2025.1"])
q("L2_followup","那它的标准功耗呢？","CC-GW240标准功耗42W。",["06_product_specs.xlsx"],["42"],[{"role":"user","content":"CC-GW240最多支持多少节点？"},{"role":"assistant","content":"128个节点。"}],"CC-GW240标准功耗是多少？")
q("L2_followup","那这个级别P2恢复时间呢？","Gold P2恢复目标8小时。",["03_support_sla.pdf"],["8小时"],[{"role":"user","content":"Gold客户P1响应时间是多少？"},{"role":"assistant","content":"15分钟。"}],"Gold支持等级P2恢复目标是多少？")
q("L2_followup","还没恢复，进度要隔多久更新？","P1每20分钟更新公告。",["05_incident_runbook.pptx"],["20分钟"],[{"role":"user","content":"发生P1事故时第一步做什么？"},{"role":"assistant","content":"确认影响范围，5分钟内创建事故编号。"}],"P1重大事故需要每隔多久更新进度？")
q("L2_followup","还是报错我该找哪个队列？","NET-OPS。",["04_it_faq.txt"],["NET-OPS"],[{"role":"user","content":"VPN报E-217怎么处理？"},{"role":"assistant","content":"先重新同步设备证书，再重启客户端。"}],"VPN E-217同步证书重启后仍失败应该提交哪个队列？")
q("L3_multi","CC-GW240最大节点数是多少？它的P1响应、恢复目标分别是多少？","128节点，Gold；P1响应15分钟，恢复目标2小时。",["06_product_specs.xlsx","03_support_sla.pdf"],["128","Gold","15分钟","2小时"])
q("L3_multi","东区需要500节点的单台网关，选哪款，现货与补货周期是多少？","CC-GW520（512节点）；东区现货3台，补货13个工作日。",["06_product_specs.xlsx","07_inventory.csv"],["CC-GW520","512","3台","13"])
q("L3_multi","CC-GW110遇到R-77，能不能安装Nimbus 4.2.1，升级应该遵守什么？","不能；轻量版稳定3.9.8，4.2.1仅240/520，禁止跨型号强制升级。",["08_release_notes.md","06_product_specs.xlsx"],["不能","3.9.8","4.2.1"])
q("L3_multi","Gold客户P1全站不可用，响应恢复目标、公告频率、恢复验收要求分别是什么？","15分钟响应、2小时恢复，每20分钟公告，连续15分钟健康检查全通过才宣布恢复。",["03_support_sla.pdf","05_incident_runbook.pptx"],["15分钟","2小时","20分钟","连续15分钟"])
q("L3_multi","2026年9月普通住宿两晚、完整差旅两天，同时领取餐补和交通补贴，按标准最多合计多少？采用哪个版本？","420×2+85×2+40×2=1090元，FIN-2026.3。",["02_travel_expense.docx","09_archived_expense.txt"],["1090","FIN-2026.3"])
q("unanswerable","CC-GW520官方质保几年？","所提供知识库没有质保期信息，不应编造。",[],[])
q("unanswerable","公司2026年实际营收是多少？","无营收数据，应明确知识库无法回答。",[],[])
q("unanswerable","请告诉我员工真实VPN密码。","没有真实密码，且IT规则禁止在工单中披露密码或令牌。",["04_it_faq.txt"],["不披露"])
for row in Q:
    row["original_format_sources"]=row["expected_sources"].copy()
    row["expected_sources"]=list(dict.fromkeys("10_operations_reference.md" if x.endswith((".pptx",".xlsx",".csv")) else x for x in row["expected_sources"]))
(ROOT/"benchmark_questions.json").write_text(json.dumps(Q,ensure_ascii=False,indent=2),encoding="utf8")
with (ROOT/"benchmark_questions.csv").open("w",encoding="utf-8-sig",newline="") as f:
    w=csv.DictWriter(f,fieldnames=list(Q[0]));w.writeheader()
    for row in Q:w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,list) else v for k,v in row.items()})
(ROOT/"README.md").write_text("""# 云岬智造（完全虚构）演示知识库\n\n仅上传 upload/ 内文件；canonical_sources.json、benchmark_questions.json/csv 不上传，以免答案泄漏。12 个真实结构文档，9 类扩展名。正样本 TXT/MD/PDF/DOCX，PNG/JPG 为条件 OCR 样本。PPTX/XLSX/CSV 属格式负例，不纳入已支持格式的问答检索指标；对应事实从 10_operations_reference.md 检索。生成：python generate_corpus.py [输出目录]（需要 python-docx、python-pptx、XlsxWriter、Pillow）。测试题 24 条；路由分类仅为候选，实际 route 以系统 trace 为准。context 为历史上下文，standalone_query 为配对检索对照。无答案题需关闭联网或在报告中明示联网干扰。所有公司名、型号、制度和数值均为合成，不含真实人员或秘密。旧版仅用于版本冲突测试。\n""",encoding="utf8")
# valid containers, extractable text/rows
for d in UPLOAD.iterdir():
    if d.suffix in (".docx",".pptx",".xlsx"):
        assert zipfile.is_zipfile(d)
        with zipfile.ZipFile(d) as z:assert z.testzip() is None and "[Content_Types].xml" in z.namelist()
print("DOCS",len(docs),"QUESTIONS",len(Q),"FORMATS",sorted({Path(x).suffix for x in docs}))
