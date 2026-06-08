from __future__ import annotations

import asyncio
import html
import json
import os
import re
import sys
import traceback
from dataclasses import dataclass
from typing import Any

from curl_cffi import requests
from mcp.server.fastmcp import FastMCP


mcp = FastMCP("midjourney")


AUTH_COOKIE_R = "__Host-Midjourney.AuthUserTokenV3_r"
AUTH_COOKIE_I = "__Host-Midjourney.AuthUserTokenV3_i"


@dataclass(frozen=True)
class Config:
    token_r: str | None
    token_i: str | None
    api_base: str = "www.midjourney.com"
    suffix: str = "--v 8.1"
    job_timeout_sec: int = 300
    channel_id: str | None = None

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            token_r=os.getenv("TOKEN_R"),
            token_i=os.getenv("TOKEN_I"),
            api_base=normalize_host(os.getenv("API_BASE", "www.midjourney.com")),
            suffix=os.getenv("SUFFIX", "--v 8.1"),
            job_timeout_sec=int(os.getenv("MJ_JOB_TIMEOUT_SEC", "300")),
            channel_id=os.getenv("CHANNEL_ID"),
        )


def normalize_host(host: str) -> str:
    return host.removeprefix("https://").removeprefix("http://").rstrip("/")


def make_cookie_header(token_r: str, token_i: str) -> str:
    return f"{AUTH_COOKIE_R}={token_r}; {AUTH_COOKIE_I}={token_i}"


def require_credentials(config: Config) -> tuple[str, str]:
    if not config.token_r or not config.token_i:
        raise RuntimeError("Missing TOKEN_R or TOKEN_I")
    return config.token_r, config.token_i


def initial_auth_from_html(document: str) -> dict[str, Any] | None:
    match = re.search(
        r"<script[^>]+id=[\"']initialProps[\"'][^>]*>(.*?)</script>",
        document,
        flags=re.DOTALL,
    )
    if not match:
        return None

    props = json.loads(html.unescape(match.group(1)))
    user = props.get("initialAuthUser") or {}
    if not user.get("id"):
        return None

    return {
        "user_id": user.get("id"),
        "email": user.get("email"),
    }


def get_initial_auth(config: Config) -> dict[str, Any] | None:
    token_r, token_i = require_credentials(config)
    headers = {
        "cookie": make_cookie_header(token_r, token_i),
        "Referer": f"https://{config.api_base}/",
        "accept": "text/html,*/*",
        "accept-language": "en-US,en;q=0.8",
        "x-csrf-protection": "1",
    }

    attempts: list[str] = []
    for _ in range(2):
        for path in ("/", "/explore?tab=top"):
            response = requests.get(
                f"https://{config.api_base}{path}",
                headers=headers,
                impersonate="chrome",
                timeout=30,
            )
            if response.status_code != 200:
                attempts.append(f"{path}:status={response.status_code}")
                continue

            auth = initial_auth_from_html(response.text)
            attempts.append(
                f"{path}:status=200:initialProps={'initialProps' in response.text}:userId={bool(auth)}"
            )
            if auth:
                return auth

    print(f"Midjourney auth not found: {'; '.join(attempts)}", file=sys.stderr)
    return None


def submit_job(prompt: str, channel_id: str, config: Config) -> str | None:
    token_r, token_i = require_credentials(config)
    headers = {
        "cookie": make_cookie_header(token_r, token_i),
        "Referer": f"https://{config.api_base}/",
        "Referrer-Policy": "origin-when-cross-origin",
        "accept": "*/*",
        "accept-language": "en-US,en;q=0.8",
        "content-type": "application/json",
        "priority": "u=1, i",
        "sec-ch-ua-mobile": "?0",
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
        "x-csrf-protection": "1",
    }
    body = {
        "f": {"mode": "fast", "private": False},
        "channelId": channel_id,
        "metadata": {
            "imagePrompts": 0,
            "imageReferences": 0,
            "characterReferences": 0,
            "depthReferences": 0,
            "lightboxOpen": "",
        },
        "t": "imagine",
        "prompt": prompt,
    }

    response = requests.post(
        f"https://{config.api_base}/api/submit-jobs",
        data=json.dumps(body),
        headers=headers,
        impersonate="chrome",
        timeout=30,
    )
    if response.status_code != 200:
        print(f"Midjourney submit failed: {response.status_code} {response.text}", file=sys.stderr)
        return None

    payload = response.json()
    try:
        return payload["success"][0]["job_id"]
    except (KeyError, IndexError, TypeError):
        print(f"Midjourney submit response did not include job_id: {payload}", file=sys.stderr)
        return None


def get_recent_jobs(user_id: str, config: Config) -> list[dict[str, Any]]:
    token_r, token_i = require_credentials(config)
    headers = {
        "cookie": make_cookie_header(token_r, token_i),
        "content-type": "application/json",
        "x-csrf-protection": "1",
        "origin": f"https://{config.api_base}",
        "referer": f"https://{config.api_base}/",
        "accept": "*/*",
    }
    response = requests.get(
        f"https://{config.api_base}/api/imagine?user_id={user_id}&page_size=20",
        headers=headers,
        impersonate="chrome",
        timeout=30,
    )
    if response.status_code != 200:
        print(f"Midjourney jobs poll failed: {response.status_code} {response.text}", file=sys.stderr)
        return []

    payload = response.json()
    jobs = payload.get("data") if isinstance(payload, dict) else payload
    return jobs if isinstance(jobs, list) else []


async def wait_for_job(job_id: str, user_id: str, config: Config) -> bool:
    deadline = asyncio.get_running_loop().time() + config.job_timeout_sec
    while asyncio.get_running_loop().time() < deadline:
        jobs = await asyncio.to_thread(get_recent_jobs, user_id, config)
        for job in jobs:
            if isinstance(job, dict) and job.get("id") == job_id:
                return True
        await asyncio.sleep(5)
    return False


def image_urls(job_id: str) -> list[str]:
    return [f"https://cdn.midjourney.com/{job_id}/0_{index}.png" for index in range(4)]


def markdown_result(job_id: str, ready: bool) -> str:
    urls = image_urls(job_id)
    heading = "Midjourney images" if ready else "Midjourney job submitted; images may still be processing"
    lines = [f"---\n{heading}\n"]
    lines.extend(f"![Image {index + 1}]({url})" for index, url in enumerate(urls))
    return "\n\n".join(lines)


def build_prompt(prompt: str, aspect_ratio: str, suffix: str) -> str:
    parts = [prompt.strip(), f"--ar {aspect_ratio.strip()}"]
    if suffix.strip():
        parts.append(suffix.strip())
    return " ".join(parts)


async def generate(prompt: str, aspect_ratio: str, config: Config | None = None) -> str:
    config = config or Config.from_env()
    auth = get_initial_auth(config)
    if not auth or not auth.get("user_id"):
        return "Error: Failed to read Midjourney user id from the signed-in web session"

    user_id = str(auth["user_id"])
    channel_id = config.channel_id or f"singleplayer_{user_id}"
    job_prompt = build_prompt(prompt, aspect_ratio, config.suffix)
    job_id = submit_job(job_prompt, channel_id, config)
    if not job_id:
        return "Error: Failed to submit Midjourney job"

    ready = await wait_for_job(job_id, user_id, config)
    return markdown_result(job_id, ready)


@mcp.tool()
async def generating_image(prompt: str, aspect_ratio: str) -> str:
    """Generate an image with Midjourney.

    Args:
        prompt: English image prompt. Additional Midjourney parameters can be included.
        aspect_ratio: Aspect ratio such as "16:9", "4:3", or "3:4".
    """
    try:
        return await generate(prompt, aspect_ratio)
    except Exception as exc:  # pragma: no cover - MCP should return errors as text
        formatted = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        return f"Error: {exc}, Traceback: {formatted}"


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

