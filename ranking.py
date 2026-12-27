"""Transparent ranking and conservative matching for software news."""
import re
from dataclasses import dataclass
from html import unescape


def pattern(words):
    return re.compile(r'\b(?:' + words + r')\b', re.I)


OFFICIAL = {
    'GitHub Changelog': 'Developer tools', 'Google Workspace': 'SaaS',
    'AWS News': 'Cloud', 'Microsoft Azure': 'Cloud', 'Cloudflare': 'Cloud',
}
PRODUCTS = {
    'SaaS': pattern(r'saas|software as a service|crm|erp|salesforce|hubspot|servicenow|workday|slack|notion|asana|atlassian|jira|zoom|microsoft 365|google workspace|dropbox|zendesk|shopify|gmail|outlook|figma|stripe'),
    'Developer tools': pattern(r'github|gitlab|developers?|devops|sdk|apis?|vs code|visual studio|docker|kubernetes|python|npm|jetbrains|coding assistant'),
    'Cloud': pattern(r'cloud|aws|amazon web services|azure|cloudflare|snowflake|databricks|cloud computing'),
    'AI software': pattern(r'chatgpt|claude|gemini|copilot|openai|anthropic|ai (?:agents?|assistants?|platform|software|models?|tools?)|agentic ai|llm|ai-powered software'),
    'Software': pattern(r'software|apps?|linux|windows (?:10|11)|android \d+|chrome|firefox|browser|adobe|photoshop|macos|ios \d+|office 365|database|automation|whatsapp'),
}
EXCLUDE = pattern(r'discuss|discussion|opinion|editorial|review|reviews|how to|tutorial|guide|tips|tricks|roundup|recap|rumou?rs?|leaks?|gallery|sponsored|coupon|discount|prime day|best deals|wallpaper|settings i|i tried|my favorite|predictions|hands.on|explained|what to expect|why i|you should|you need to know')
HARDWARE = pattern(r'laptop[s]?|monitors?|graphics cards?|earbuds?|headphones?|motherboard|smartphones?|chargers?|keyboards?|gpu[s]?|cpu[s]?')
EVENTS = [
    ('Acquisitions', pattern(r'acquires?|acquired|acquisition|to acquire|buys|to buy|merger|merges|takeover|bought|buyout'), 30),
    ('Funding', pattern(r'funding|raises?|raised|series [a-h]|seed round|investment round|ipo|valuation|financing'), 30),
    ('Pricing', pattern(r'pricing|prices?|paywall[s]?|subscription[s]?|free tier|paid plans?|fees?|more expensive'), 30),
    ('Service changes', pattern(r'outage|down for|disruption|shutdown|shuts down|shutting down|discontinues?|sunsets?|deprecat\w+|retires?|ends support|restores?|drops support'), 25),
    ('Security updates', pattern(r'patches|patched|fixes (?:a |critical )?(?:bugs?|vulnerabilities|security)|security update|security fixes|hotfix'), 20),
    ('Software adoption', pattern(r'now (?:uses?|using|help build)|deploys?|adopts?|now powers?'), 20),
    ('Vendor statement', pattern(r'(?:microsoft|google|apple|adobe|salesforce|github|amazon|openai) (?:confirms|acknowledges|discloses)'), 15),
    ('Product updates', pattern(r'optimizes?|optimises?|lands|fixes|improvements?|adds support'), 20),
    ('Product updates', pattern(r'launch\w*|announc\w+|introduc\w+|unveil\w*|debut\w*|releases?|released|rolls? out|rolling out|new|adds?|added|expands?|expansion|enables?|updates?|updated|ships?|now available|generally available|general availability|preview|beta|brings?|integrat\w+|gains?|partnership|partners with|upgrades?|now supports?|gets?|goes live|opens up'), 20),
]
MIN_SCORE = 45


@dataclass(frozen=True)
class Rating:
    category: str
    event: str
    score: int
    reasons: tuple

    @property
    def accepted(self):
        return self.score >= MIN_SCORE


def context(raw):
    return ' '.join(unescape(re.sub(r'<[^>]*>', ' ', raw[:4000])).split())[:400]


def rate(title, source, summary=''):
    text = title.replace('–', '-').replace('’', "'")
    if (not text or EXCLUDE.search(text) or text.endswith('?') or HARDWARE.search(text)
            or pattern(r'lifetime subscription|free to claim|for just|deals|weekly roundup|microsoft weekly').search(text)):
        return Rating('Excluded', '', 0, ('Editorial, shopping or hardware',))
    category = next((k for k, p in PRODUCTS.items() if p.search(text)), None)
    if pattern(r'onedrive|sharepoint|microsoft teams|google drive').search(text):
        category = 'SaaS'
    elif not category and pattern(r'shotcut|video editor|image editor|office suite|web browser').search(text):
        category = 'Software'
    official = OFFICIAL.get(source)
    if source == 'GitHub Changelog' and re.search(r'scanning|detectors|repository|repositories',text,re.I):
        category = 'Developer tools'
    if official and (not category or category == 'Software'):
        category = official
    event = next(((label, bonus) for label, p, bonus in EVENTS if p.search(text)), None)
    if not event and pattern(r'indie app spotlight|app spotlight|new app').search(text):
        event = ('Product spotlight', 15)
    if pattern(r'ubuntu|debian|android phones|linux mint|arch linux').search(text):
        category = category or 'Software'
        if pattern(r'backdoor|security incident|malware').search(text):
            event = ('Security news', 20)
    if event and event[0] == 'Funding' and re.search(r'\braises?\b.*\b(?:prices?|fees?)\b', text, re.I):
        event = ('Pricing', 30)
    if not event and official:
        event = ('Publisher update', 10)
    if not event:
        return Rating(category or 'Excluded', '', 0, ('No news event in headline',))
    label, bonus = event
    if category:
        weight = {'SaaS': 55, 'Developer tools': 45, 'Cloud': 45,
                  'AI software': 45, 'Software': 30}[category]
        basis = category
    else:
        category = next((k for k,p in PRODUCTS.items() if p.search(summary)), None)
        if not category or label not in ('Funding','Acquisitions','Pricing','Service changes'):
            return Rating('Excluded', '', 0, ('No software business signal',))
        weight, basis = 25, category + ' in feed description'
    reasons = [f'{basis} +{weight}', f'{label} +{bonus}']
    if official:
        reasons.append('Publisher feed +10')
    return Rating(category, label, weight + bonus + (10 if official else 0), tuple(reasons))


STOP = set('a an the its to and or of on in at with for from now into by is has will'.split())
ALIASES = {}
for root, variants in {
    'release': 'launch launches launched introduces debuts unveils released releases ships release rollout',
    'acquire': 'acquires acquired buys buy bought acquire',
    'raise': 'raises raised raise',
    'add': 'add adds added brings gains gets',
    'price': 'prices pricing price',
}.items():
    ALIASES.update(dict.fromkeys(variants.split(), root))


def title_key(title):
    text = title.casefold().replace("'s ", " ").replace("’s ", " ")
    words = re.findall(r"[^\W\d_]+\d+(?:\.\d+)*[a-z]*|[$€£₹]?\d+(?:\.\d+)*(?:bn|[mbk%])?|[^\W\d_]+", text)
    return ' '.join(ALIASES.get(w, w) for w in words if w not in STOP)


def same_story(a, b):
    """Compare normalized titles. Preserve product names, numbers and polarity."""
    x, y = set(a.split()), set(b.split())
    if min(len(x), len(y)) < 3:
        return False
    if a == b:
        return True
    if len(x & y) / len(x | y) < 0.85:
        return False
    # Only allow missing editorial modifiers, never different names or versions.
    modifiers = {'officially','today','finally','new','latest','publicly'}
    if not (x ^ y) <= modifiers:
        return False
    # Preserve direction (A acquires B versus B acquires A) and numeric context.
    def core(text):
        return [w for w in text.split() if w not in modifiers]
    return core(a) == core(b)
