"""
Tests des fonctions utilitaires pures (utils.py). Ne nécessite ni token
Discord ni connexion MongoDB -- s'exécute avec : pytest tests/
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import (
    parse_duration,
    check_caps,
    check_banned_words,
    check_banned_domains,
    check_any_link,
    looks_like_question,
    match_faq_entries,
    is_mention_spam,
    detect_phone_number,
    detect_address_hint,
    detect_raid_username_pattern,
    parse_bounded_number,
    normalize_banned_word,
    normalize_domain,
    parse_lines_list,
    AllStrategiesFailed,
    build_extraction_strategies,
    to_soundcloud_search,
    run_extraction_strategies,
    format_uptime,
)


class TestParseDuration:
    def test_minutes(self):
        assert parse_duration("30m") == 30 * 60

    def test_hours(self):
        assert parse_duration("2h") == 2 * 3600

    def test_days(self):
        assert parse_duration("1d") == 86400

    def test_weeks(self):
        assert parse_duration("1w") == 604800

    def test_seconds(self):
        assert parse_duration("45s") == 45

    def test_uppercase_and_whitespace(self):
        assert parse_duration("  2H  ") == 2 * 3600

    def test_invalid_unit(self):
        assert parse_duration("5x") == -1

    def test_invalid_format(self):
        assert parse_duration("soon") == -1

    def test_empty_string(self):
        assert parse_duration("") == -1

    def test_negative_not_matched(self):
        assert parse_duration("-5m") == -1


class TestCheckCaps:
    def test_all_caps_flagged(self):
        assert check_caps("THIS MESSAGE IS SHOUTING AT EVERYONE") is True

    def test_normal_text_not_flagged(self):
        assert check_caps("this is a normal message, nothing wrong here") is False

    def test_too_short_to_flag(self):
        # En dessous de CAPS_MIN_LENGTH (10), jamais flag même si 100% majuscules
        assert check_caps("HI") is False

    def test_mixed_case_below_threshold(self):
        assert check_caps("Hello there, how are you doing today?") is False

    def test_custom_threshold_via_cfg(self):
        content = "Some Caps Here"  # ratio de majuscules modéré
        assert check_caps(content, cfg={"automod_caps_ratio": 0.01}) is True
        assert check_caps(content, cfg={"automod_caps_ratio": 0.99}) is False


class TestCheckBannedWords:
    def test_exact_word_match(self):
        assert check_banned_words("you are a badword honestly", ["badword"]) is True

    def test_case_insensitive(self):
        assert check_banned_words("you are a BADWORD honestly", ["badword"]) is True

    def test_whole_word_only_no_substring_match(self):
        # "class" contient "ass" mais ne doit pas déclencher un faux positif
        assert check_banned_words("I love my class today", ["ass"]) is False

    def test_no_match(self):
        assert check_banned_words("this is a totally clean message", ["badword"]) is False

    def test_empty_banned_list(self):
        assert check_banned_words("anything goes here", []) is False


class TestCheckBannedDomains:
    def test_exact_domain_match(self):
        assert check_banned_domains("check http://evil.com/page", ["evil.com"]) is True

    def test_subdomain_also_blocked(self):
        assert check_banned_domains("visit http://sub.evil.com/x", ["evil.com"]) is True

    def test_unrelated_domain_not_blocked(self):
        assert check_banned_domains("visit http://notevil.com/x", ["evil.com"]) is False

    def test_no_links_in_message(self):
        assert check_banned_domains("just a normal message, no links", ["evil.com"]) is False

    def test_https_and_http_both_detected(self):
        assert check_banned_domains("https://evil.com", ["evil.com"]) is True

    def test_empty_banned_list(self):
        assert check_banned_domains("http://anything.com", []) is False


class TestCheckAnyLink:
    def test_http_link_detected(self):
        assert check_any_link("check this http://example.com") is True

    def test_https_link_detected(self):
        assert check_any_link("check this https://example.com/page") is True

    def test_no_link(self):
        assert check_any_link("just a normal message") is False

    def test_bare_domain_without_scheme_not_detected(self):
        # Volontairement : sans http(s)://, ce n'est pas traité comme un lien
        # (limitation connue, cohérente avec URL_RE utilisé ailleurs dans le projet)
        assert check_any_link("visit example.com") is False


class TestLooksLikeQuestion:
    def test_question_mark(self):
        assert looks_like_question("tu fais quoi ?") is True

    def test_french_starter_comment(self):
        assert looks_like_question("comment on fait pour rejoindre le serveur") is True

    def test_french_starter_est_ce_que(self):
        assert looks_like_question("est-ce que le bot marche encore") is True

    def test_english_starter_how(self):
        assert looks_like_question("how do I reset my warns") is True

    def test_english_starter_can_you(self):
        assert looks_like_question("can you help me with roles") is True

    def test_statement_not_a_question(self):
        assert looks_like_question("le serveur est en maintenance") is False

    def test_empty_message(self):
        assert looks_like_question("") is False


class TestMatchFaqEntries:
    def test_single_match(self):
        entries = [{"id": "1", "keywords": ["règles"], "response": "voir #règles"}]
        assert match_faq_entries("c'est quoi les règles ?", entries) == entries

    def test_multiple_keywords_one_entry(self):
        entries = [{"id": "1", "keywords": ["règles", "reglement"], "response": "voir #règles"}]
        assert match_faq_entries("le reglement du serveur ?", entries) == entries

    def test_multiple_entries_match(self):
        entries = [
            {"id": "1", "keywords": ["règles"], "response": "a"},
            {"id": "2", "keywords": ["boost"], "response": "b"},
        ]
        result = match_faq_entries("les règles et le boost ça marche comment ?", entries)
        assert result == entries

    def test_no_match(self):
        entries = [{"id": "1", "keywords": ["règles"], "response": "a"}]
        assert match_faq_entries("il fait beau aujourd'hui", entries) == []

    def test_word_boundary_no_partial_match(self):
        # "reg" ne doit pas matcher "regarder" -- mot entier uniquement
        entries = [{"id": "1", "keywords": ["reg"], "response": "a"}]
        assert match_faq_entries("je vais regarder un film", entries) == []

    def test_empty_entries(self):
        assert match_faq_entries("comment ça marche ?", []) == []


class TestIsMentionSpam:
    def test_mass_mention_always_flagged(self):
        assert is_mention_spam(mention_count=0, has_mass_mention=True, threshold=5) is True

    def test_under_threshold(self):
        assert is_mention_spam(mention_count=3, has_mass_mention=False, threshold=5) is False

    def test_at_threshold(self):
        assert is_mention_spam(mention_count=5, has_mass_mention=False, threshold=5) is True


class TestDetectPhoneNumber:
    def test_structured_international_format(self):
        assert detect_phone_number("call me at +33 6 12 34 56 78") == "high"

    def test_structured_local_format(self):
        assert detect_phone_number("06.12.34.56.78 appelle moi") == "high"

    def test_bare_digit_run_is_low_confidence(self):
        assert detect_phone_number("my id is 1234567890") == "low"

    def test_no_match(self):
        assert detect_phone_number("let's meet at 5pm tomorrow") is None

    def test_short_number_not_flagged(self):
        assert detect_phone_number("I'm 25 years old") is None


class TestDetectAddressHint:
    def test_number_plus_street_word(self):
        assert detect_address_hint("I live at 12 rue de la paix") is True

    def test_street_word_without_number(self):
        assert detect_address_hint("meet me on main street sometime") is False

    def test_number_without_street_word(self):
        assert detect_address_hint("I scored 12 points today") is False

    def test_no_match(self):
        assert detect_address_hint("hello there") is False


class TestDetectRaidUsernamePattern:
    def test_common_prefix_detected(self):
        assert detect_raid_username_pattern(["RaidBot001", "RaidBot002", "RaidBot003"]) is True

    def test_digit_suffix_pattern_detected(self):
        assert detect_raid_username_pattern(["User8291", "Member4471", "Guest9931"]) is True

    def test_normal_usernames_not_flagged(self):
        assert detect_raid_username_pattern(["Alice", "Bob", "Charlie"]) is False

    def test_too_few_to_judge(self):
        assert detect_raid_username_pattern(["RaidBot001", "RaidBot002"]) is False


class TestParseBoundedNumber:
    def test_int_in_range(self):
        assert parse_bounded_number("5", int, 1, 10) == 5

    def test_int_clamped_high(self):
        assert parse_bounded_number("500", int, 1, 10) == 10

    def test_int_clamped_low(self):
        assert parse_bounded_number("-3", int, 1, 10) == 1

    def test_int_rejects_fractional_decimal(self):
        import pytest
        with pytest.raises(ValueError):
            parse_bounded_number("5.9", int, 1, 10)

    def test_int_rejects_fractional_french_decimal(self):
        import pytest
        with pytest.raises(ValueError):
            parse_bounded_number("5,9", int, 1, 10)

    def test_int_accepts_integral_decimal_notation(self):
        assert parse_bounded_number("5,0", int, 1, 10) == 5

    def test_float_with_french_comma(self):
        assert parse_bounded_number("0,5", float, 0.1, 1.0) == 0.5

    def test_float_clamped(self):
        assert parse_bounded_number("2.0", float, 0.1, 1.0) == 1.0

    def test_whitespace_trimmed(self):
        assert parse_bounded_number("  7 ", int, 1, 10) == 7

    def test_garbage_raises(self):
        import pytest
        with pytest.raises(ValueError):
            parse_bounded_number("abc", int, 1, 10)

    def test_empty_raises(self):
        import pytest
        with pytest.raises(ValueError):
            parse_bounded_number("", int, 1, 10)

    def test_infinity_raises(self):
        import pytest
        with pytest.raises(ValueError):
            parse_bounded_number("inf", int, 1, 10)

    def test_nan_raises(self):
        import pytest
        with pytest.raises(ValueError):
            parse_bounded_number("nan", float, 0.1, 1.0)


class TestNormalizers:
    def test_banned_word_lowercased_and_trimmed(self):
        assert normalize_banned_word("  BadWord ") == "badword"

    def test_domain_strips_scheme_www_path(self):
        assert normalize_domain("https://www.Scam-Site.com/path?x=1") == "scam-site.com"

    def test_domain_plain(self):
        assert normalize_domain("  EXAMPLE.org ") == "example.org"

    def test_domain_keeps_subdomain(self):
        assert normalize_domain("http://sub.example.com") == "sub.example.com"


class TestParseLinesList:
    def test_dedupes_sorts_and_normalizes(self):
        raw = "Zeta\nalpha\nALPHA\n\n  beta  \n"
        assert parse_lines_list(raw, normalize_banned_word, 100, 100) == ["alpha", "beta", "zeta"]

    def test_handles_crlf(self):
        assert parse_lines_list("a\r\nb\r\n", normalize_banned_word, 100, 100) == ["a", "b"]

    def test_empty_input(self):
        assert parse_lines_list("", normalize_banned_word, 100, 100) == []

    def test_too_many_entries_raises(self):
        import pytest
        with pytest.raises(ValueError):
            parse_lines_list("a\nb\nc", normalize_banned_word, 2, 100)

    def test_entry_too_long_raises(self):
        import pytest
        with pytest.raises(ValueError):
            parse_lines_list("x" * 11, normalize_banned_word, 100, 10)

    def test_domains_normalized_per_line(self):
        raw = "https://www.A.com/x\nb.com"
        assert parse_lines_list(raw, normalize_domain, 100, 253) == ["a.com", "b.com"]


class TestBuildExtractionStrategies:
    def test_minimal_is_default_only(self):
        assert build_extraction_strategies(False, False, False) == ["default"]

    def test_embedded_only_with_js_runtime(self):
        assert "embedded" not in build_extraction_strategies(False, False, False)
        assert "embedded" in build_extraction_strategies(False, True, False)

    def test_cookies_only_if_configured(self):
        assert "cookies" not in build_extraction_strategies(False, True, True)
        assert "cookies" in build_extraction_strategies(True, True, True)

    def test_soundcloud_only_if_allowed(self):
        assert "soundcloud" not in build_extraction_strategies(True, True, False)
        assert "soundcloud" in build_extraction_strategies(True, True, True)

    def test_full_order_cookies_after_embedded_and_soundcloud_last(self):
        assert build_extraction_strategies(True, True, True) == ["default", "embedded", "cookies", "soundcloud"]

    def test_default_always_first(self):
        for cookies in (False, True):
            for js in (False, True):
                for sc in (False, True):
                    assert build_extraction_strategies(cookies, js, sc)[0] == "default"


class TestToSoundcloudSearch:
    def test_text_search_converted(self):
        assert to_soundcloud_search("ytsearch:daft punk one more time") == "scsearch1:daft punk one more time"

    def test_whitespace_trimmed(self):
        assert to_soundcloud_search("ytsearch:   hello  ") == "scsearch1:hello"

    def test_direct_url_not_converted(self):
        assert to_soundcloud_search("https://www.youtube.com/watch?v=abc") is None

    def test_empty_search_not_converted(self):
        assert to_soundcloud_search("ytsearch:   ") is None

    def test_other_prefix_not_converted(self):
        assert to_soundcloud_search("scsearch1:foo") is None


class _Retryable(Exception):
    pass


class TestRunExtractionStrategies:
    def test_first_success_wins_and_stops(self):
        calls = []
        def attempt(name):
            calls.append(name)
            return f"ok-{name}"
        result, used, errors = run_extraction_strategies(["a", "b"], attempt, lambda e: True)
        assert (result, used, errors, calls) == ("ok-a", "a", [], ["a"])

    def test_falls_through_retryable_errors_and_reports_them(self):
        def attempt(name):
            if name in ("a", "b"):
                raise _Retryable(f"{name} broke")
            return "finally"
        result, used, errors = run_extraction_strategies(["a", "b", "c"], attempt, lambda e: isinstance(e, _Retryable))
        assert result == "finally" and used == "c"
        assert errors == [("a", "a broke"), ("b", "b broke")]

    def test_non_retryable_error_is_raised_immediately(self):
        calls = []
        def attempt(name):
            calls.append(name)
            raise ValueError("real bug")
        import pytest
        with pytest.raises(ValueError):
            run_extraction_strategies(["a", "b"], attempt, lambda e: isinstance(e, _Retryable))
        assert calls == ["a"]  # la 2e stratégie n'est jamais tentée

    def test_all_fail_raises_with_every_error(self):
        def attempt(name):
            raise _Retryable(f"{name} failed")
        import pytest
        with pytest.raises(AllStrategiesFailed) as info:
            run_extraction_strategies(["a", "b"], attempt, lambda e: True)
        assert info.value.errors == [("a", "a failed"), ("b", "b failed")]
        assert "a: a failed" in str(info.value) and "b: b failed" in str(info.value)

    def test_empty_strategy_list_raises(self):
        import pytest
        with pytest.raises(AllStrategiesFailed):
            run_extraction_strategies([], lambda n: "x", lambda e: True)


class TestFormatUptime:
    def test_minutes_only(self):
        assert format_uptime(300) == "5m"

    def test_hours_and_minutes_shown_as_hours(self):
        # Sans jours, on affiche heures + minutes (voir implémentation)
        result = format_uptime(3 * 3600 + 5 * 60)
        assert "3h" in result

    def test_days_and_hours(self):
        result = format_uptime(2 * 86400 + 4 * 3600)
        assert "2d" in result and "4h" in result

    def test_zero_seconds(self):
        assert format_uptime(0) == "0m"
