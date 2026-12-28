"""Local public-reference topic/attribute extraction; no provider or data access."""
from dataclasses import dataclass
import re

LOOKUP_PREFIX = re.compile(
    r"^(?:(?:请问|请|麻烦|帮我|给我|我想|能否|能不能|可以|去|再|继续|实际|直接)\s*)*"
    r"(?:联网搜索|联网查(?:询)?|上网搜索|网上搜索|网上查|搜索互联网|搜索网页|搜索网络|查找公开|查询|查找|查一下|查看|查|搜一下|搜索|搜|找一下|找|look up online|search online|web search|search the web)\s*(?:一下)?\s*",re.I)
OFFICIAL_SCOPE = re.compile(r"官方|官网|官方网站|公开|公开渠道|公示|authorized|official|public",re.I)
ORG_FORM = re.compile(r"集团|公司|银行|央行|政府|证券|大学|学院|学校|医院|图书馆|博物馆|博物院|景区|公园|体育馆|机场|酒店|研究院|研究所|机构|协会|基金会|科技|航空|汽车|交易所|客服|官网|官方网站|organization|university|company|corporation|institute|museum",re.I)
CONTACT = re.compile(r"(?:官方|公开|官网)?(?:联系方式|联系渠道|联系信息|客服(?:热线|电话|邮箱)?|联系电话|电话号码|手机号码|手机号|邮箱|电话|\b(?:email|contact(?: information)?|phone number|phone)\b)",re.I)
WEBSITE = re.compile(r"官方网站|官网|官方主页|homepage|official website|official site",re.I)
LOCATION = re.compile(r"官方地址|机构地址|总部地址|总部位置|地址|位置|在哪里|所在地|how to get there|address",re.I)
PAPER = re.compile(r"论文|学术论文|研究论文|paper|arxiv|DOI|期刊|文献|研究方法|主要方法|实验结果|消融实验|实验设计|数据集",re.I)
METHOD = re.compile(r"主要方法|研究方法|方法原理|模型结构|网络结构|算法流程|核心方法|方法(?:是什么|呢)?|methodology|method",re.I)
EXPERIMENT = re.compile(r"实验结果|实验设计|消融实验|实验对比|实验|数据集|性能指标|benchmark|experiments?",re.I)
API_PRICE = re.compile(r"API\s*(?:调用|使用|服务|计费)?\s*(?:报价|价格|收费|计费|费用|定价)|(?:报价|价格|收费|计费|费用|定价)\s*API|\bAPI\s+(?:pricing|prices?|costs?)\b|\b(?:pricing|prices?|costs?)\s+API\b",re.I)
PRICE = re.compile(r"公开报价|价格|报价|收费标准|费用|定价|计费|pricing|price",re.I)
VERSION = re.compile(r"最新版本|最新版|当前版本|版本号|版本变化|版本差异|发行说明|更新日志|发布说明|版本|release notes|latest version|version",re.I)
PRODUCT = re.compile(r"电池容量|续航|规格参数|规格|参数|配置参数|型号|性能|发布日期|发布日|发布时间|尺寸|重量|分辨率|显存|内存|摄像头|保修|售后|官方文档|官方介绍|产品资料|规格表|specifications?|battery|release date",re.I)
PROFILE = re.compile(r"公开履历|公开生平|生平|代表作品|代表作|作品|公开成就|公开演讲|公开简介|人物简介|biography|public profile",re.I)
OFFICIAL_DOC = re.compile(r"官方文档|官方介绍|公开资料|官方网站|出处|原文链接|官方来源|来源|文档|官方说明|official documentation|official introduction|source",re.I)
VARIANT = re.compile(r"^(?:v\d{1,3}|v?\d{1,3}\.\d{1,3}(?:\.\d{1,3})?(?:[-.][A-Za-z0-9]+)?|\d{1,4}\s*(?:GB|TB|MB)|Pro Max|Pro|Ultra|Plus|Max|mini)$",re.I)
VERSION_IN = re.compile(r"(?<![A-Za-z0-9])v?\d{1,3}\.\d{1,3}(?:\.\d{1,3})?(?:[-.][A-Za-z0-9]+)?(?![A-Za-z0-9])",re.I)
PRONOUN_PREFIX = re.compile(r"^(?:(?:那|那么|然后|接着|再|关于|还有|这个|那个|这篇|那篇|该篇|这家|那家|该家|这款|那款|该款|这个公司|这家公司|这个机构|这家机构|该公司|该机构|这个产品|这款产品|这篇论文|该论文|它|其|该|他|她)(?:的)?\s*)+",re.I)
GENERIC = re.compile(r"^(?:它|其|他|她|这个|那个|哪(?:个|家|款|篇)|[这那该](?:个|家|款|篇)|[这那该](?:个|家|款|篇)?(?:公司|机构|产品|论文)|某(?:某|个|家|款|篇)?(?:公开|学术)?(?:公司|机构|产品|人物|论文)?|一篇(?:论文)?|公开|官方|主要|相关|完整|最新|当前|具体|公开机构|公开公司|公开论文|论文|资料|信息|内容|主题|问题|方法|实验|版本|产品|公司|机构|官网|联系方式|链接|入口|网站|网页|网址|官方链接|价格|人物|名字|地区|地址|附近|我|你|未知)$")
END = re.compile(r"(?:的)?(?:呢|吗|吧|怎么样|如何|是什么|是多少|有什么|有哪些|多少|可以吗)[？?!！。．.\s]*$")

@dataclass(frozen=True)
class ReferenceSlots:
    subject: str
    domain: str
    attribute: str
    variant: str = ""

def strip_lookup(text: str) -> str:
    s=LOOKUP_PREFIX.sub("",text.strip())
    return s.strip(" ，。？！、:：?!.")

def _normalized_attribute(text: str):
    """Return domain/attribute and only patterns that may be removed from the subject."""
    if CONTACT.search(text):
        return "institution","官方 联系方式",(CONTACT,WEBSITE)
    if WEBSITE.search(text):
        return "institution","官网",(WEBSITE,)
    if LOCATION.search(text):
        return "institution","公开 地址",(LOCATION,)
    if API_PRICE.search(text):
        return "pricing","API 价格",(API_PRICE,)
    if PRICE.search(text):
        return "pricing","价格",(PRICE,)
    if PAPER.search(text) or ("论文" in text):
        method=bool(METHOD.search(text));experiment=bool(EXPERIMENT.search(text))
        attr="论文"+(" 主要方法" if method else "")+(" 实验结果" if experiment else "")
        # DOI/source is an attribute; a DOI value remains a subject.
        if re.search(r"论文原文|原文链接|DOI|发表出处",text,re.I) and not re.search(r"10\.\d{4,9}/",text):
            attr="论文 原文 出处"
        return "paper",attr,(METHOD,EXPERIMENT)
    if VERSION.search(text):
        attr="最新版本 官方发布" if re.search(r"最新|当前|latest",text,re.I) else (
             "版本变化 发行说明" if re.search(r"变化|差异|更新|发行|发布|release",text,re.I) else "版本 官方发布")
        return "version",attr,(VERSION,)
    match=PRODUCT.search(text)
    if match:
        return "product",match.group(),(PRODUCT,)
    match=PROFILE.search(text)
    if match:
        return "profile",match.group(),(PROFILE,)
    match=OFFICIAL_DOC.search(text)
    if match:
        return "reference",match.group(),(OFFICIAL_DOC,)
    return "", "", ()

def reference_slots(text: str):
    """Parse explicit reference subject/attribute, retaining quoted paper titles."""
    body=strip_lookup(text)
    domain,attribute,patterns=_normalized_attribute(body)
    if not domain:
        if LOOKUP_PREFIX.match(text.strip()) and ORG_FORM.search(body) and not GENERIC.fullmatch(body):
            return ReferenceSlots(body,"institution","公开介绍")
        if LOOKUP_PREFIX.match(text.strip()) and re.search(r"诗人|作者|科学家|公开人物|教授|演员|歌手|作家|导演|运动员|院士",body):
            return ReferenceSlots(body,"profile","公开简介")
        return None
    quoted=re.search(r"《([^》]{2,160})》|[“\"]([^”\"]{2,160})[”\"]",body)
    if domain=="paper" and quoted:
        subject=quoted.group(1) or quoted.group(2)
    elif domain=="paper" and (doi:=re.search(r"\b10\.\d{4,9}/[A-Za-z0-9._;()/:-]+",body)):
        subject=doi.group(0).rstrip(".,;)")
    else:
        subject=body
        for pattern in patterns:
            subject=pattern.sub("",subject)
        if domain=="paper":
            # Only strip paper markers at start/end, not inside actual titles.
            subject=re.sub(r"^(?:某公开|公开|学术|研究)?(?:论文|文献|paper)\s*[:：]?\s*","",subject,flags=re.I)
            subject=re.sub(r"(?:的)?(?:论文原文|原文链接|论文|文献|发表出处)\s*$","",subject)
        subject=END.sub("",subject.strip())
        subject=re.sub(r"^(?:一下|有关|关于)\s*","",subject)
        subject=subject.strip(" 的，。？！、:：?!.")
    variant=""
    if domain in ("version","pricing","product"):
        if domain=="version":
            found=VERSION_IN.search(subject)
            if found:
                variant=found.group()
                subject=(subject[:found.start()]+subject[found.end():]).strip()
        else:
            found=re.search(r"(?<!\d)\d{1,4}\s*(?:GB|TB|MB)\b",subject,re.I)
            if found: variant=found.group();subject=(subject[:found.start()]+subject[found.end():]).strip()
    subject=subject.strip(" 的，。？！、:：?!.")
    if len(subject)<2 or GENERIC.fullmatch(subject):
        subject=""
    return ReferenceSlots(subject,domain,attribute,variant)

def public_lookup_signal(text: str) -> bool:
    """A user asking to look up a recognizable reference is asking for sources."""
    ref=reference_slots(text)
    if not ref or not ref.subject:
        return False
    return bool(LOOKUP_PREFIX.match(text.strip())
                or (ref.domain=="institution" and (WEBSITE.search(text) or OFFICIAL_SCOPE.search(text)))
                or (ref.domain=="version" and re.search(r"最新|当前|latest",text,re.I)))

def reference_followup(text: str) -> bool:
    body=text.strip().rstrip("。！？?!. ")
    if len(body)>50:
        return False
    stripped=PRONOUN_PREFIX.sub("",body).strip()
    ref=reference_slots(stripped)
    # A standalone attribute can extend a prior public subject, without turning
    # every ordinary technical question into a request to search the internet.
    return bool((ref and not ref.subject) or
                (stripped!=body and (ref or METHOD.search(stripped) or EXPERIMENT.search(stripped))) or
                VARIANT.fullmatch(END.sub("",stripped).strip()))

def contextual_reference(text: str):
    """Attribute/variant change on a prior subject; empty subject is intentional."""
    s=strip_lookup(text)
    stripped=PRONOUN_PREFIX.sub("",s).strip()
    had_pronoun=stripped!=s
    s=re.sub(r"^(?:这方面的|具体的|主要的|相关的|核心的|研究中的)","",stripped).strip()
    s=END.sub("",s).strip(" 的")
    if VARIANT.fullmatch(s):
        return ReferenceSlots("","","",s)
    change=re.fullmatch(r"(v?\d{1,3}(?:\.\d{1,3}){1,2})(?:的)?(?:变化|更新|改动|新特性|区别|发布说明)",s,re.I)
    if change:return ReferenceSlots("","version","版本变化 发行说明",change.group(1))
    # A naked method/experiment request is paper-typed when anchor is paper.
    if (had_pronoun and (METHOD.search(s) or EXPERIMENT.search(s))) or METHOD.fullmatch(s) or EXPERIMENT.fullmatch(s) or re.fullmatch(r"(?:主要|具体|相关|核心|消融|对比)?(?:方法|实验|实验表现|实验结果|实验设计|数据集|性能指标)",s) or (METHOD.search(s) and EXPERIMENT.search(s)):
        return ReferenceSlots("","paper","论文"+(" 主要方法" if METHOD.search(s) else "")+(" 实验结果" if EXPERIMENT.search(s) else ""))
    ref=reference_slots(s)
    if ref and had_pronoun:
        return ReferenceSlots("",ref.domain,ref.attribute,ref.variant)
    return ref

def query_for(ref: ReferenceSlots) -> str:
    return " ".join(x for x in (ref.subject,ref.variant,ref.attribute) if x)
