from pathlib import Path
from collections import Counter
import json,hashlib,re,os
from docx import Document
from PIL import Image,ImageDraw,ImageFont
from pypdf import PdfReader
import docx2txt
base=Path(__file__).resolve().parent
upload=base/'upload';upload.mkdir(exist_ok=True)
D={
'b_product.md':[
'云岬智造虚构演示资料：新品雾桥模块说明 MB-2026。所有编号为合成。',
'雾桥 MB-A17 的滤芯更换周期为 73 个运行小时。更换后执行零点校验。',
'雾桥 MB-C29 每个模块需要 7 枚 ZP-91 校准片。'],
'b_maintenance.txt':[
'云岬智造虚构演示资料：维护规程 MT-2026。',
'ZP-91 校准片装箱规格：每盒 11 枚；可拆盒按枚取用。',
'星盘压机 SP-X64 显示故障码 MX-614 时，表示回油滤网堵塞；先更换回油滤网，再复位。'],
'b_quality_table.docx':[
'云岬智造虚构演示资料：质检台账，批次方案 QC-T26。',
'表1 采样指标。列依次为型号、抽检件数、允收缺陷件数。',
['型号','抽检件数','允收缺陷件数'],
['炬轮 JL-Q31','27','2'],
['炬轮 JL-Q32','43','3'],
['炬轮 JL-Q33','59','4'],
'表2 工位排班。列依次为工位、每班件数、班次数。',
['工位','每班件数','班次数'],
['检验站 AX-51','34','3'],
['检验站 AX-52','26','2']],
'b_factory_test.pdf':[
'FICTIONAL CLOUDCAPE FACTORY TEST MANUAL. TEST-P9.',
'Page 1: Test cell PX-771 must stabilize for 19 seconds before laser alignment.',
'Page 2: The PX-771 laser alignment tolerance is 0.37 mm.'],
'b_versions.md':[
'云岬智造虚构演示资料：镜轴维护规程版本历史。',
'镜轴 JA-52 旧规程 MA-1.4：有效期至 2026-04-14（含当天），润滑剂补注量 18 毫升。',
'镜轴 JA-52 新规程 MA-2.7：从 2026-04-15 起生效，替代 MA-1.4；润滑剂补注量 31 毫升。'],
'b_facility.txt':[
'云岬智造虚构演示资料：北鹭机房设施记录（仅测试留出组）。',
'北鹭机房冷却回路 BL-R83 的日常压差检查阈值为 17 千帕；达到阈值须登记设施巡检单。',
'北鹭机房备用电池 BL-C44 旧版 FS-1.6 有效至 2026-06-09（含）；巡检间隔 29 天。',
'北鹭机房备用电池 BL-C44 新版 FS-2.9 于 2026-06-10 起替代 FS-1.6；巡检间隔 13 天。',
'北鹭机房风量校准计划：BL-F82 每组 23 个测点，共 4 组，重复测点为 0 个。',
'北鹭机房独立校准计划不含风机采购报价。'],
'b_ocr_label.png':[
'FICTIONAL CLOUDCAPE LABEL',
'ASSET ZQ-8197',
'FILTER LOT KX-3742',
'CHECK LIMIT 86 kPa']
}
def pdf_ascii(path,pages):
    n=len(pages);objs=[b'<< /Type /Catalog /Pages 2 0 R >>',
        ('<< /Type /Pages /Kids ['+' '.join(f'{3+i*2} 0 R' for i in range(n))+f'] /Count {n} >>').encode()]
    font=3+2*n
    for i,lines in enumerate(pages):
        contents=(f'BT /F1 16 Tf 55 740 Td '+ ' '.join(('' if j==0 else '0 -32 Td ')+f'({line}) Tj' for j,line in enumerate(lines))+' ET').encode('ascii')
        objs.extend([f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 {font} 0 R >> >> /Contents {4+2*i} 0 R >>'.encode(),f'<< /Length {len(contents)} >>\nstream\n'.encode()+contents+b'\nendstream'])
    objs.append(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
    b=bytearray(b'%PDF-1.4\n');off=[0]
    for i,obj in enumerate(objs,1):
        off.append(len(b));b+=f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n'
    start=len(b);b+=f'xref\n0 {len(off)}\n0000000000 65535 f \n'.encode()
    for x in off[1:]:b+=f'{x:010d} 00000 n \n'.encode()
    b+=f'trailer\n<< /Size {len(off)} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n'.encode();path.write_bytes(b)
for name,blocks in D.items():
    p=upload/name
    if p.suffix in {'.md','.txt'}:p.write_text('\n\n'.join(blocks)+'\n',encoding='utf8')
    elif p.suffix=='.docx':
        doc=Document();doc.add_paragraph(blocks[0]);doc.add_paragraph(blocks[1])
        table=doc.add_table(rows=0,cols=3);table.style='Table Grid'
        for row in blocks[2:6]:
            for c,v in zip(table.add_row().cells,row):c.text=v
        doc.add_paragraph(blocks[6]);table=doc.add_table(rows=0,cols=3);table.style='Table Grid'
        for row in blocks[7:]:
            for c,v in zip(table.add_row().cells,row):c.text=v
        doc.save(p)
    elif p.suffix=='.pdf':pdf_ascii(p,[[blocks[0],blocks[1]],[blocks[0],blocks[2]]])
    elif p.suffix=='.png':
        img=Image.new('RGB',(1500,700),'white');draw=ImageDraw.Draw(img)
        font_path=Path(r'C:\Windows\Fonts\arialbd.ttf');font=ImageFont.truetype(str(font_path),62)
        for i,line in enumerate(blocks):draw.text((70,60+i*142),line,font=font,fill='black')
        img.save(p)
def ev(f,i,loc=None):
    b=D[f][i]
    if isinstance(b,list):raise ValueError('select cells')
    return {'file':f,'locator':loc or f'段{i+1}','excerpt':b}
def cell(i,j):
    return {'file':'b_quality_table.docx','locator':f'表{1 if i<6 else 2} 行{i-1 if i<6 else i-6} 列{j+1}','excerpt':D['b_quality_table.docx'][i][j]}
def ctx(q,a):return [{'role':'user','content':q},{'role':'assistant','content':a}]
Q=[]
def add(group,cat,q,a,required,evidence=(),context=None,standalone=None,forbidden=()):
    src=list(dict.fromkeys(e['file'] for e in evidence));answerable=cat!='无答案'
    Q.append(dict(id=f'R{737+len(Q)}',category=cat,question=q,context=context,standalone_query=standalone or q,expected_answer=a,expected_sources=src,required_facts=list(required),forbidden_facts=list(forbidden),evidence=list(evidence),answerable=answerable,group=f'B{group:02}',split='dev' if group<=8 else 'heldout'))
P='b_product.md';M='b_maintenance.txt';T='b_quality_table.docx';F='b_factory_test.pdf';V='b_versions.md';H='b_facility.txt';O='b_ocr_label.png'
add(1,'精确事实','雾桥 MB-A17 滤芯多久更换一次？','73 个运行小时。',['73','运行小时'],[ev(P,1)])
add(1,'近义','MB-A17 的耗材滤芯能连续工作多长时间才需要换？','73 个运行小时。',['73','运行小时'],[ev(P,1)])
add(1,'上下文','换完之后要做什么？','执行零点校验。',['零点校验'],[ev(P,1)],ctx('讨论雾桥 MB-A17 到期更换滤芯。','好的，当前讨论 MB-A17 滤芯。'),'雾桥 MB-A17 更换滤芯后要执行什么？')
add(2,'跨文档','MB-C29 使用哪种校准片？每盒有几枚？','ZP-91，每盒11枚。',['ZP-91','11'],[ev(P,2),ev(M,1)])
add(2,'多跳计算','装配 5 个 MB-C29，按整盒采购校准片最少几盒？','35枚，4盒（向上取整）。',['35','4盒'],[ev(P,2),ev(M,1)])
add(2,'多跳计算','6 个 MB-C29 需要几枚校准片？最少整盒买几盒？','42枚，4盒。',['42','4盒'],[ev(P,2),ev(M,1)])
add(3,'精确事实','星盘压机 SP-X64 报 MX-614 表示什么？','回油滤网堵塞。',['回油滤网堵塞'],[ev(M,2)])
add(3,'近义','星盘压机的 MX-614 警示对应什么故障？','回油滤网堵塞。',['回油滤网堵塞'],[ev(M,2)])
add(3,'上下文','应先做什么再复位？','先更换回油滤网，再复位。',['更换回油滤网','复位'],[ev(M,2)],ctx('SP-X64 出现 MX-614。','已确认故障编号。'),'SP-X64 出现 MX-614 时应该先做什么再复位？')
add(4,'表格','炬轮 JL-Q31 的抽检件数和允收缺陷件数？','27件，允收2件。',['27','2'],[cell(3,0),cell(3,1),cell(3,2)])
add(4,'表格','JL-Q32 对应抽检和允收缺陷件数分别是多少？','43件，允收3件。',['43','3'],[cell(4,0),cell(4,1),cell(4,2)])
add(4,'表格','JL-Q33 应抽样多少件，最多允许几件缺陷？','59件，允收4件。',['59','4'],[cell(5,0),cell(5,1),cell(5,2)])
add(5,'精确事实','PX-771 激光对准前需稳定多少秒？','19秒。',['19','秒'],[ev(F,1,'第1页 第2行')])
add(5,'近义','PX-771 的激光定位操作要提前等待多久？','19秒。',['19','秒'],[ev(F,1,'第1页 第2行')])
add(5,'精确事实','PX-771 激光对准的公差值？','0.37毫米。',['0.37','毫米'],[ev(F,2,'第2页 第2行')])
add(6,'版本','现行镜轴 JA-52 润滑剂补注多少？','31毫升，MA-2.7。',['31','MA-2.7'],[ev(V,1),ev(V,2)],forbidden=['18毫升是现行值'])
add(6,'版本','2026-04-14 操作 JA-52 适用哪版，补注量多少？','MA-1.4，18毫升。',['MA-1.4','18'],[ev(V,1),ev(V,2)],forbidden=['31毫升是适用值'])
add(6,'版本','JA-52 新规程自哪天替代旧版？','2026-04-15。',['2026-04-15'],[ev(V,2)])
add(7,'多跳计算','AX-51 的全部计划班次，总计检验多少件？','102件。',['102'],[cell(8,0),cell(8,1),cell(8,2)])
add(7,'多跳计算','AX-52 总件数与 AX-51 总件数合计？','52+102=154件。',['52','102','154'],[cell(8,0),cell(8,1),cell(8,2),cell(9,0),cell(9,1),cell(9,2)])
add(7,'表格','AX-52 每班检验几件，计划几班？','26件，2班。',['26','2'],[cell(9,0),cell(9,1),cell(9,2)])
def no(group,q):
    add(group,'无答案',q,'现有资料未提供该信息，不能确定。',[],forbidden=['编造具体数值或编号','声称资料包含答案'])
no(8,'雾桥 MB-A17 的出厂零售价是多少？')
no(8,'星盘 SP-X64 的原厂滤网供应商名称是什么？')
no(8,'PX-771 的设备序列号是多少？')
add(9,'精确事实','北鹭机房 BL-R83 日常压差检查阈值是多少？','17千帕。',['17','千帕'],[ev(H,1)])
add(9,'近义','冷却回路 BL-R83 的巡检差压报警界限设在哪里？','17千帕。',['17','千帕'],[ev(H,1)])
add(9,'上下文','达到这个数值后需登记什么？','设施巡检单。',['设施巡检单'],[ev(H,1)],ctx('北鹭机房 BL-R83 冷却回路的检查阈值是多少？','17千帕。'),'BL-R83 日常压差达到17千帕应登记什么？')
add(10,'版本','北鹭机房 BL-C44 现行巡检间隔？','13天，FS-2.9。',['13','FS-2.9'],[ev(H,2),ev(H,3)],forbidden=['29天是现行间隔'])
add(10,'版本','2026-06-09 检查 BL-C44，适用间隔是多少？','29天，FS-1.6。',['29','FS-1.6'],[ev(H,2),ev(H,3)],forbidden=['13天是适用间隔'])
add(10,'版本','新版 FS-2.9 从哪天起生效？','2026-06-10。',['2026-06-10'],[ev(H,3)])
add(11,'OCR','资产 ZQ-8197 的滤芯批次是什么？','KX-3742。',['KX-3742'],[ev(O,1,'OCR第2行'),ev(O,2,'OCR第3行')])
add(11,'OCR','滤芯批次 KX-3742 的设备标签标识了哪个资产编号？','ZQ-8197。',['ZQ-8197'],[ev(O,1,'OCR第2行')])
add(11,'OCR','ZQ-8197 标签上的检查压力极限是多少？','86 kPa。',['86','kPa'],[ev(O,1,'OCR第2行'),ev(O,3,'OCR第4行')])
add(12,'多跳计算','BL-F82 风量校准共有多少个不重复测点？','92个。',['92'],[ev(H,4)])
add(12,'精确事实','BL-F82 校准计划有多少组，每组几个测点？','4组，每组23个。',['4组','23'],[ev(H,4)])
no(12,'北鹭机房 BL-F82 风机采购报价是多少？')
# verify source format and exact evidence against actual content, not only declarations
extracted={}
for f in D:
    p=upload/f
    if p.suffix in {'.txt','.md'}: extracted[f]=p.read_text(encoding='utf8')
    elif p.suffix=='.pdf':
        r=PdfReader(p);assert len(r.pages)==2;extracted[f]='\n'.join(x.extract_text() for x in r.pages)
    elif p.suffix=='.docx':
        doc=Document(p);assert len(doc.tables)==2;extracted[f]=docx2txt.process(str(p))
    else:
        import pytesseract
        candidates=[Path(os.environ["TESSERACT_CMD"])] if os.environ.get("TESSERACT_CMD") else []
        for c in candidates:
            if c.exists():pytesseract.pytesseract.tesseract_cmd=str(c);break
        with Image.open(p) as img:
            assert img.format=='PNG';extracted[f]=pytesseract.image_to_string(img,lang='eng',config='--psm 6')
assert len(Q)==36 and len({q['id'] for q in Q})==36
assert Counter(q['split'] for q in Q)=={'dev':24,'heldout':12}
assert Counter(q['group'] for q in Q)=={f'B{i:02}':3 for i in range(1,13)}
for q in Q:
    assert bool(q['evidence'])==q['answerable']
    assert set(q['expected_sources'])=={e['file'] for e in q['evidence']}
    for e in q['evidence']:
        assert e['excerpt'] in extracted[e['file']],(q['id'],e['locator'])
assert (5*7+10)//11==4 and (6*7+10)//11==4 and 34*3==102 and 26*2+34*3==154 and 23*4==92
facts={}
for f,blocks in D.items():
    p=upload/f;data=p.read_bytes()
    facts[f]={'title':blocks[0], 'format':p.suffix[1:].upper(),'blocks':blocks,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'unique_facts':blocks[1:]}
def dump(f,x):(base/f).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
dump('questions.json',Q);dump('canonical_sources.json',facts);dump('manifest.json',{'files':facts,'question_count':len(Q),'categories':Counter(q['category'] for q in Q),'split':Counter(q['split'] for q in Q),'groups':Counter(q['group'] for q in Q),'verification':{'formats':True,'exact_evidence':True,'ocr_text_extracted':True,'arithmetic':True}})
(base/'README.md').write_text('''# 云岬智造 Stage7 B 合成知识库

独立虚构资料，非真实业务数据；7 个文件、36 个问题 R737–R772。B01–B08 dev；B09–B12 heldout，不用 heldout 调参。文件类型仅使用当前支持格式；DOCX 含两个原生表，PDF 有两页文本，PNG 高对比英文标签，已用 Tesseract OCR 实测。questions.json 为评测真值，各条证据均核对实际提取结果。空答案题不要求引用，不编造。不同 split 事实及文件完全分离；组内共享事实不拆分。generate.py 可重新生成并验证（DOCX ZIP 元数据导致哈希随生成时间变化；每次 manifest 重算）。''',encoding='utf8')
print('files',len(D),'questions',len(Q),'categories',dict(Counter(q['category'] for q in Q)))
