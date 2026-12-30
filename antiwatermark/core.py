import uuid
import re
import unicodedata
import statistics
from typing import Dict, List, Tuple, Any, Optional
from dataclasses import dataclass, field

INVISIBLE_CODEPOINTS = [
    '\u200B', '\u200C', '\u200D', '\u200E', '\u200F',
    '\u202A', '\u202B', '\u202C', '\u202D', '\u202E',
    '\u2060', '\u2061', '\u2062', '\u2063', '\u2064',
    '\u2066', '\u2067', '\u2068', '\u2069',
    '\u206A', '\u206B', '\u206C', '\u206D', '\u206E', '\u206F',
    '\uFEFF', '\u00AD', '\u180E', '\u034F',
    '\u115F', '\u1160', '\u3164', '\uFFA0'
]

# Base invisible codepoints + Unicode Tag characters (U+E0000-U+E007F) used for hidden ASCII smuggling
INVISIBLE_REGEX = re.compile(
    '[' + ''.join(re.escape(c) for c in INVISIBLE_CODEPOINTS) + r'\U000E0000-\U000E007F]'
)
# Variation selectors attached directly to plain ASCII/Latin text (leaves real emojis untouched)
ASCII_VS_REGEX = re.compile(r'(?<=[A-Za-z0-9.,;:!?\'\"\-()])[\uFE00-\uFE0F]')

LEXICAL_REPLACEMENTS = [
    # Chatbot greetings, self-references & sign-offs
    (r'^\s*(?:Certainly|Sure thing|Of course|Absolutely|Great question)[!.,]?\s*', ''),
    (r'\bCertainly!?\s*', ''),
    (r'\bSure thing!?\s*', ''),
    (r'\bI\'?d be happy to help[!.]?\s*', ''),
    (r'\bAs an AI(?: language model)?,?\s*', ''),
    (r'\bI hope this helps[!.]?\s*', ''),
    (r'\bLet me know if you (?:have any (?:other )?questions|need anything else)[!.]?\s*', ''),
    (r'\bFeel free to (?:ask|reach out)[^.\n]*[.!]?\s*', ''),
    (r'\bHere is a breakdown of\b', 'Regarding'),
    (r'\bHere\'?s a breakdown of\b', 'Regarding'),
    (r'\bIt is (?:important|crucial|essential) to (?:remember|note) that\s*', ''),
    (r'\bIt is worth noting that\s*', ''),
    (r'\bKeep in mind that\s*', ''),
    (r'\bNeedless to say,?\s*', ''),

    # Classic AI cliché phrases
    (r"\b[Ii]n today'?s fast-paced digital landscape,?\s*", ''),
    (r"\b[Ii]n today'?s (?:fast-paced|ever-evolving|digital) (?:world|landscape),?\s*", ''),
    (r'\bfast-paced digital landscape\b', 'modern web'),
    (r'\bdigital landscape\b', 'web'),
    (r'\bdelving into\b', 'exploring'),
    (r'\bdelv(?:e|es|ed) into\b', 'explore'),
    (r'\bdelving\b', 'looking'),
    (r'\bdelv(?:e|es|ed)\b', 'examine'),
    (r'\brich tapestry of\b', 'mix of'),
    (r'\btapestry of\b', 'blend of'),
    (r'\btapestry\b', 'mix'),
    (r'\bstands as a testament to\b', 'shows'),
    (r'\ba testament to\b', 'evidence of'),
    (r'\bserves as a\b', 'is a'),
    (r'\bacts as a\b', 'is a'),
    (r'\bmultifaceted\b', 'complex'),
    (r'\bholistic\b', 'complete'),
    (r'\bbeacon of\b', 'model for'),
    (r'\bfoster(?:s|ed|ing)?\b', 'support'),
    (r'\bnuanced\b', 'detailed'),
    (r'\bunderscores\b', 'highlights'),
    (r'\bunderscore\b', 'highlight'),
    (r'\bpivotal\b', 'key'),
    (r'\bparamount\b', 'essential'),
    (r'\bplays a (?:crucial|pivotal|critical) role in\b', 'matters for'),
    (r'\ba crucial role\b', 'a major role'),
    (r'\bcrucial role\b', 'major role'),
    (r'\bcrucial\b', 'important'),
    (r'\bgame-changer\b', 'major upgrade'),
    (r'\brevolutioniz(?:e|es|ed|ing)\b', 'changes'),
    (r'\bseamlessly\b', 'smoothly'),
    (r'\bseamless\b', 'smooth'),
    (r'\brobust\b', 'strong'),
    (r'\bunlocks\b', 'gets'),
    (r'\bunlocked\b', 'opened'),
    (r'\bunlocking\b', 'opening'),
    (r'\bunlock\b', 'get'),
    (r'\belevates\b', 'improves'),
    (r'\belevated\b', 'improved'),
    (r'\belevating\b', 'improving'),
    (r'\belevate\b', 'improve'),
    (r'\bintertwined\b', 'connected'),
    (r'\bharness(?:ing)? the power of\b', 'using'),
    (r'\bunleash(?:ing)?\b', 'using'),
    (r'\bsupercharg(?:e|es|ed|ing)\b', 'speeding up'),
    (r'\blet\'?s unpack\b', 'looking at'),
    (r'\bdive deep into\b', 'examine'),
    (r'\bdive into\b', 'explore'),
    (r'\bat its core\b', 'basically'),

    # Wordy / formal LLM words -> simple plain everyday English
    (r'\bin order to\b', 'to'),
    (r'\bdue to the fact that\b', 'because'),
    (r'\bat this point in time\b', 'now'),
    (r'\b(?:a wide range of|a myriad of|a plethora of)\b', 'many'),
    (r'\butilizes\b', 'uses'),
    (r'\butilized\b', 'used'),
    (r'\butilizing\b', 'using'),
    (r'\butilize\b', 'use'),
    (r'\bfacilitates\b', 'helps'),
    (r'\bfacilitated\b', 'helped'),
    (r'\bfacilitating\b', 'helping'),
    (r'\bfacilitate\b', 'help'),
    (r'\bleverages\b', 'uses'),
    (r'\bleveraged\b', 'used'),
    (r'\bleveraging\b', 'using'),
    (r'\bleverage\b', 'use'),
    (r'\bcommences\b', 'starts'),
    (r'\bcommenced\b', 'started'),
    (r'\bcommence\b', 'start'),
    (r'\bprior to\b', 'before'),
    (r'\bsubsequently\b', 'then'),
    (r'\bconsequently,?\s*', 'so '),
    (r'\bnevertheless,?\s*', 'Still, '),
    (r'\bfurthermore,?\s*', 'Also, '),
    (r'\bmoreover,?\s*', 'Also, '),
    (r'\badditionally,?\s*', 'Also, '),
    (r'\bIn conclusion,?\s*', 'In short, '),
    (r'\bTo sum up,?\s*', 'In short, '),

    # Expanded plain-English wordy phrases (PlainLanguage.gov / Vale / Hemingway style)
    (r'\bin the event that\b', 'if'),
    (r'\bin spite of the fact that\b', 'although'),
    (r'\bdespite the fact that\b', 'although'),
    (r'\bregardless of the fact that\b', 'even though'),
    (r'\bfor the reason that\b', 'because'),
    (r'\bowing to the fact that\b', 'because'),
    (r'\bon account of the fact that\b', 'because'),
    (r'\bgiven the fact that\b', 'because'),
    (r'\bfor the purpose of\b', 'for'),
    (r'\bwith the exception of\b', 'except'),
    (r'\bwith regard to\b', 'about'),
    (r'\bwith respect to\b', 'about'),
    (r'\bin regard to\b', 'about'),
    (r'\bin reference to\b', 'about'),
    (r'\bin close proximity to\b', 'near'),
    (r'\bin the absence of\b', 'without'),
    (r'\bfor all intents and purposes\b', 'practically'),
    (r'\bin order for\b', 'for'),
    (r'\bhas the ability to\b', 'can'),
    (r'\bhave the ability to\b', 'can'),
    (r'\bhad the ability to\b', 'could'),
    (r'\bis able to\b', 'can'),
    (r'\bare able to\b', 'can'),
    (r'\bwas able to\b', 'could'),
    (r'\bwere able to\b', 'could'),
    (r'\bat the present time\b', 'now'),
    (r'\bat this moment in time\b', 'now'),
    (r'\bduring the course of\b', 'during'),
    (r'\buntil such time as\b', 'until'),
    (r'\bprior to the start of\b', 'before'),
    (r'\bsubsequent to\b', 'after'),
    (r'\bin advance of\b', 'before'),
    (r'\bin the near future\b', 'soon'),
    (r'\bon a daily basis\b', 'daily'),
    (r'\bon a weekly basis\b', 'weekly'),
    (r'\bon a monthly basis\b', 'monthly'),
    (r'\bon a regular basis\b', 'regularly'),
    (r'\bin a timely manner\b', 'quickly'),
    (r'\bin the majority of cases\b', 'usually'),
    (r'\bfor the most part\b', 'mostly'),
    (r'\bfrom time to time\b', 'sometimes'),
    (r'\ba large number of\b', 'many'),
    (r'\ba number of different\b', 'several'),
    (r'\ba great deal of\b', 'much'),
    (r'\ba sufficient number of\b', 'enough'),
    (r'\ban excessive amount of\b', 'too much'),
    (r'\bthe vast majority of\b', 'most'),
    (r'\bmakes a decision\b', 'decides'),
    (r'\bmade a decision\b', 'decided'),
    (r'\bmake a decision\b', 'decide'),
    (r'\bmake a determination of\b', 'determine'),
    (r'\bmake a determination\b', 'determine'),
    (r'\bconduct an investigation (?:of|into)\b', 'investigate'),
    (r'\bconduct an investigation\b', 'investigate'),
    (r'\bconduct an analysis of\b', 'analyze'),
    (r'\bconduct an analysis\b', 'analyze'),
    (r'\bperform an analysis of\b', 'analyze'),
    (r'\bperform an analysis\b', 'analyze'),
    (r'\bperform a review of\b', 'review'),
    (r'\bperform a review\b', 'review'),
    (r'\bperform a check of\b', 'check'),
    (r'\bperform a check\b', 'check'),
    (r'\btake into consideration\b', 'consider'),
    (r'\btake into account\b', 'consider'),
    (r'\bgive consideration to\b', 'consider'),
    (r'\bcome to a conclusion\b', 'conclude'),
    (r'\breach a conclusion\b', 'conclude'),
    (r'\bput an end to\b', 'stop'),
    (r'\bhas a tendency to\b', 'tends to'),
    (r'\bhave a tendency to\b', 'tend to'),
    (r'\bprovide assistance to\b', 'help'),
    (r'\bprovide an explanation (?:of|for)\b', 'explain'),
    (r'\bprovide an explanation\b', 'explain'),
    (r'\bmakes use of\b', 'uses'),
    (r'\bmade use of\b', 'used'),
    (r'\bmaking use of\b', 'using'),
    (r'\bmake use of\b', 'use'),
    (r'\bin addition to this,?\s*', 'Also, '),
    (r'\bfor this reason,?\s*', 'So '),
    (r'\bas a consequence,?\s*', 'So '),
    (r'\bas a matter of fact,?\s*', 'In fact, '),
    (r'\bfirst and foremost,?\s*', 'First, '),
    (r'\blast but not least,?\s*', 'Finally, '),
    (r'\bwhether or not\b', 'whether'),
    (r'\bevery single\b', 'every'),
    (r'\bcompletely free of charge\b', 'free'),
    (r'\bfree of charge\b', 'free'),
    (r'\bend result\b', 'result'),
    (r'\bpast history\b', 'history'),
    (r'\bfuture plans\b', 'plans'),
    (r'\bfinal outcome\b', 'outcome'),
    (r'\bclose scrutiny\b', 'scrutiny'),
    (r'\bcompletely eliminate\b', 'eliminate'),
]

# Mechanical grammar safety lists (kept tight to avoid altering legitimate prose or tech terms)
_DUP_WORD_SKIP = frozenset({'had', 'that', 'ha', 'ho', 'no', 'bye', 'blah', 'very', 'so', 'far'})
_AN_VOWEL_WORDS = (
    r'important|essential|open|actual|active|alias|alt|anchor|article|audit|average|'
    r'early|easy|effective|element|empty|endpoint|entry|error|event|exact|example|'
    r'existing|extra|honest|hour|icon|ideal|image|index|invalid|issue|item|'
    r'object|ongoing|option|order|output|overall|update|updated|upload|uploaded'
)
_A_CONSONANT_WORDS = (
    r'major|strong|smooth|complex|complete|detailed|key|good|great|big|small|new|'
    r'fast|slow|simple|clear|real|full|single|user|unique|useful|unit|universal|'
    r'uniform|url|URL|plugin|page|site|link|tag|script|file|tool|step|fix|guide|'
    r'list|check|test|run'
)
_PASSIVE_ADJ_SKIP = frozenset({
    'used', 'based', 'located', 'related', 'required', 'allowed', 'scheduled',
    'interested', 'involved', 'designed', 'focused', 'needed', 'expected', 'supposed',
    'married', 'tired', 'excited', 'bored', 'confused', 'worried', 'prepared',
    'connected', 'listed', 'mentioned', 'included', 'excluded', 'called', 'named',
    'closed', 'opened', 'retired', 'crowded', 'limited', 'detailed', 'advanced',
    'experienced', 'qualified', 'satisfied', 'pleased', 'concerned', 'surprised',
    'shocked', 'committed', 'dedicated', 'devoted', 'equipped', 'furnished',
    'situated', 'accustomed', 'opposed', 'finished', 'broken', 'frozen', 'open',
    'green', 'even', 'often'
})
_PASSIVE_IRREGULAR = (
    r'made|done|built|sent|found|shown|kept|set|put|known|seen|told|paid|held|'
    r'left|lost|brought|caught|taught|thought|written|given|taken|chosen|drawn'
)
_PASSIVE_REGEX = re.compile(
    rf'\b(?:am|is|are|was|were|be|been|being)\s+(?:\w+ly\s+)?([a-z]+(?:ed|en)|{_PASSIVE_IRREGULAR})\b',
    flags=re.IGNORECASE
)
_FLUFF_ADVERB_REGEX = re.compile(
    r'\b(?:very|really|actually|basically|literally|simply|extremely|highly)\b',
    flags=re.IGNORECASE
)

AI_BUZZWORDS_MULTILINGUAL = {
    "English": [
        r'\bdelv(?:e|es|ed|ing)\b', r'\btapestry\b', r'\btestament\b', r'\bmultifaceted\b',
        r'\bholistic\b', r'\bbeacon\b', r'\bfoster(s|ed|ing)?\b', r'\bnuanced\b',
        r'\bunderscores?\b', r'\bpivotal\b', r'\bparamount\b', r'\bcrucial role\b',
        r'\bin conclusion\b', r'\bfurthermore\b', r'\bmoreover\b', r'\bintertwined\b',
        r'\bvibrant\b', r'\bresonates?\b', r'\bembark(s|ed|ing)?\b', r'\buncharted\b',
        r'\bgame-changer\b', r'\brevolutioniz(e|es|ed|ing)\b', r'\bculmination\b',
        r'\bseamlessly\b', r'\bcomprehensive guide\b', r'\blet\'?s dive in\b',
        r'\bcertainly!?\b', r'\bit is important to note\b', r'\bit is worth noting\b',
        r'\bplays a critical role\b', r'\bstands as a\b', r'\bshines a light\b',
        r'\bharness(ing)? the power\b', r'\belevat(e|es|ed|ing)\b', r'\bunleash(ing)?\b',
        r'\bsupercharge\b', r'\blet\'?s unpack\b', r'\beverything you need to know\b',
        r'\bdive deep\b', r'\bdive right in\b', r'\bat its core\b', r'\bgame changing\b',
        r'\bkeep in mind that\b', r'\bhere\'?s the breakdown\b', r'\bpowerhouse\b',
        r'\ba treasure trove\b', r'\bnavigating the\b', r'\bthe realm of\b',
        r'\ba myriad of\b', r'\ba plethora of\b', r'\bstands out as\b',
        r'\bit\'?s crucial to remember\b', r'\bin summary\b', r'\ba testament to\b',
        r'\bdelve deeper\b', r'\bnot only.*but also\b'
    ],
    "Spanish": [
        r'\bes fundamental destacar\b', r'\bun tapiz de\b', r'\ben conclusión\b',
        r'\bun papel crucial\b', r'\bdesempeña un papel\b', r'\bes importante recordar\b',
        r'\bprofundicemos en\b', r'\bun faro de\b', r'\bfomentar el desarrollo\b',
        r'\buna gran cantidad de\b', r'\ben resumen\b', r'\bcabe destacar que\b'
    ],
    "French": [
        r'\bil convient de noter\b', r'\bun rôle primordial\b', r'\btémoignage de\b',
        r'\ben conclusion\b', r'\bplonger dans\b', r'\bun éventail de\b',
        r'\bil est important de souligner\b', r'\bun phare de\b', r'\ben somme\b'
    ],
    "German": [
        r'\bes ist wichtig zu beachten\b', r'\bein facettenreicher\b',
        r'\bzusammenfassend lässt sich sagen\b', r'\beine entscheidende rolle\b',
        r'\btauchen wir ein\b', r'\bein meilenstein\b', r'\bes sei darauf hingewiesen\b'
    ]
}

class ImmunityShield:
    def __init__(self):
        self.preserved_blocks: Dict[str, str] = {}
        
    def _generate_placeholder(self) -> str:
        short_id = uuid.uuid4().hex[:8]
        return f"⟦AW-{short_id}⟧"

    def shield(self, text: str) -> str:
        self.preserved_blocks.clear()

        def repl(match):
            placeholder = self._generate_placeholder()
            self.preserved_blocks[placeholder] = match.group(0)
            return placeholder

        # URLs
        text = re.sub(r'https?://[^\s<>"]+|www\.[^\s<>"]+', repl, text)
        # Markdown links
        text = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', repl, text)
        # Email addresses
        text = re.sub(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', repl, text)
        # Code blocks
        text = re.sub(r'```[\s\S]*?```', repl, text)
        # LaTeX begin/end
        text = re.sub(r'\\begin\{[^}]+\}[\s\S]*?\\end\{[^}]+\}', repl, text)
        # LaTeX math blocks
        text = re.sub(r'\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]', repl, text)
        # Inline math
        text = re.sub(r'(?<!\$)\$(?:[^\$\n]+)\$(?!\$)|\\\([\s\S]*?\\\)', repl, text)
        # Inline code
        text = re.sub(r'`[^`\n]+`', repl, text)

        return text

    def unshield(self, text: str) -> str:
        for placeholder, block in self.preserved_blocks.items():
            text = text.replace(placeholder, block)
        return text
        
    def validate(self, text: str) -> bool:
        """Check if all placeholders were successfully replaced."""
        return not any(p in text for p in self.preserved_blocks.keys())

def strip_invisible_characters(text: str) -> Tuple[str, int]:
    c1 = len(INVISIBLE_REGEX.findall(text))
    cleaned = INVISIBLE_REGEX.sub('', text)
    c2 = len(ASCII_VS_REGEX.findall(cleaned))
    cleaned = ASCII_VS_REGEX.sub('', cleaned)
    return cleaned, c1 + c2

def normalize_unicode(text: str) -> str:
    text = unicodedata.normalize('NFKC', text)
    # Normalize exotic separators & smart typography (AI copy-paste tells)
    text = text.replace('\u2028', '\n').replace('\u2029', '\n')
    text = re.sub(r'[\u00A0\u2000-\u200A\u202F\u205F\u3000]', ' ', text)
    text = text.replace('\u201C', '"').replace('\u201D', '"').replace('\u2018', "'").replace('\u2019', "'")
    text = text.replace('\u2026', '...')
    return text

def _match_leading_case(matched: str, replacement: str) -> str:
    if matched and replacement and matched[0].isupper() and replacement[0].islower():
        return replacement[0].upper() + replacement[1:]
    return replacement

def auto_humanize_prose(text: str) -> Tuple[str, int]:
    replacements_made = 0
    modified_text = text
    for pattern, replacement in LEXICAL_REPLACEMENTS:
        rx = re.compile(pattern, flags=re.IGNORECASE)
        matches = len(rx.findall(modified_text))
        if matches > 0:
            modified_text = rx.sub(lambda m, r=replacement: _match_leading_case(m.group(0), r), modified_text)
            replacements_made += matches
    # Replace em dashes (U+2014) outside shielded code/URLs/LaTeX without touching bullets, hyphens, or en dashes
    if '\u2014' in modified_text:
        modified_text = re.sub(r'(?m)^([ \t]*)\u2014[ \t]+', r'\1- ', modified_text)
        modified_text = re.sub(r'([,:;.(])[ \t]*\u2014[ \t]*', r'\1 ', modified_text)
        modified_text = re.sub(r'[ \t]*\u2014[ \t]*([,.;:!?)])', r'\1', modified_text)
        modified_text = re.sub(r'[ \t]*\u2014[ \t]*$', '', modified_text, flags=re.MULTILINE)
        modified_text = re.sub(r'[ \t]*\u2014[ \t]*', ', ', modified_text)
        replacements_made += 1
    # Duplicate consecutive words (preserve first word's case, skip legitimate doubles like "had had")
    def _dedup_word(m: re.Match) -> str:
        nonlocal replacements_made
        w = m.group(1)
        if w.lower() in _DUP_WORD_SKIP:
            return m.group(0)
        replacements_made += 1
        return w
    modified_text = re.sub(r'\b([A-Za-z]+)[ \t]+\1\b', _dedup_word, modified_text, flags=re.IGNORECASE)
    # Safe a/an agreement on clear vowel-sound and consonant-sound words
    modified_text, n_an = re.subn(rf'\b([Aa]) (?=(?:{_AN_VOWEL_WORDS})\b)', r'\1n ', modified_text)
    modified_text, n_a = re.subn(rf'\b([Aa])n (?=(?:{_A_CONSONANT_WORDS})\b)', r'\1 ', modified_text)
    replacements_made += n_an + n_a
    # Stray double punctuation (preserves ellipses "...", "e.g.,", "std::vector", "../path")
    modified_text, n_p1 = re.subn(r',{2,}', ',', modified_text)
    modified_text, n_p2 = re.subn(r';{2,}', ';', modified_text)
    modified_text, n_p3 = re.subn(r',\.', '.', modified_text)
    modified_text, n_p4 = re.subn(r'(?<!\.)\.\.(?=[ \t\n]|$)', '.', modified_text)
    replacements_made += n_p1 + n_p2 + n_p3 + n_p4
    # Clean spacing artifacts left by phrase removals
    modified_text = re.sub(r'[ ]{2,}', ' ', modified_text)
    modified_text = re.sub(r'[ ]+([,.;:!?])', r'\1', modified_text)
    modified_text = re.sub(r'\n[ ]+', '\n', modified_text)
    modified_text = re.sub(r'\n{3,}', '\n\n', modified_text)
    # Repair lowercase sentence start only if we actually stripped/replaced a phrase
    if replacements_made > 0:
        modified_text = re.sub(r'(?:^|\n)\s*([a-z])', lambda m: m.group(0)[:-1] + m.group(1).upper(), modified_text)
        modified_text = re.sub(r'(?<!\.\.)([.!?]\s+)([a-z])', lambda m: m.group(1) + m.group(2).upper(), modified_text)
        # Drop orphan trailing transition left if a sign-off sentence was removed
        modified_text = re.sub(r'(?:^|[.!?]\s+)(?:Also|Still|In short),?\s*$', lambda m: '.' if m.group(0).startswith('.') else '', modified_text)
        modified_text = modified_text.strip()
    return modified_text, replacements_made

def compute_style_hints(sentences: List[str], shielded_text: str) -> List[Dict[str, str]]:
    """Read-only highlight hints (zero auto-mutation, zero score penalty)."""
    hints: List[Dict[str, str]] = []
    if not sentences:
        return hints

    # 1. Repeated sentence openers (3+ sentences starting with same bigram or word)
    word_counts: Dict[str, int] = {}
    bigram_counts: Dict[str, int] = {}
    opener_display: Dict[str, str] = {}
    for s in sentences:
        m = re.match(r'^\s*["\'(\-*•]*\s*([A-Za-z]{2,})(?:\s+([A-Za-z]{2,}))?', s)
        if not m:
            continue
        w1 = m.group(1)
        w1_key = w1.lower()
        word_counts[w1_key] = word_counts.get(w1_key, 0) + 1
        opener_display.setdefault(w1_key, w1)
        if m.group(2):
            bg = f"{w1} {m.group(2)}"
            bg_key = bg.lower()
            bigram_counts[bg_key] = bigram_counts.get(bg_key, 0) + 1
            opener_display.setdefault(bg_key, bg)

    top_bigrams = sorted(((k, c) for k, c in bigram_counts.items() if c >= 3), key=lambda x: -x[1])
    used_first_words = set()
    for bg_key, count in top_bigrams[:2]:
        used_first_words.add(bg_key.split()[0])
        hints.append({
            'type': 'repeated_opener',
            'label': f'Repeated opener: "{opener_display[bg_key]}" ({count}×)',
            'detail': 'Vary how consecutive sentences begin to avoid repetitive rhythm.'
        })
    top_words = sorted(
        ((k, c) for k, c in word_counts.items() if c >= 3 and k not in used_first_words),
        key=lambda x: -x[1]
    )
    for w_key, count in top_words[: max(0, 2 - len(top_bigrams))]:
        hints.append({
            'type': 'repeated_opener',
            'label': f'Repeated opener: "{opener_display[w_key]}" ({count}×)',
            'detail': 'Vary how consecutive sentences begin to avoid repetitive rhythm.'
        })

    # 2. Long sentences (>35 words)
    long_lens = [len(s.split()) for s in sentences if len(s.split()) > 35]
    if long_lens:
        if len(long_lens) == 1:
            lbl = f'Long sentence ({long_lens[0]}w)'
        else:
            lbl = f'{len(long_lens)} long sentences (max {max(long_lens)}w)'
        hints.append({
            'type': 'long_sentence',
            'label': lbl,
            'detail': 'Sentences over 35 words are harder to scan; consider splitting.'
        })

    # 3. Passive voice estimate (>=2 matches excluding common adjectives)
    passive_hits = []
    for m in _PASSIVE_REGEX.finditer(shielded_text):
        participle = m.group(1).lower()
        if participle in _PASSIVE_ADJ_SKIP:
            continue
        passive_hits.append(m.group(0).strip())
    if len(passive_hits) >= 2:
        examples = ', '.join(f'"{p}"' for p in passive_hits[:3])
        hints.append({
            'type': 'passive_voice',
            'label': f'Passive voice ({len(passive_hits)}×)',
            'detail': f'Consider active voice where the actor matters (e.g. {examples}).'
        })

    # 4. Fluff intensifier adverbs (>=2 total occurrences)
    adv_hits = [m.group(0).lower() for m in _FLUFF_ADVERB_REGEX.finditer(shielded_text)]
    if len(adv_hits) >= 2:
        uniq = list(dict.fromkeys(adv_hits))
        hints.append({
            'type': 'adverbs',
            'label': f'Fluff adverbs ({len(adv_hits)}×)',
            'detail': f'Found: {", ".join(uniq)}. Cutting intensifiers tightens prose.'
        })

    return hints

def compute_heuristic_diagnostics(text: str, shield: ImmunityShield) -> Dict[str, Any]:
    shielded_text = shield.shield(text)
    raw_sentences = re.split(r'(?<=[.!?])\s+', shielded_text.strip())
    sentences = [s.strip() for s in raw_sentences if s.strip() and not s.startswith('⟦AW-')]

    if not sentences:
        return {
            'human_confidence_pct': 100.0,
            'ai_probability_pct': 0.0,
            'verdict': 'INSUFFICIENT PROSE TO EVALUATE',
            'sentence_count': 0,
            'total_words': 0,
            'avg_sentence_len': 0.0,
            'std_dev_burstiness': 0.0,
            'burstiness_rating': 'N/A',
            'symmetrical_lists_detected': False,
            'detected_markers': {},
            'style_hints': [],
            'pattern_risk_level': 'Zero Risk'
        }

    word_counts = [len(s.split()) for s in sentences]
    avg_len = sum(word_counts) / len(word_counts)
    std_dev = statistics.stdev(word_counts) if len(word_counts) > 1 else 0.0

    detected_markers: Dict[str, List[str]] = {}
    total_marker_count = 0
    for lang, patterns in AI_BUZZWORDS_MULTILINGUAL.items():
        found_in_lang = []
        for pat in patterns:
            for m in re.finditer(pat, shielded_text, flags=re.IGNORECASE):
                word = m.group(0).strip()
                if word:
                    found_in_lang.append(word.lower())
        if found_in_lang:
            detected_markers[lang] = list(set(found_in_lang))
            total_marker_count += len(found_in_lang)

    list_matches = re.findall(r'^\s*[-*•]\s+\*\*[^*]+\*\*:', text, flags=re.MULTILINE)
    has_symmetrical_triad = (len(list_matches) == 3)

    score = 100.0

    if std_dev < 3.5:
        score -= 35.0
    elif std_dev < 6.0:
        score -= 20.0
    elif std_dev < 8.0:
        score -= 5.0

    marker_penalty = min(total_marker_count * 12.0, 50.0)
    score -= marker_penalty

    if has_symmetrical_triad:
        score -= 15.0

    score = max(0.0, min(100.0, score))

    if score < 40:
        pattern_risk = "High Probability of Statistical Signature"
    elif score < 70:
        pattern_risk = "Moderate Pattern Match"
    else:
        pattern_risk = "Negligible (Shattered n-grams)"

    if score >= 80.0:
        verdict = "PASSED (Natural Human Cadence)"
    elif score >= 55.0:
        verdict = "SUSPICIOUS (Borderline AntiWatermark Heuristic)"
    else:
        verdict = "FLAGGED (High Probability AntiWatermark Heuristic Origin)"

    burstiness_desc = (
        "High (Natural human variance)" if std_dev >= 8.0
        else "Moderate (Average variance)" if std_dev >= 5.0
        else "Low (Monotonous / AI-like cadence)"
    )

    style_hints = compute_style_hints(sentences, shielded_text)

    return {
        'human_confidence_pct': round(score, 1),
        'ai_probability_pct': round(100.0 - score, 1),
        'verdict': verdict,
        'sentence_count': len(sentences),
        'total_words': sum(word_counts),
        'avg_sentence_len': round(avg_len, 2),
        'std_dev_burstiness': round(std_dev, 2),
        'burstiness_rating': burstiness_desc,
        'symmetrical_lists_detected': has_symmetrical_triad,
        'detected_markers': detected_markers,
        'style_hints': style_hints,
        'pattern_risk_level': pattern_risk
    }

def clean_text(raw_text: str, humanize: bool = True) -> Tuple[str, Dict[str, Any]]:
    shield = ImmunityShield()
    shielded = shield.shield(raw_text)
    cleaned_shielded, invisible_count = strip_invisible_characters(shielded)
    cleaned_shielded = normalize_unicode(cleaned_shielded)
    
    cliches_replaced = 0
    if humanize:
        cleaned_shielded, cliches_replaced = auto_humanize_prose(cleaned_shielded)

    cleaned_shielded = re.sub(r'\r\n', '\n', cleaned_shielded)
    cleaned_shielded = re.sub(r'[\t ]+$', '', cleaned_shielded, flags=re.MULTILINE)
    final_cleaned = shield.unshield(cleaned_shielded)
    scorecard = compute_heuristic_diagnostics(final_cleaned, shield)
    scorecard['invisible_chars_removed'] = invisible_count
    scorecard['cliches_replaced'] = cliches_replaced

    return final_cleaned, scorecard

def rewrite_text(raw_text: str, backend=None, **kwargs) -> Tuple[str, Dict[str, Any]]:
    if backend is None:
        return clean_text(raw_text, humanize=True)
    
    shield = ImmunityShield()
    shielded = shield.shield(raw_text)
    
    # Delegated to backend
    from .backend import RewriteConfig
    config = RewriteConfig(**kwargs)
    rewritten_shielded = backend.rewrite(shielded, config)
    
    final_text = shield.unshield(rewritten_shielded)
    scorecard = compute_heuristic_diagnostics(final_text, shield)
    return final_text, scorecard

@dataclass
class ValidationResult:
    is_valid: bool
    failures: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

def validate_output(original: str, processed: str, shield: ImmunityShield, max_output_ratio: float = 3.0) -> ValidationResult:
    failures = []
    warnings = []
    
    # Check 1: Protected spans 100% exact match
    for placeholder, original_span in shield.preserved_blocks.items():
        if original_span not in processed:
            failures.append(f"Protected span missing or modified: {original_span[:20]}...")
            
    # Check 2: No leftover placeholders
    if not shield.validate(processed):
        failures.append("Orphaned placeholders found in output.")
    
    # Check 3: URL preservation
    original_urls = set(re.findall(r'https?://[^\s<>"]+', original))
    processed_urls = set(re.findall(r'https?://[^\s<>"]+', processed))
    missing_urls = original_urls - processed_urls
    if missing_urls:
        for url in missing_urls:
            failures.append(f"URL modified or missing: {url[:50]}")
        
    # Check 4: Output length bounds
    if not processed.strip() and original.strip():
        failures.append("Output is unexpectedly empty.")
    elif original.strip() and len(processed) > len(original) * max_output_ratio:
        failures.append("Output exceeds maximum allowed length expansion.")
        
    # Check 5: Prompt leakage
    leakage_patterns = [
        r"As an AI", r"I cannot", r"I'm sorry", r"I apologize",
        r"As a large language model"
    ]
    for pat in leakage_patterns:
        if re.search(pat, processed, re.IGNORECASE):
            failures.append(f"Prompt leakage detected: '{pat}'")

    return ValidationResult(
        is_valid=len(failures) == 0,
        failures=failures,
        warnings=warnings
    )
