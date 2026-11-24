from reels.normalize import (
    entity_key, find_reel_shortcodes, github_repo, is_well_known, reel_url, site_domain, youtube_id,
)


def test_reel_shortcodes_from_share_links():
    text = """
    https://www.instagram.com/reel/DAbc123_-x/?igsh=MWQ1ZGUxMzBkMA==
    dup https://instagram.com/reel/DAbc123_-x/
    https://www.instagram.com/reels/Cxyz789/?utm_source=ig_web_copy_link
    https://www.instagram.com/p/C0post/ and https://m.instagram.com/someuser/reel/C1user/#frag
    not a reel: https://www.instagram.com/someuser/
    """
    assert find_reel_shortcodes(text) == ["DAbc123_-x", "Cxyz789", "C0post", "C1user"]


def test_reel_url_is_canonical():
    assert reel_url("Cxyz789") == "https://www.instagram.com/reel/Cxyz789/"


def test_github_repo_parsing():
    assert github_repo("https://github.com/All-Hands-AI/OpenHands") == ("All-Hands-AI", "OpenHands")
    assert github_repo("github.com/foo/bar.git") == ("foo", "bar")
    assert github_repo("https://www.github.com/foo/bar/tree/main/src?x=1") == ("foo", "bar")
    assert github_repo("foo/bar") == ("foo", "bar")
    assert github_repo("https://github.com/topics/agents") is None
    assert github_repo("OpenHands") is None


def test_entity_keys_dedupe_across_spellings():
    a = entity_key("github_repo", "OpenHands", "https://github.com/All-Hands-AI/OpenHands")
    b = entity_key("agent_skill", "openhands", "github.com/all-hands-ai/openhands/")
    c = entity_key("github_repo", "All-Hands-AI/OpenHands", None)
    assert a == b == c == "github:all-hands-ai/openhands"


def test_entity_key_fallbacks():
    assert entity_key("product", "Cursor", "https://www.cursor.com/") == "url:cursor.com"
    assert entity_key("model", "Qwen 3 Coder", None) == "name:model/qwen-3-coder"


def test_youtube_keys_keep_the_video_id():
    urls = [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s",
        "https://youtu.be/dQw4w9WgXcQ?si=abc",
        "https://m.youtube.com/watch?feature=share&v=dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    ]
    assert {entity_key("video", "x", u) for u in urls} == {"youtube:dQw4w9WgXcQ"}
    assert youtube_id("https://www.youtube.com/@somechannel") is None


def test_url_keys_keep_meaningful_query_but_drop_tracking():
    a = entity_key("website", "x", "https://news.ycombinator.com/item?id=123&utm_source=ig")
    b = entity_key("website", "x", "https://news.ycombinator.com/item?id=456")
    assert a == "url:news.ycombinator.com/item?id=123"
    assert a != b


def test_site_domain():
    assert site_domain("https://gemini.google.com/app") == "google.com"
    assert site_domain("https://www.screamingfrog.co.uk") == "screamingfrog.co.uk"
    # Shared hosting is the user's own site, not the platform's
    assert site_domain("https://walkinglabs.github.io/learn/") == "walkinglabs.github.io"
    assert site_domain(None) is None


def test_well_known_only_for_popular_sites_themselves():
    assert is_well_known("website", "https://www.yelp.com", 715, 5000)
    assert is_well_known("product", "https://www.linkedin.com/sales/", 18, 5000)
    assert not is_well_known("website", "https://herdr.dev", 14261, 5000)  # niche
    assert not is_well_known("website", "https://www.yelp.com", None, 5000)  # unranked
    assert not is_well_known("website", "https://www.yelp.com", 715, 0)  # disabled
    # Specific content on a big site stays visible
    assert not is_well_known("article", "https://x.com/someone/status/123", 30, 5000)
    assert not is_well_known("website", "https://github.com/marketplace/ecc-tools", 40, 5000)
    assert not is_well_known("model", "https://huggingface.co/baidu/Unlimited-OCR", 900, 5000)
