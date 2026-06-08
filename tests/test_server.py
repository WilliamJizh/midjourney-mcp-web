import json

from midjourney_mcp_web.server import (
    Config,
    build_prompt,
    image_urls,
    initial_auth_from_html,
    markdown_result,
    normalize_host,
)


def test_normalize_host() -> None:
    assert normalize_host("https://www.midjourney.com/") == "www.midjourney.com"
    assert normalize_host("http://example.com") == "example.com"
    assert normalize_host("www.midjourney.com") == "www.midjourney.com"


def test_initial_auth_from_html() -> None:
    props = {"initialAuthUser": {"id": "user-123", "email": "person@example.com"}}
    html = f'<script id="initialProps" type="application/json">{json.dumps(props)}</script>'

    auth = initial_auth_from_html(html)

    assert auth == {"user_id": "user-123", "email": "person@example.com"}


def test_initial_auth_from_html_missing_user() -> None:
    html = '<script id="initialProps" type="application/json">{"initialAuthUser":null}</script>'

    assert initial_auth_from_html(html) is None


def test_image_urls() -> None:
    assert image_urls("job-id") == [
        "https://cdn.midjourney.com/job-id/0_0.png",
        "https://cdn.midjourney.com/job-id/0_1.png",
        "https://cdn.midjourney.com/job-id/0_2.png",
        "https://cdn.midjourney.com/job-id/0_3.png",
    ]


def test_markdown_result() -> None:
    result = markdown_result("job-id", ready=True)

    assert "Midjourney images" in result
    assert "![Image 1](https://cdn.midjourney.com/job-id/0_0.png)" in result


def test_build_prompt() -> None:
    config = Config(token_r="r", token_i="i", suffix="--v 8.1")

    assert build_prompt("Monet garden", "3:4", config.suffix) == "Monet garden --ar 3:4 --v 8.1"

