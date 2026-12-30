"""Tests for expanded plain-English rules, mechanical grammar fixes, and style hints."""

from antiwatermark.core import clean_text


class TestPlainEnglishReplacements:
    def test_wordy_phrases_simplified(self):
        src = (
            "In the event that you need help, we are able to provide assistance to your team "
            "on a daily basis. At the present time, a large number of sites make use of redirects "
            "for the purpose of tracking. In spite of the fact that this works, make a decision "
            "after you take into consideration the end result."
        )
        out, sc = clean_text(src, humanize=True)
        assert "If you need help" in out
        assert "we can help your team daily." in out
        assert "Now, many sites use redirects for tracking." in out
        assert "Although this works, decide after you consider the result." in out
        assert sc["cliches_replaced"] >= 9

    def test_preposition_consuming_nominalizations(self):
        src = (
            "We need to conduct an analysis of crawl logs, perform a review of the sitemap, "
            "conduct an investigation into 404 spikes, and provide an explanation for the drop."
        )
        out, _ = clean_text(src, humanize=True)
        assert "analyze crawl logs" in out
        assert "review the sitemap" in out
        assert "investigate 404 spikes" in out
        assert "explain the drop" in out
        assert "analyze of" not in out
        assert "review of" not in out

    def test_leading_case_preserved_after_ellipsis(self):
        src = "The crawl slowed down... Subsequently, rankings dropped. Keep old tools... to compare logs."
        out, _ = clean_text(src, humanize=True)
        assert "... Then, rankings dropped." in out
        assert "... to compare logs." in out

    def test_humanize_false_leaves_prose_lossless(self):
        src = "In the event that\u200b the the page has a error,, stop."
        out, sc = clean_text(src, humanize=False)
        assert out == "In the event that the the page has a error,, stop."
        assert sc["invisible_chars_removed"] == 1
        assert sc["cliches_replaced"] == 0


class TestMechanicalGrammarFixes:
    def test_duplicate_words_removed_preserving_case_and_skip_list(self):
        src = "The the page is is slow, and we had had notes that that fix worked."
        out, sc = clean_text(src, humanize=True)
        assert "The page is slow" in out
        assert "had had" in out
        assert "that that" in out
        assert sc["cliches_replaced"] >= 2

    def test_article_agreement_vowel_and_consonant_words(self):
        src = (
            "Run a audit to find a error on a updated page. "
            "It is an unique setup with an URL and an major fix."
        )
        out, _ = clean_text(src, humanize=True)
        assert "an audit" in out
        assert "an error" in out
        assert "an updated page" in out
        assert "a unique setup" in out
        assert "a URL" in out
        assert "a major fix" in out

    def test_double_punctuation_cleanup_preserves_ellipsis_and_code(self):
        src = (
            "Check speed,, crawl budget;; and links,. Done.. Next, wait... "
            "Use e.g., sitemaps, `a::before`, and `../config.json`."
        )
        out, _ = clean_text(src, humanize=True)
        assert "speed, crawl budget; and links." in out
        assert "Done. Next," in out
        assert "wait..." in out
        assert "e.g., sitemaps" in out
        assert "`a::before`" in out
        assert "`../config.json`" in out

    def test_code_url_and_latex_immunity_with_new_rules(self):
        src = (
            "In order to test, check https://example.com/in-the-event-that, "
            "inline `the the a error,,`, and ```python\n# make a decision\nx = 1\n``` "
            "plus $a + b$."
        )
        out, _ = clean_text(src, humanize=True)
        assert out.startswith("To test, check https://example.com/in-the-event-that,")
        assert "`the the a error,,`" in out
        assert "# make a decision" in out
        assert "$a + b$" in out

    def test_idempotency(self):
        src = (
            "In the event that the the site has a error,, we are able to perform an analysis "
            "on a regular basis... Subsequently, check `a::before` and https://example.com/a..b."
        )
        first, _ = clean_text(src, humanize=True)
        second, sc2 = clean_text(first, humanize=True)
        assert first == second
        assert sc2["cliches_replaced"] == 0


class TestStyleHints:
    def test_clean_prose_has_zero_style_hints(self):
        src = (
            "Fast pages hold readers. Clear internal links help Google find new posts fast. "
            "Start with broken redirects and slow scripts before redesigning anything."
        )
        _, sc = clean_text(src, humanize=True)
        assert sc["style_hints"] == []

    def test_repeated_opener_cracku_style(self):
        src = (
            "Candidates must submit the form online before Friday. "
            "Candidates should keep a copy of the receipt. "
            "Candidates can download the admit card next month. "
            "The final schedule stays on the official portal."
        )
        _, sc = clean_text(src, humanize=True)
        types = {h["type"]: h for h in sc["style_hints"]}
        assert "repeated_opener" in types
        assert "Candidates" in types["repeated_opener"]["label"]
        assert "3" in types["repeated_opener"]["label"]

    def test_repeated_bigram_opener(self):
        src = (
            "The institute published the shortlist on Tuesday. "
            "The institute expects documents within seven days. "
            "The institute will email interview slots shortly."
        )
        _, sc = clean_text(src, humanize=True)
        types = {h["type"]: h for h in sc["style_hints"]}
        assert "repeated_opener" in types
        assert "The institute" in types["repeated_opener"]["label"]

    def test_long_sentence_hint(self):
        vocab = [
            "search", "engines", "crawl", "pages", "slowly", "when", "server", "response",
            "times", "climb", "past", "several", "hundred", "milliseconds", "during", "peak",
            "traffic", "windows", "across", "multiple", "regional", "nodes", "that", "share",
            "database", "connections", "without", "proper", "caching", "layers", "configured",
            "ahead", "of", "major", "product", "launches", "every", "single", "quarter", "worldwide"
        ]
        src = " ".join(vocab) + "."
        _, sc = clean_text(src, humanize=False)
        types = {h["type"]: h for h in sc["style_hints"]}
        assert "long_sentence" in types
        assert "40w" in types["long_sentence"]["label"]

    def test_passive_voice_hint_and_adjective_exclusion(self):
        adj_only = "The tool is used daily. The site is based in India. The server is located nearby."
        _, sc_adj = clean_text(adj_only, humanize=True)
        assert all(h["type"] != "passive_voice" for h in sc_adj["style_hints"])

        passive = "The report was written by the team. The changes were deployed after midnight."
        _, sc_pass = clean_text(passive, humanize=True)
        types = {h["type"]: h for h in sc_pass["style_hints"]}
        assert "passive_voice" in types
        assert "2" in types["passive_voice"]["label"]

    def test_fluff_adverbs_hint(self):
        one = "This test is very helpful."
        _, sc_one = clean_text(one, humanize=True)
        assert all(h["type"] != "adverbs" for h in sc_one["style_hints"])

        many = "This guide is very simple and really easy to read, actually."
        _, sc_many = clean_text(many, humanize=True)
        types = {h["type"]: h for h in sc_many["style_hints"]}
        assert "adverbs" in types
        assert "3" in types["adverbs"]["label"]
        assert "very" in types["adverbs"]["detail"]
