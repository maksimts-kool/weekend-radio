from app.matching import iso_duration, score_result, split_artist_title


def test_split_topic_channel():
    assert split_artist_title("I Love You So", "The Walters - Topic") == ("The Walters", "I Love You So")


def test_split_dash_title_and_noise():
    assert split_artist_title("The Walters - I Love You So (Official Video)", "TheWaltersVEVO") == (
        "The Walters", "I Love You So")


def test_split_falls_back_to_channel():
    assert split_artist_title("Golden Hour", "JVKE") == ("JVKE", "Golden Hour")


def test_iso_duration():
    assert iso_duration("PT3M45S") == 225
    assert iso_duration("PT1H2M3S") == 3723
    assert iso_duration("") == 0


def test_score_prefers_studio_version():
    studio = score_result("The Walters", "I Love You So", "I Love You So", "The Walters - Topic", 161, 160)
    live = score_result("The Walters", "I Love You So", "The Walters - I Love You So (Live at KEXP)", "KEXP", 190, 160)
    cover = score_result("The Walters", "I Love You So", "I Love You So - piano cover", "Some Guy", 150, 160)
    assert studio > live and studio > cover and studio > 2.5


# ------------------------------------------------------------------ Unicode + recommendation filters

from app.matching import is_clean_title, norm  # noqa: E402
from app.planner import norm_key  # noqa: E402
from app.recommend import order_lb_radio  # noqa: E402


def test_cyrillic_titles_keep_their_identity():
    a = {"title": "С чистого листа", "artist": "Мумий Тролль"}
    b = {"title": "Так сильно", "artist": "Yulianna Karaulova"}
    assert norm("С чистого листа") == "счистоголиста"
    assert norm_key(a) != norm_key(b)
    assert norm_key(a) == norm_key({"title": "С чистого листа (Official Video)", "artist": "Мумий Тролль"})


def test_cyrillic_search_result_matches():
    s = score_result("Мумий Тролль", "С чистого листа", "С чистого листа", "Мумий Тролль - Topic", 237, 236)
    assert s > 2.5


def test_word_boundaries_for_bad_words():
    # "Alive" is not a live version; "Live" in brackets is.
    assert score_result("Sia", "Alive", "Alive", "Sia - Topic", 263) > score_result("Sia", "Alive", "Alive (Live)", "Sia", 263)
    assert is_clean_title("Alive")
    assert not is_clean_title("Alive (Live at Wembley)")


def test_clean_title_filter():
    assert is_clean_title("Feel Good")
    assert not is_clean_title("[untitled] (instrumental)")
    assert not is_clean_title("В платье белом (remix)")
    assert not is_clean_title("")


def test_order_lb_radio_round_robin_seed_last():
    data = {
        "seed": [{"recording_mbid": "s1", "total_listen_count": 99}],
        "a": [{"recording_mbid": "a1", "total_listen_count": 5}, {"recording_mbid": "a2", "total_listen_count": 50}],
        "b": [{"recording_mbid": "b1", "total_listen_count": 7}],
    }
    order = [r["recording_mbid"] for r in order_lb_radio(data, "seed")]
    assert order == ["a2", "b1", "s1", "a1"]
