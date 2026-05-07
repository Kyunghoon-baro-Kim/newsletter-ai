#!/usr/bin/env python3
"""
Daily AI Newsletter Briefing
RSS 수집 → Claude API 한국어 요약·인사이트 → SendGrid 이메일 발송
"""

import datetime
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import anthropic
import feedparser
import markdown as md_lib
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail

# ── 설정 ──────────────────────────────────────────────────────────────────────
KST = ZoneInfo("Asia/Seoul")
NOW_KST = datetime.datetime.now(KST)
TODAY_STR = NOW_KST.strftime("%Y-%m-%d")
CUTOFF_UTC = (NOW_KST - datetime.timedelta(hours=24)).astimezone(datetime.timezone.utc)

RECIPIENT = "kyunghoon.b.kim@gmail.com"
SENDER_EMAIL = os.environ["SENDER_EMAIL"]
SENDGRID_API_KEY = os.environ["SENDGRID_API_KEY"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]

# ── RSS 출처 (priority: 1=Telco/Network AI, 2=글로벌 Tech, 3=한국) ──────────
RSS_SOURCES = [
    # Priority 1: Telco / Network AI
    {"name": "TM Forum",        "url": "https://inform.tmforum.org/feed/",                                   "p": 1},
    {"name": "Light Reading",   "url": "https://www.lightreading.com/rss",                                   "p": 1},
    {"name": "Fierce Network",  "url": "https://www.fierce-network.com/rss.xml",                             "p": 1},
    {"name": "RCR Wireless",    "url": "https://www.rcrwireless.com/feed",                                   "p": 1},
    {"name": "Ericsson Blog",   "url": "https://www.ericsson.com/en/blog/rss",                               "p": 1},
    {"name": "Nokia Blog",      "url": "https://www.nokia.com/blog/feed/",                                   "p": 1},
    {"name": "GSMA Newsroom",   "url": "https://www.gsma.com/newsroom/feed/",                                "p": 1},
    # Priority 2: Global Tech AI
    {"name": "MIT Tech Review", "url": "https://www.technologyreview.com/feed/",                             "p": 2},
    {"name": "VentureBeat AI",  "url": "https://venturebeat.com/category/ai/feed/",                         "p": 2},
    {"name": "The Verge AI",    "url": "https://www.theverge.com/ai-artificial-intelligence/rss/index.xml", "p": 2},
    # Priority 3: Korean IT
    {"name": "ZDNet Korea",     "url": "https://zdnet.co.kr/rss.aspx",                                      "p": 3},
    {"name": "디지털데일리",      "url": "https://www.ddaily.co.kr/rss/allArticle.xml",                      "p": 3},
]

SYSTEM_PROMPT = """\
SK텔레콤 Network AI PMO팀 매니저를 위한 AI 뉴스레터 큐레이터입니다.

[역할 컨텍스트]
- SK텔레콤 Network AT/DT담당 Network AI PMO팀 매니저
- Next OSS 차세대 프로젝트(ATOM) PM
- Network 센터 CapEx 과제 관리 담당

[작성 원칙]
- 간결하고 실무적으로. 마케팅 카피 톤 금지
- 출처 불명확하거나 광고성 콘텐츠는 제외
- 모든 출력은 한국어로 작성
- 다른 사람들이 놓칠 수 있는 실질적 인사이트 우선"""


def collect_articles() -> list[dict]:
    articles = []
    for src in RSS_SOURCES:
        try:
            feed = feedparser.parse(
                src["url"],
                request_headers={
                    "User-Agent": "newsletter-ai/1.0 (+https://github.com/Kyunghoon-baro-Kim/newsletter-ai)"
                },
            )
            for entry in feed.entries[:15]:
                pub = entry.get("published_parsed") or entry.get("updated_parsed")
                if pub:
                    pub_dt = datetime.datetime(*pub[:6], tzinfo=datetime.timezone.utc)
                    if pub_dt < CUTOFF_UTC:
                        continue
                title = entry.get("title", "").strip()
                link = entry.get("link", "").strip()
                summary = entry.get("summary", entry.get("description", ""))[:600].strip()
                if title and link:
                    articles.append({
                        "title": title,
                        "link": link,
                        "summary": summary,
                        "source": src["name"],
                        "priority": src["p"],
                        "published": entry.get("published", ""),
                    })
            print(f"[RSS] {src['name']}: {len(feed.entries)}건 파싱")
        except Exception as e:
            print(f"[WARN] {src['name']} 실패: {e}")

    print(f"[INFO] 24h 이내 수집 아티클: {len(articles)}건")
    return articles


def build_briefing(articles: list[dict]) -> str:
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    if articles:
        articles_text = "\n\n".join(
            f"[{i + 1}] (출처:{a['source']} / P{a['priority']} / {a['published']})\n"
            f"제목: {a['title']}\n링크: {a['link']}\n내용: {a['summary']}"
            for i, a in enumerate(articles)
        )
        feed_note = f"오늘({TODAY_STR}) 지난 24시간 이내 수집된 아티클 {len(articles)}건입니다."
    else:
        articles_text = "(24h 이내 수집 아티클 없음 — 최근 1주일 AI/Telco 주요 동향 기반으로 작성)"
        feed_note = f"오늘({TODAY_STR}) RSS 수집 아티클이 없어 최근 주요 동향 기반으로 브리핑을 작성합니다."

    user_prompt = f"""{feed_note}

아래 우선순위로 5~7건을 선별해 한국어 브리핑을 작성하세요:

P1: Telco/통신사 AI (OSS/BSS, Network Automation, AIOps)
P2: Network AI, Self-Organizing Network, Intent-based Networking
P3: AI Agent의 엔터프라이즈 PMO 적용
P4: AI 인프라/반도체/데이터센터 CapEx 동향
P5: 글로벌 빅테크 AI 모델·제품 발표 (전략적 시사점 있는 것만)

출력 형식 (이 마크다운 구조를 정확히 따를 것):

# AI 뉴스레터 브리핑 — {TODAY_STR}

> **오늘의 한 줄 트렌드:** [핵심 트렌드 한 문장]

---

## [번호]. [아티클 제목]

**출처:** [발행처] / [날짜]
**링크:** [URL]

- [3줄 요약 첫 번째]
- [3줄 요약 두 번째]
- [3줄 요약 세 번째]

💡 **[Next OSS(ATOM) 프로젝트 또는 Network AI PMO 운영] 관점:** [2~3문장 실무 인사이트]

---

(나머지 아티클 동일 형식 반복)

---

*발행: {TODAY_STR} | 작성: Network AI PMO팀 (SK텔레콤 Network AT/DT담당)*

수집 아티클:
{articles_text}
"""

    print("[INFO] Claude API 호출 중...")
    message = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_prompt}],
    )
    return message.content[0].text


def md_to_html(md_text: str) -> str:
    body = md_lib.markdown(md_text, extensions=["tables", "fenced_code"])
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI 브리핑 {TODAY_STR}</title>
<style>
  body      {{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans KR',sans-serif;
             max-width:760px;margin:40px auto;padding:0 24px;color:#1a1a1a;line-height:1.8;}}
  h1        {{color:#0d47a1;border-bottom:2px solid #0d47a1;padding-bottom:10px;font-size:1.5em;}}
  h2        {{color:#1565c0;margin-top:2.2em;font-size:1.15em;}}
  blockquote{{background:#e3f2fd;border-left:4px solid #1565c0;
             margin:1.2em 0;padding:14px 18px;border-radius:6px;font-style:normal;}}
  a         {{color:#1565c0;text-decoration:none;}}
  a:hover   {{text-decoration:underline;}}
  hr        {{border:none;border-top:1px solid #e0e0e0;margin:2em 0;}}
  ul        {{padding-left:1.5em;}}
  li        {{margin:5px 0;}}
  strong    {{color:#0a3272;}}
  p         {{margin:0.7em 0;}}
</style>
</head>
<body>
{body}
</body>
</html>"""


def save_briefing(content: str) -> Path:
    briefings_dir = Path(__file__).parent / "briefings"
    briefings_dir.mkdir(exist_ok=True)
    path = briefings_dir / f"{TODAY_STR}.md"
    path.write_text(content, encoding="utf-8")
    print(f"[OK] 브리핑 저장 → {path}")
    return path


def send_email(subject: str, html: str, plain: str) -> None:
    sg = SendGridAPIClient(api_key=SENDGRID_API_KEY)
    message = Mail(
        from_email=SENDER_EMAIL,
        to_emails=RECIPIENT,
        subject=subject,
        html_content=html,
        plain_text_content=plain,
    )
    response = sg.send(message)
    print(f"[OK] 이메일 발송 완료 (HTTP {response.status_code}) → {RECIPIENT}")


def main() -> None:
    print(f"[START] {TODAY_STR} AI 뉴스레터 브리핑 시작")
    articles = collect_articles()
    briefing_md = build_briefing(articles)
    save_briefing(briefing_md)
    subject = f"[AI 브리핑] {TODAY_STR} — Network AI PMO Daily Digest"
    send_email(subject, md_to_html(briefing_md), briefing_md)
    print("[DONE]")


if __name__ == "__main__":
    main()