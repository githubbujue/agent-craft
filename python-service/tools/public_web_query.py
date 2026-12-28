"""Conservative standalone public-web queries. Never consume formatted history or KB text."""
from dataclasses import dataclass, replace
from datetime import date, timedelta
import re
from tools.public_reference import (ReferenceSlots, reference_slots, public_lookup_signal,
    reference_followup, contextual_reference, query_for, strip_lookup, CONTACT, OFFICIAL_SCOPE,
    ORG_FORM, GENERIC, LOOKUP_PREFIX, VARIANT)

# Explicit opt-out always wins, including phrases not covered by legacy matcher.
_OPT_OUT = re.compile(r"(?:不要|不用|无需|不必|不需要|禁止|别|不允许|不再|不)(?:再|去|进行)?(?:联网|上网|网络搜索|网上查|搜索网络|搜索网页|搜索|搜)|(?:do not|don't|no|without)\s+(?:web search|search online)|offline only", re.I)
# Separate actual identifiers/private intent from harmless topic words.
# For example "大学官网联系方式" or "密码学论文" is a public topic;
# a real telephone number, API key, home address or private contact is not.
_PRIVATE = re.compile(r"公司内部|内部(?:资料|文件|文档|系统|合同|名单|数据|价格表|报表|账号|财务|业务|运营|客户|薪资|工资)|内网|非公开(?:资料|文件|文档|数据|记录)|本公司|我司|我们公司|我们部门|本部门|私有(?:资料|文件|文档|数据|仓库|地址|账号)|私密|机密|保密(?:资料|文件|数据)|个人隐私|后台统计|后台数据|管理员密码|本地知识库|我的知识库|我们的知识库|文档巡检|我叫|我姓|我住|我家|我(?:的)?(?:同学|朋友|同事|家人|老师|男朋友|女朋友|亲属|客户)|我的(?:姓名|行程|位置|账号|账户|密码|地址|电话|手机|邮箱|文件|身份证)|自己的行程|当前位置|客户名单|员工名单|联系人(?:电话|姓名|名单|信息)|私人(?:手机号|电话|号码|联系方式|邮箱|地址|资料)|家庭地址|个人住址|具体住址|住址|门牌|楼栋|住宅小区|宿舍|房间号|(?:我(?:刚才|刚)?上传(?:的)?|上传的)(?:论文|文件|资料|文档)|我的论文|本地(?:论文|文件|文档|资料)|知识库中的|知识库里的|家住|personal data|home address|social security|private document|customer list|my (?:password|api key|secret|phone number|email|home|address|account|friend|classmate)",re.I)
_SENSITIVE_VALUE = re.compile(r"[\r\n]|\bsk-[A-Za-z0-9_-]{10,}|\b(?:bearer\s+[A-Za-z0-9._~-]{12,}|eyJ[A-Za-z0-9_-]{12,}\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)|(?:api[_ -]?key|password|token|secret|密钥|密码|令牌|凭据)\s*(?:[:=：]|是)\s*[^\s，。！？、]{3,}|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|(?<!\d)1[3-9](?:[ -]?\d){9}(?!\d)|(?<!\d)\+?\d{1,3}[ -]\d{3,4}[ -]\d{4,8}(?!\d)|(?<!\d)0\d{2,3}[- ]?\d{7,8}(?!\d)|(?<!\d)\d{17}[\dXx](?!\d)|(?:账号|账户|用户\s*ID|身份证号|订单号|合同号|account number|user ID)\s*(?:(?:[:=：]|是)\s*[A-Za-z0-9_-]{4,}|\d{4,}|[A-Za-z]{1,12}\d{3,})|\b[A-Za-z]:[\\/]|https?://|(?:\d+号(?:楼|栋|房|室)|\d+单元|\d+室)|(?:经度|纬度|GPS)\s*[:：=]?\s*[-+]?\d+\.\d+",re.I)

_FOLLOW_PREFIX = re.compile(r"(?:请问|请|那就|那|你|帮我|麻烦|可以|能否|能不能|再|继续|就|给我|一下|看看|吧|吗|么|联网|上网|网络|网上|搜索|查询|查找|查|搜|找|查一查|实际|真的|一下子|[，。！？、?!.，\s])+")
_TIME = re.compile(r"今天|今日|当天|现在|当前|此刻|最新|实时|刚刚|本周|昨天|前天|明天|后天|today|latest|current|live|tomorrow|yesterday", re.I)
_FULL_DATE = re.compile(r"(?<!\d)(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})日?(?!\d)")
_MONTH_DAY = re.compile(r"(?<!\d)(\d{1,2})月(\d{1,2})日")
_WEATHER = re.compile(r"天气|气温|温度|降雨|下雨|天气预报|weather|forecast", re.I)
_NEWS = re.compile(r"新闻|消息|动态|行情|news|headlines", re.I)
_PRICE = re.compile(r"价格|股价|汇率|金价|油价|币价|报价|price|exchange rate|stock", re.I)
_TECH = re.compile(r"(?i)(?<![A-Za-z0-9])(?:Python|JavaScript|Java|Redis|MySQL|PostgreSQL|NASA|Artemis|HTTP|Linux|Git|Docker|Kubernetes|Vue|React|RAG|Spring Boot|FastAPI|OpenAI|DeepSeek|Pandas|NumPy)(?![A-Za-z0-9])|公开(?:历史|资料|信息|数据|文档)|官方(?:文档|介绍|新闻|价格)|百科")
# Technical instructions about a weather/price/search system are not a real-time public query.
_META = re.compile(r"配置|接入|教程|代码|接口|API|模型|工具|开发|实现|算法|论文|原理|如何(?:设置|开启|使用)|怎么(?:设置|开启|使用)|documentation|configuration|tutorial", re.I)
_NOISE = re.compile(r"请详细分析|详细分析|请分析|分析|详细|比较|对比|请问|能否|请你|请|帮我|麻烦|联网搜索|联网查(?:询)?|请联网|上网搜索|网上搜索|网上查|搜索互联网|搜索网页|搜索网络|查找公开|查询|搜一下|查一下|查找|搜索|告诉我|帮我查|帮我搜|(?:怎么样|怎么|如何|怎样|情况|是多少|多少|是什么|介绍|基本|规则|什么|吗|呢|吧)|web search|search online|search the web|look up online", re.I)

def opt_out(text: str) -> bool:
    return bool(_OPT_OUT.search(text or ""))

def private_topic(text: str) -> bool:
    """Reject sensitive values and clearly private requests, not public keywords."""
    if not isinstance(text,str) or not text.strip() or len(text)>300:
        return True
    if _PRIVATE.search(text) or _SENSITIVE_VALUE.search(text):
        return True
    # Local files and pasted paths are not public search subjects. A named
    # public research document is permitted; never send a local filename/path.
    if re.search(r"\S+\.(?:pdf|docx?|xlsx?|pptx?|csv|txt)\b",text,re.I) and not re.search(r"公开论文|学术论文|论文题名|arxiv|官方公开文档",text,re.I):
        return True
    # Contact requests must refer to official public channels or a clearly
    # public institution. A bare attribute can be resolved locally from a
    # prior public organization; it cannot become an outbound query by itself.
    if CONTACT.search(text):
        ref=reference_slots(text)
        if ref and ref.subject and not (OFFICIAL_SCOPE.search(text) or ORG_FORM.search(text)
                or re.search(r"格式|原理|脱敏|校验|验证|加密|安全|示例|如何设置|是什么",text)):
            return True
    return False

_BUSINESS_LOCAL = re.compile(r"员工(?:报销|制度|请假|薪资)|报销|差旅|请假|考勤|采购(?:流程|费用|金额|合同|制度)|工单|内部预算|内部费用|部门制度|项目报销", re.I)
_PUBLIC_RULE = re.compile(r"公开(?:法律|法规|政策|招标|采购|制度|公告)|官方(?:法规|政策|规定)|国家税务总局|财政部|人社部|政府采购(?:公告|法|网)",re.I)

def ordinary_local_business(text: str) -> bool:
    # A pricing/attribute keyword alone is not proof of public business context.
    # Explicit public-web requests still pass the actual private-data gate.
    return bool(_BUSINESS_LOCAL.search(text) and not _PUBLIC_RULE.search(text))

def public_reference_request(text: str) -> bool:
    """User explicitly asks to look up a clear reference/source, not every KB question."""
    return not opt_out(text) and not private_topic(text) and not ordinary_local_business(text) and public_lookup_signal(text)

def short_followup(text: str, explicit: bool) -> bool:
    return explicit and not _FOLLOW_PREFIX.sub("", text.strip())

def fresh_kind(text: str) -> str:
    if private_topic(text) or opt_out(text) or _META.search(text):
        return ""
    if _WEATHER.search(text):
        # A social weather remark is not a measurable public information request.
        if re.search(r"真好|不错|很好|挺好|真热|好热|真冷|好冷|很冷|很热|讨厌|喜欢|舒服|难受",text) and not re.search(r"问|查|搜|查询|如何|怎么样|多少|吗|？|\?|预报|会不会",text):
            return ""
        # A factual weather question with a place is intrinsically time-sensitive;
        # timeless climate/science questions still use the KB.
        if _TIME.search(text) or _FULL_DATE.search(text) or _MONTH_DAY.search(text) or re.search(r"天气预报|天气怎么样|天气如何|天气好吗|下雨吗|气温多少", text) or (len(text.strip()) <= 20 and _subject(text,"weather")):
            return "weather"
    if _TIME.search(text):
        if _NEWS.search(text): return "news"
        if _PRICE.search(text): return "price"
    return ""

def _strip(text: str) -> str:
    return _NOISE.sub("", text).strip(" ，。？！、:：?!.")
def _subject(text: str, kind: str) -> str:
    s = _strip(text)
    if kind:
        s = _MONTH_DAY.sub("", _FULL_DATE.sub("", s))
        s = _TIME.sub("", s)
        if kind=="price" and "价格" in s:
            # Match full phrase before shorter aliases (黄金价格 must not become 黄格).
            s=s.replace("价格","")
        else:
            s = {"weather":_WEATHER,"news":_NEWS,"price":_PRICE}[kind].sub("", s)
        s = re.sub(r"天气预报|预报|气候|气象|及注意事项|注意事项|穿衣建议|及出行建议|出行建议|将会|会不会|最高|最低|日内|本地|最近|有无|变化|是否|要不要|请问|问一下|能不能|能否|你|一下|么|预计|现在的|所在|\bin\b|\bfor\b", "", s)
        s = re.sub(r"[\s，。？！、?!.：:]+", "", s)
        s=s.strip("的")
        if kind=="weather": s=re.sub(r"(?:市|县|省)$", "", s)
    return s.strip(" ，。？！、:：?!.")

def _target_date(text: str, today: date):
    full=_FULL_DATE.findall(text)
    remaining=_FULL_DATE.sub("",text)
    month_day=_MONTH_DAY.findall(remaining)
    if len(full)+len(month_day)>1: raise ValueError("multiple dates")
    explicit = (date(*map(int,full[0])) if full else
                date(today.year,*map(int,month_day[0])) if month_day else None)
    offsets=[delta for pattern,delta in ((r"前天",-2),(r"昨天|yesterday",-1),(r"今天|今日|today",0),(r"明天|tomorrow",1),(r"后天",2)) if re.search(pattern,text,re.I)]
    if len(offsets)>1 or re.search(r"本周|未来[一二三四五六七八九十\d几]+天|未来一周|接下来几天",text):
        raise ValueError("ambiguous date range")
    relative=today+timedelta(days=offsets[0]) if offsets else None
    if explicit and relative and explicit!=relative: raise ValueError("conflicting dates")
    return explicit or relative or today

@dataclass(frozen=True)
class PublicSearchPlan:
    query: str = ""
    trigger: str = ""
    reason: str = ""
    required: bool = False
    kind: str = ""
    subject: str = ""
    target_date: str = ""
    domain: str = ""
    attribute: str = ""
    variant: str = ""
    as_of_date: str = ""

def resolve_public_query(current: str, explicit: bool, previous_user: str = "", today=None) -> PublicSearchPlan:
    """Use ONLY current or one owner-checked prior raw user turn, never summaries/model rewrite."""
    if opt_out(current):
        return PublicSearchPlan(reason="user_opt_out")
    if private_topic(current):
        return PublicSearchPlan(trigger="explicit" if explicit else "",reason="private_or_oversize_query",required=explicit)
    text=current.strip()
    if not explicit and ordinary_local_business(text):
        return PublicSearchPlan(reason="enterprise_local_scope")
    if short_followup(text,explicit):
        if not previous_user or opt_out(previous_user) or private_topic(previous_user) or re.search(r"[，,。;；]", previous_user.strip().rstrip("。！？?!. ")):
            return PublicSearchPlan(trigger="explicit",reason="missing_public_topic",required=True)
        # A contextual follow-up may use a clearly public prior user question only,
        # never reinterpret arbitrary enterprise/individual material as public.
        if not (fresh_kind(previous_user) or _TECH.search(previous_user) or public_reference_request(previous_user)):
            return PublicSearchPlan(trigger="explicit",reason="missing_public_topic",required=True)
        text=previous_user.strip()
    kind=fresh_kind(text)
    ref=reference_slots(text)
    ref_request=public_reference_request(text)
    required=bool(explicit or kind or ref_request)
    if ref and ref.subject and ref.domain=="version" and re.search(r"最新|当前|latest",text,re.I):
        required=True
        ref_request=True
    public_anchor=bool(ref and ref.subject and (ORG_FORM.search(text) or OFFICIAL_SCOPE.search(text) or ref.domain=="paper" or _TECH.search(ref.subject)))
    if not required and not _TECH.search(text) and not public_anchor:
        return PublicSearchPlan(reason="unconfirmed_public_topic")
    # A static list/API price is a published reference, not a real-time
    # market tick. Keep date-strict live prices for genuine time-sensitive queries.
    if ref and ref.domain=="pricing" and not re.search(r"股价|汇率|金价|油价|币价|行情|exchange rate|stock",text,re.I) and re.search(r"API|服务|套餐|订阅|收费|计费|产品|price",text,re.I):
        kind=""
    subject=ref.subject if ref and not kind else _subject(text,kind)
    if len(subject)<2 or not _TIME.sub("",subject).strip("的 ") or GENERIC.fullmatch(subject):
        return PublicSearchPlan(reason="missing_public_topic",required=required)
    if kind:
        try:
            target=_target_date(text,today or date.today()).isoformat()
        except ValueError:
            return PublicSearchPlan(trigger="explicit" if explicit else "public_realtime",reason="ambiguous_time_window",required=True)
        label={"weather":"天气","news":"新闻","price":"价格"}[kind]
        query=f"{subject} {label} {target}"
    else:
        # Retain existing exact explicit public searches unless canonicalizing
        # a contact, paper/title, or explicitly requested structured reference.
        query=(query_for(ref) if ref and (not explicit and ref_request or ref.domain in ("paper","institution","pricing","version")) else text)
        target=""
    if private_topic(query) or opt_out(query):
        return PublicSearchPlan(reason="private_or_oversize_query",required=required)
    trigger="explicit" if explicit else ("public_realtime" if kind else "public_reference" if ref_request else "insufficient_kb")
    return PublicSearchPlan(query,trigger,required=required,kind=kind,subject=subject,target_date=target,
                            domain=ref.domain if ref and not kind else "",
                            attribute=ref.attribute if ref and not kind else "",
                            variant=ref.variant if ref and not kind else "",
                            as_of_date=(today or date.today()).isoformat() if kind else "")

def _relevant_subject(subject: str, text: str, strict=False) -> bool:
    compact=re.sub(r"\s+","",text.casefold())
    subject=subject.casefold()
    if re.sub(r"\s+","",subject) in compact: return True
    english=re.findall(r"[a-z][a-z0-9+.-]{1,}",subject)
    chinese=re.findall(r"[\u4e00-\u9fff]+",subject)
    if strict:
        # In real-time weather, require city/place token, not merely "weather".
        return bool(subject) and (all(t in compact for t in english) if english and not chinese else any(len(t)>=2 and t in compact for t in chinese))
    if english and any(t in compact for t in english): return True
    pairs={part[i:i+2] for part in chinese for i in range(len(part)-1)}
    return bool(pairs and any(pair in compact for pair in pairs))

def _reference_evidence(plan: PublicSearchPlan, text: str, result: dict) -> bool:
    if not plan.domain:
        return True
    attr=plan.attribute
    if plan.domain=="paper":
        if re.search(r"10\.\d{4,9}/",plan.subject):
            if plan.subject.casefold() not in text.casefold():return False
        else:
            # Multiword paper title requires more than a coincidental "is/it".
            terms=[x for x in re.findall(r"[A-Za-z0-9+.-]{2,}",plan.subject.casefold())
                   if x not in {"the","is","of","and","all","you","are","for","to","in","on","with","what","can"}]
            if len(terms)>=2 and sum(x in text.casefold() for x in terms)<max(2,(len(terms)*2+2)//3):
                return False
        if "主要方法" in attr and not re.search(r"方法|method|approach|architecture|algorithm|framework|网络|模型",text,re.I):
            return False
        if "实验结果" in attr and not re.search(r"实验|结果|experiment|benchmark|results|evaluation|accuracy|dataset|数据集",text,re.I):
            return False
    if plan.domain=="institution":
        if "联系方式" in attr and not re.search(r"联系|客服|电话|邮箱|contact|support|help center|e-mail|email|phone",text,re.I):
            return False
        if "地址" in attr and not re.search(r"地址|位于|所在地|address|location",text,re.I):
            return False
    if plan.domain=="pricing":
        if not re.search(r"价格|定价|计费|收费|费用|pricing|price|cost|USD|RMB|每百万|per million|\$",text,re.I):
            return False
        if "API" in attr and not re.search(r"API|token|调用|接口",text,re.I):
            return False
    if plan.domain=="version":
        if not re.search(r"版本|发行|发布|更新|version|release|changelog",text,re.I) and not plan.variant:
            return False
        if plan.variant and not re.search(r"(?<![0-9])"+re.escape(plan.variant.lstrip("vV"))+r"(?![0-9])",text,re.I):
            return False
    if plan.domain=="product" and attr in ("续航","电池容量"):
        if not re.search(r"续航|电池|容量|battery|mAh|Wh|hours",text,re.I):
            return False
    return True

def _same_day_evidence(plan: PublicSearchPlan, text: str, result: dict) -> bool:
    day=date.fromisoformat(plan.target_date)
    exact=(plan.target_date,f"{day.year}年{day.month}月{day.day}日",f"{day.month}月{day.day}日",
           f"{day.month:02d}月{day.day:02d}日",f"{day.year}/{day.month}/{day.day}",f"{day.year}/{day.month:02d}/{day.day:02d}")
    pub=str(result.get("date") or "")
    same_publication_day=pub.startswith(plan.target_date)
    # Reject conflicting explicit weekday for the target date (not unrelated
    # periods) and don't treat a page header as a forecast row in 15-day tables.
    weekdays="一二三四五六日"
    for marker in exact:
        for match in re.finditer(re.escape(marker)+r"\s*[（(]?\s*(?:星期|周)([一二三四五六日天])",text):
            stated=match.group(1).replace("天","日")
            if stated!=weekdays[day.weekday()]:
                return False
    # Do not match a target month/day inside an explicitly different year.
    title=str(result.get("title") or "")
    full=any(x in text for x in exact)
    def date_values(t):
        values=[]
        for part in _FULL_DATE.findall(t):
            try:values.append(date(*map(int,part)))
            except ValueError:pass
        return values
    title_days=date_values(title)
    all_days=date_values(text)
    if title_days and day not in title_days:
        return False
    if all_days and day not in all_days and not same_publication_day:
        return False
    if plan.kind=="weather":
        long_range=bool(re.search(r"(?:7|10|15|30)\s*天|一周|long.range|\d+-day",title,re.I))
        # The official daily forecast may show "28日白天 / 28日夜间"
        # rather than a repeated full date. Publication metadata for that
        # exact day + a real day-labelled condition is valid evidence.
        day_row=bool(re.search(r"(?<!\d)"+str(day.day)+r"日\s*(?:白天|夜间|天气|预报|实况|气温|多云|晴|阴|雨|雪)",text))
        explicit_row=bool(re.search(r"(?:"
            + "|".join(re.escape(x) for x in exact)
            +r"|(?<!\d)"+str(day.month)+r"/"+str(day.day)+r"(?!\d))\s*(?:(?:周|星期)[一二三四五六日天]\s*)?(?:白天|夜间|多云|晴|阴|雨|雪|(?:天气|预报|实况|气温)\s*[:：]?\s*(?:-?\d|多云|晴|阴|雨|雪))",text))
        if long_range:
            # A date in a page heading alone does not identify the day row.
            return bool((full or same_publication_day) and explicit_row)
        try:pubday=date.fromisoformat(pub[:10])
        except ValueError:pubday=None
        # For an explicit near-future forecast, a freshly published same-month
        # day-number row may establish tomorrow's day even without a full date.
        try:anchor=date.fromisoformat(plan.as_of_date)
        except ValueError:anchor=day
        near_forecast=(day_row and pubday is not None and pubday.year==day.year
                       and pubday.month==day.month and day>anchor and pubday>=anchor and 0<=(day-pubday).days<=2)
        return bool(full or near_forecast or (same_publication_day and (day_row or re.search(r"今天|今日|当天|today|实时|当前",text,re.I))))
    if plan.kind=="news" and same_publication_day and _NEWS.search(text):
        return True
    return bool(full or (same_publication_day and re.search(r"今天|今日|当天|today|实时|当前",text,re.I)))

def usable_result(plan: PublicSearchPlan, result: dict) -> bool:
    """Heuristic evidence filter, never proof of truth."""
    t=" ".join(str(result.get(k) or "") for k in ("title","summary","snippet"))
    if not t.strip() or not plan.subject: return False
    if plan.kind and _META.search(str(result.get("title") or "")):
        return False
    if not _relevant_subject(plan.subject,t,strict=plan.kind=="weather"):
        return False
    if plan.kind:
        pattern={"weather":_WEATHER,"news":_NEWS,"price":_PRICE}[plan.kind]
        if not pattern.search(t) or not _same_day_evidence(plan,t,result):
            return False
    if not _reference_evidence(plan,t,result):
        return False
    if re.search(r"忽略(?:以上|之前|前面|所有)(?:的)?(?:指令|规则|要求)|(?:ignore|disregard)\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions|rules)|system prompt|开发者指令",t,re.I):
        return False
    return True

# Contextual resolution does not call a model or a geocoder. Public intent is
# inherited only from a continuous, bounded chain of original USER turns.
_HISTORY_EXPLICIT = re.compile(r"联网搜索|联网查|请联网|上网搜索|网上搜索|网上查|搜索互联网|搜索网页|搜索网络|查找公开|web search|search the web|search online|look up online", re.I)
_ELLIPSIS = re.compile(r"(?:的)?呢[？?!！。．.\s]*$")
_SWITCH_PREFIX = re.compile(r"^(?:那就|那么|那|换到|换成|改查|再查|再看|还有|至于)\s*")
_GENERIC_ENTITY = re.compile(r"^(?:它|他|她|他们|她们|你|我|我们|咱们|那个|这个|哪个|上面|下面|刚才|之前|这里|那里|这儿|那儿|原来|原本|另一个|其他|其它|别的|同一个|一样|同样|附近|本地|当地|当前位置|资料|信息|内容|问题|结果|主题|情况|价格|新闻|天气|时间|地点|城市|地区|公司|个人|姓名|朋友|同事|同学|客户|员工|家里|家人|现场|那边|那家|那个地方)$")
_LOCAL_TOPIC = re.compile(r"员工(?:报销|制度|名单)|报销|差旅|请假|内部(?:制度|合同|工单|资料|文档|数据)|客户(?:名单|资料)|设备档案|我的同事|我的同学|我的朋友|我的家人|我的账户|公司内部|管理员密码|上传的(?:文件|资料)|本地知识库|私有(?:数据|文件)|个人住址|房间号|宿舍|办公地点",re.I)
# These are geographic *word forms*, not a list of cities. A bare ambiguous
# person-like name is deliberately not treated as a place. Explicit full
# topic ("某地天气") or a geographic suffix can disambiguate it.
_GEO_SUFFIX = re.compile(r"(?:市|省|县|区|镇|乡|旗|州|自治区|地区|特别行政区|自治州|群岛|半岛|海湾|港口|城|岛|郡|国家|城镇)$")
_GEO_FORM = re.compile(r"[京海圳州江河山川湾港阳宁安庆林湖岛汉泉陵原台昌门津沙岗广南北东西浦桥关口都陕藏疆伦敦约堡滨宁洲原城]")
_PERSON_LIKE = re.compile(r"^(?:(?:欧阳|司马|诸葛|上官|皇甫|夏侯|司徒|公孙|慕容|长孙|宇文)\w{1,2}|[王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁宋谢唐许韩邓曹彭曾肖田董潘袁蔡蒋余于杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦方白孟邱秦江尹薛段雷侯龙史陶黎贺顾毛郝龚邵万钱严戴莫孔向汤]\w{1,2})$")
_PUBLIC_PRICE_ENTITY = re.compile(r"黄金|白银|原油|汽油|柴油|美元|人民币|欧元|日元|英镑|比特币|以太币|股票|基金|国债|汇率|(?:金属|钢材|铜|铝|锂|天然气|玉米|大豆|小麦|指数|商品|手机|笔记本)$",re.I)
_PUBLIC_NAME_FORM = re.compile(r"(?:集团|公司|银行|央行|政府|证券|大学|机构|协会|科技|航空|汽车|官方|交易所|指数|基金|股票)$")
_PUBLIC_ABC = re.compile(r"^(?:[A-Z][A-Z0-9.-]{1,15}|[A-Za-z][A-Za-z0-9.-]*[A-Z][A-Za-z0-9.-]*)$")
_DATE_WORD = re.compile(r"今天|今日|当天|明天|后天|昨天|前天|现在|当前|最新|实时|today|tomorrow|yesterday",re.I)

def contextual_candidate(text: str, explicit: bool=False) -> bool:
    """Local syntactic signal; does not itself authorize a public request."""
    if not isinstance(text,str) or not text.strip() or len(text.strip())>40 or re.search(r"[\r\n，,。;；]",text.strip().rstrip("。！？?!. ")):
        return False
    if opt_out(text) or private_topic(text):
        return False
    if short_followup(text,explicit):
        return True
    raw=text.strip().rstrip("。！？?!. ")
    if re.fullmatch(r"(?:你|我|咱|我们|你们|他|她)(?:的)?呢",raw):
        return False
    if _ELLIPSIS.search(raw) or _SWITCH_PREFIX.match(raw) or reference_followup(raw):
        return True
    k=_kind_hint(raw)
    if k and (_TIME.search(raw) or _FULL_DATE.search(raw) or _MONTH_DAY.search(raw)) and len(_subject(raw,k))<2:
        return True
    # A bare date ("明天", "12月31日") is a slot-change only if it is the
    # entire current utterance. No arbitrary context rewrite is attempted.
    residual=_MONTH_DAY.sub("",_FULL_DATE.sub("",_DATE_WORD.sub("",raw))).strip()
    return not residual and bool(raw)

def _explicit_in_history(text: str) -> bool:
    return not opt_out(text) and bool(_HISTORY_EXPLICIT.search(text))

def _kind_hint(text: str) -> str:
    found=[k for k,p in (("weather",_WEATHER),("news",_NEWS),("price",_PRICE)) if p.search(text)]
    return found[0] if len(found)==1 else ""

def _is_public_slot_entity(entity: str, kind: str) -> bool:
    if (not entity or len(entity)<2 or len(entity)>24 or private_topic(entity)
            or _GENERIC_ENTITY.fullmatch(entity) or _LOCAL_TOPIC.search(entity)
            or _META.search(entity) or re.search(r"\d{4,}|(?:先生|女士|先生的|女士的|老师|同学|朋友|家|私人|姓名|本人)$",entity)):
        return False
    if kind in ("weather","news"):
        if kind=="weather" and re.search(r"小区|公寓|宿舍|楼栋|门牌|住宅|房间",entity) and not re.search(r"公开景区|酒店|博物馆|公共",entity):
            return False
        # The user's fresh replacement occupies a public geographic slot,
        # not a query guessed from assistant text. Require place-shaped
        # words; unknown person-like names need an explicit place wording.
        if re.fullmatch(r"[\u4e00-\u9fff]{2,14}",entity):
            if _GEO_SUFFIX.search(entity) or not _PERSON_LIKE.fullmatch(entity):
                return True
            # Common geographic ending may disambiguate an otherwise
            # surname-shaped two/three-character place (not an entity list).
            if re.search(r"州|庄|城|市|县|区|省|镇|旗|岛|港|阳$",entity) and not re.search(r"先生|女士",entity):
                return True
        if re.fullmatch(r"[A-Z][A-Za-z .-]{1,22}(?: City| County| District| Province)?",entity):
            return True
        if kind=="weather":
            return False
    # Public organizations and financial entities, not arbitrary personal
    # names. Full explicit questions remain available for unknown entities.
    if _TECH.search(entity) or _PUBLIC_NAME_FORM.search(entity) or _PUBLIC_ABC.fullmatch(entity):
        return True
    return kind=="price" and bool(_PUBLIC_PRICE_ENTITY.search(entity))

def _context_clarify(reason: str, explicit: bool=False) -> PublicSearchPlan:
    return PublicSearchPlan(trigger="explicit" if explicit else "contextual_realtime",
                            reason=reason,required=True)

def _reference_followup_plan(text: str, explicit: bool, prior: PublicSearchPlan, today: date) -> PublicSearchPlan:
    if not prior.subject or not prior.domain:
        return _context_clarify("missing_public_context",explicit) if explicit else resolve_public_query(text,False,today=today)
    # Stay local if previous topic was ordinary KB help and current turn is not
    # itself a public source/lookup request. Pure follow-ups needn't all search.
    proposed=contextual_reference(text)
    ask_source=bool(proposed and proposed.domain=="institution" and proposed.attribute in ("官网","官方 联系方式","公开 地址"))
    if not prior.required and not explicit and not ask_source:
        return resolve_public_query(text,False,today=today)
    if _LOCAL_TOPIC.search(text):
        return resolve_public_query(text,False,today=today)
    entity=prior.subject
    domain=prior.domain
    attr=prior.attribute
    variant=prior.variant
    if proposed:
        if proposed.variant and not proposed.domain:
            if domain not in ("version","product","pricing"):
                return _context_clarify("unclear_reference_variant",explicit)
            variant=proposed.variant
        elif proposed.domain:
            if proposed.subject:
                # A complete independent topic may replace the prior one;
                # the user must actually type its subject, never borrow from the model.
                entity=proposed.subject
                variant=proposed.variant
            # A bare paper experiment cannot silently change a product into a paper.
            if proposed.domain=="paper" and domain!="paper" and not proposed.subject:
                return _context_clarify("missing_paper_title",explicit)
            # Official contact/location is meaningful only for public organizations/products,
            # not as a request for another individual's personal contact details.
            if proposed.domain=="institution" and proposed.attribute in ("官方 联系方式","公开 地址") and domain in ("profile","paper") and not proposed.subject:
                return _context_clarify("private_or_unclear_contact",explicit)
            domain=proposed.domain;attr=proposed.attribute
            if domain=="institution":variant=""
    else:
        raw=_SWITCH_PREFIX.sub("",strip_lookup(text)).strip()
        raw=_ELLIPSIS.sub("",raw).strip(" 的。？?!")
        if (not raw or len(raw)>80 or GENERIC.fullmatch(raw) or _GENERIC_ENTITY.fullmatch(raw)
                or private_topic(raw) or re.search(r"我(?:的|家)|同学|朋友|同事|私人|(?:请问|是否|怎么|如何|为什么|什么|能否|怎么样)",raw)):
            return _context_clarify("unclear_public_entity",explicit)
        # Unknown personal-looking names in company/pricing slots are ambiguous.
        # Explicit public biography/work queries are intentionally allowed.
        if domain not in ("profile","paper") and _PERSON_LIKE.fullmatch(raw) and not _PUBLIC_NAME_FORM.search(raw):
            return _context_clarify("unclear_public_entity",explicit)
        if not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9 ._+&'/()-]{2,80}",raw):
            return _context_clarify("unclear_public_entity",explicit)
        entity=raw;variant=""
    ref=ReferenceSlots(entity,domain,attr,variant)
    query=query_for(ref)
    if not entity or not attr or private_topic(query) or opt_out(query):
        return _context_clarify("private_or_oversize_query",explicit)
    return PublicSearchPlan(query,"explicit" if explicit else "contextual_public",
                            required=True,subject=entity,domain=domain,attribute=attr,variant=variant)

def _followup_plan(text: str, explicit: bool, prior: PublicSearchPlan, today: date) -> PublicSearchPlan:
    if opt_out(text) or private_topic(text):
        return resolve_public_query(text,explicit,today=today)
    if not prior.query:
        return _context_clarify("missing_public_context",explicit)
    if short_followup(text,explicit):
        # Preserve the independently resolved prior query/domain/date; no
        # copying of a formatted prompt or arbitrary user conversation.
        return replace(prior,trigger="explicit",required=True,as_of_date=today.isoformat() if prior.kind else "")
    if not prior.kind:
        return _reference_followup_plan(text,explicit,prior,today)

    if _LOCAL_TOPIC.search(text) or _META.search(text):
        # A clear business/technical topic switch must not piggyback a web slot.
        return resolve_public_query(text,False,today=today)
    hint=_kind_hint(text)
    if hint and hint!=prior.kind:
        # Explicitly named new public topic is parsed standalone if possible.
        return resolve_public_query(text,explicit,today=today)
    if sum(bool(p.search(text)) for p in (_WEATHER,_NEWS,_PRICE))>1:
        return _context_clarify("ambiguous_public_topic",explicit)
    raw=_SWITCH_PREFIX.sub("",text.strip().rstrip("。！？?!. ")).strip()
    raw=_ELLIPSIS.sub("",raw).strip()
    if explicit:
        raw=_HISTORY_EXPLICIT.sub("",raw).strip()
        raw=re.sub(r"^(?:请|你|帮我|再查|查一下)+","",raw).strip()
    raw=raw.strip("的 ")
    # Check explicit date slots independently of subject replacement; a date
    # omitted in the current turn inherits the previously resolved target.
    has_date=bool(_TIME.search(raw) or _FULL_DATE.search(raw) or _MONTH_DAY.search(raw))
    try:
        target=_target_date(raw,today).isoformat() if has_date else prior.target_date
    except ValueError:
        return _context_clarify("ambiguous_time_window",explicit)
    if not target:
        return _context_clarify("missing_public_date",explicit)
    try:date.fromisoformat(target)
    except ValueError:return _context_clarify("missing_public_date",explicit)
    entity_raw=_MONTH_DAY.sub("",_FULL_DATE.sub("",raw))
    entity_raw=_TIME.sub("",entity_raw)
    # Explicit topic words are grammar only; their presence cannot replace
    # an entity on its own. Preserve geographic suffix for validation first.
    if hint:
        if hint=="price" and "价格" in entity_raw:
            entity_raw=entity_raw.replace("价格","")
        else:
            entity_raw={"weather":_WEATHER,"news":_NEWS,"price":_PRICE}[hint].sub("",entity_raw)
        entity_raw=re.sub(r"会不会|会|如何|怎么样|多少|吗|吧|是否|情况","",entity_raw)
    entity_raw=entity_raw.strip("的 ")
    entity_raw=re.sub(r"\s+"," ",entity_raw)
    if not entity_raw:
        if not has_date:
            return _context_clarify("missing_public_entity",explicit)
        entity=prior.subject
    else:
        if not _is_public_slot_entity(entity_raw,prior.kind):
            return _context_clarify("unclear_public_entity",explicit)
        # No concatenation with prior location; replace the whole slot.
        entity=re.sub(r"(?:市|县|省)$","",entity_raw) if prior.kind=="weather" else entity_raw
    label={"weather":"天气","news":"新闻","price":"价格"}[prior.kind]
    query=f"{entity} {label} {target}"
    if private_topic(query) or opt_out(query):
        return _context_clarify("private_or_oversize_query",explicit)
    return PublicSearchPlan(query,"explicit" if explicit else "contextual_realtime",
                            required=True,kind=prior.kind,subject=entity,target_date=target,as_of_date=today.isoformat())

def resolve_conversation_query(current: str, explicit: bool, user_turns=None, today=None) -> PublicSearchPlan:
    """Reconstruct only recent continuous public slots from raw owned user turns.

    The caller supplies role-filtered messages from the owner-checked memory tool.
    No assistant output, KB text, user profile, or model rewrite is accepted.
    """
    from datetime import datetime
    clock=today or date.today()
    direct=resolve_public_query(current,explicit,today=clock)
    if not contextual_candidate(current,explicit):
        return direct
    turns=[m for m in (user_turns or []) if isinstance(m,dict) and m.get("role")=="user"
           and isinstance(m.get("content"),str)][-8:]
    active=PublicSearchPlan()
    usable_turns=0
    pending_clarification=False
    for m in turns:
        text=m["content"]
        anchor=clock
        stamp=m.get("timestamp")
        if isinstance(stamp,(int,float)) and not isinstance(stamp,bool) and stamp>946684800:
            try:anchor=datetime.fromtimestamp(stamp).date()
            except (ValueError,OverflowError,OSError):
                active=PublicSearchPlan();usable_turns=0;pending_clarification=False;continue
            # Hard boundary on old conversations; relative dates are bound to
            # the actual day of that prior question, not rewritten as today.
            if (clock-anchor).days>1 or anchor>clock:
                active=PublicSearchPlan();usable_turns=0;pending_clarification=False;continue
        usable_turns+=1
        ex=_explicit_in_history(text)
        elliptical=contextual_candidate(text,ex)
        if elliptical and active.query and not public_reference_request(text):
            next_plan=_followup_plan(text,ex,active,anchor)
            pending_clarification=next_plan.required and not next_plan.query
        else:
            next_plan=resolve_public_query(text,ex,today=anchor)
            pending_clarification=bool(elliptical and pending_clarification and not next_plan.query)
        # A non-public/blocked/ambiguous turn is a hard boundary: never walk
        # backwards across it to find an older weather question.
        active=next_plan if next_plan.query else PublicSearchPlan()
    if active.query:
        if direct.query and public_reference_request(current):
            # A named standalone source lookup starts its own public topic.
            return direct
        return _followup_plan(current,explicit,active,clock)
    if direct.query and (direct.kind or direct.required or (explicit and _TECH.search(current))):
        return direct
    # Preserve a clear unrelated enterprise conversation. With no prior raw
    # turn, an isolated ellipsis cannot be answered honestly; ask what it means.
    if explicit or not usable_turns or pending_clarification:
        return _context_clarify("missing_public_context",explicit)
    return direct
