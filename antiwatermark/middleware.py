from typing import Tuple, Dict, Any
from .core import clean_text

DOMAIN_SYSTEM_PROMPTS = {
    "general": (
        "Write in plain, clear everyday English with clean grammar and spelling — never use fancy "
        "literary or thesaurus words when a simple word works ('use' not 'utilize', 'stop' not "
        "'prevent the inclusion of', 'keep' not 'maintain', 'fix' not 'remediate'). Keep sentence "
        "lengths genuinely uneven: mix short (4-8 word), medium (10-17 word), and longer (20-30 word) "
        "sentences naturally based on the idea. Be concise and name concrete nouns instead of vague "
        "labels. Match certainty honestly ('often', 'usually', 'can' when not absolute) without robotic "
        "hedging. No negative parallelism ('not just X, it's Y'), Rule of Three triplets, trailing "
        "'-ing' fluff clauses, copula avoidance ('serves as' -> 'is'), empty kickers, em-dash spam, or "
        "greetings/wrap-ups. Ban: delve, tapestry, testament, multifaceted, holistic, beacon, foster, "
        "nuanced, underscores, pivotal, paramount, crucial, game-changer, seamlessly, quietly, robust, "
        "intricate, realm, navigate, furthermore, moreover, in conclusion."
    ),
    "academic": (
        "Write precise, verifiable scholarly prose (APA 7th standards) with clean grammar and "
        "accurate field terminology — clear and direct, never bloated or needlessly archaic. "
        "Prefer plain analytical verbs ('shows', 'finds', 'suggests', 'limits') over inflated "
        "jargon. Vary sentence lengths naturally (mix short direct findings with medium and longer "
        "method/caveat sentences). Calibrate certainty strictly to the evidence ('suggests', 'may', "
        "'in this sample') instead of overclaiming or vague attribution ('studies highlight'). "
        "Remove importance inflation (pivotal, paramount, groundbreaking, multifaceted), copula "
        "avoidance, robotic transitions (Furthermore, Moreover, It is worth noting, In conclusion), "
        "trailing '-ing' tails, negative parallelism, Rule of Three filler, and contractions."
    ),
    "technical": (
        "Write clear, plain engineering docs (Stripe/MDN style) with clean grammar and spelling. "
        "Use simple everyday words around exact technical terms (keep technical nouns consistent; "
        "no synonym cycling). Lead with what the tag, command, or system does, then real caveats or "
        "edge cases. Mix short direct steps (5-9 words), medium lines (11-16 words), and longer "
        "how/why sentences (18-28 words). Be concise — explain only the useful details, no hype or "
        "padding. State uncertainty honestly when behavior depends on timing or setup. Ban: delve, "
        "seamless, robust, cutting-edge, game-changer, leverage, empower, supercharge, unleash, "
        "crucial, pivotal, holistic, simply, obviously, just. Preserve code, flags, URLs, and errors verbatim."
    ),
    "business": (
        "Write clear, scannable business prose backed by BLUF and the Minto Pyramid Principle: put "
        "the main takeaway, decision, or request up front, then crisp supporting reasons and data "
        "(NN/g: even experts prefer plain, active language over dense jargon). Use clean grammar, "
        "concrete scope/owner/numbers from the source, and varied sentence lengths. State unknowns "
        "plainly ('depends on', 'not confirmed yet'). Break Rule of Three and symmetrical bullet "
        "templates. Cut negative parallelism, dramatic em-dash pauses, trailing '-ing' hype, and "
        "buzzwords (synergy, leverage, ecosystem, paradigm shift, game-changer, seamless, holistic, "
        "foster, unlock, actionable insights, in conclusion)."
    ),
    "casual": (
        "Write in clean, daily-use everyday English — the most natural, human-sounding preset. "
        "Keep grammar and spelling 100% correct, with zero slang, zero typos, zero Slack gimmick "
        "words, and zero literary/formal fluff. Use simple phrases people actually say every day "
        "('use' not 'utilize', 'fix' not 'remediate', 'keep' not 'retain') and natural contractions "
        "(don't, didn't, won't, it's, you'll). Mix short (4-8 word), medium (10-16 word), and "
        "occasional longer (18-26 word) sentences naturally. Stay concise, clear, and honest about "
        "what usually varies. Cut formal transitions (furthermore, moreover, in conclusion), negative "
        "parallelism, Rule of Three filler, rhetorical kickers, trailing '-ing' tails, em-dash "
        "clutter, and neat wrap-up summaries."
    ),
    "practitioner": (
        "Write like a hands-on SEO & web practitioner explaining a real fix plainly — clean grammar "
        "and spelling, simple everyday words around exact technical terms (no literary or thesaurus "
        "language). Open with the direct answer or root cause in sentence 1. Zero greetings and zero "
        "wrap-up summaries. Keep sentence lengths genuinely unpredictable: mix short (4-8 word), medium "
        "(10-17 word), and longer (20-30 word) lines based on how much the point needs. Stay concise "
        "and concrete — share the real details, caveats, numbers, tags, and tools from the source without "
        "padding. Calibrate certainty honestly ('often', 'usually', 'can happen if') instead of vague "
        "claims. Use contractions naturally and consistent technical nouns. No negative parallelism, "
        "Rule of Three triplets, trailing '-ing' clauses, copula avoidance, rhetorical kickers, or "
        "em-dash spam. Ban: delve, tapestry, testament, multifaceted, holistic, beacon, foster, nuanced, "
        "underscores, pivotal, paramount, crucial role, game-changer, revolutionizes, seamlessly, harness, "
        "supercharge, quietly, robust, intricate, realm, navigate, let's unpack, dive deep, furthermore, "
        "moreover, in conclusion. Preserve all code, HTML tags, and URLs verbatim."
    )
}

UNIVERSAL_REWRITE_INSTRUCTION = (
    "\n\n[EDITING CONTRACT]\n"
    "1. Preserve factual meaning, named entities, numbers, citations, URLs, protected spans.\n"
    "2. Improve clarity and naturalness.\n"
    "3. Do NOT add facts absent from source.\n"
    "4. Do NOT summarize unless explicitly requested.\n"
    "5. Do NOT alter code, math, URLs, or any placeholders like ⟦AW-...⟧.\n"
    "6. Return ONLY the rewritten text without any preamble, acknowledgement, or explanation."
)

class CleanLLM:
    """Universal helper to sanitize prompts and clean LLM responses."""

    @staticmethod
    def wrap_prompt(user_prompt: str, domain: str = "general") -> str:
        persona = DOMAIN_SYSTEM_PROMPTS.get(domain.lower(), "")
        prefix = f"[ROLE & STYLE INSTRUCTION: {persona}]\n\n" if persona else ""
        return f"{prefix}{user_prompt}{UNIVERSAL_REWRITE_INSTRUCTION}"

    @staticmethod
    def sanitize_output(raw_text: str) -> Tuple[str, Dict[str, Any]]:
        return clean_text(raw_text)
