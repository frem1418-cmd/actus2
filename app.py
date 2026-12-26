"""Veille Actu : les actualités d'aujourd'hui et d'hier (heure de Paris)."""

import calendar
import html
import re
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta
from urllib.parse import parse_qs, quote_plus, urlparse
from zoneinfo import ZoneInfo

import feedparser
import numpy as np
import requests
import streamlit as st
import trafilatura
from fastembed import TextEmbedding
from streamlit.runtime.scriptrunner import add_script_run_ctx, get_script_run_ctx

st.set_page_config(page_title="Veille Actu", page_icon="📰", layout="wide",
                   initial_sidebar_state="collapsed")

PARIS = ZoneInfo("Europe/Paris")
TIMEOUT = 5  # secondes
PAGE_SIZE = 30
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; VeilleActu/1.0; lecteur RSS)",
    "Accept-Language": "fr,en;q=0.8",
}
GEN, TECH, SCI, ECO = ("Généraliste & International", "Tech & Numérique",
                       "Sciences & Environnement", "Économie & Société")
BING = "Recherches web"
MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
GOOGLE = "https://news.google.com/rss"
GOOGLE_FR = "hl=fr&gl=FR&ceid=FR:fr"
COLORS = {GEN: "#1d4ed8", TECH: "#7e22ce", SCI: "#047857", ECO: "#b45309",
          BING: "#0f766e"}
BING_URL = ("https://www.bing.com/news/search?q={}&format=rss&setlang=en-US"
            "&cc=US&qft=sortbydate%3d%221%22")

# (source, catégorie, langue, URL du flux)
FEEDS = [
    ("Google Actualités", GEN, "FR", f"{GOOGLE}?{GOOGLE_FR}"),
    ("Google Économie", ECO, "FR", f"{GOOGLE}/headlines/section/topic/BUSINESS?{GOOGLE_FR}"),
    ("Yahoo Actualités", GEN, "FR", "https://fr.news.yahoo.com/rss"),
    ("Yahoo Finance", ECO, "EN", "https://finance.yahoo.com/news/rssindex"),
    ("Franceinfo", GEN, "FR", "https://www.francetvinfo.fr/titres.rss"),
    ("RFI", GEN, "FR", "https://www.rfi.fr/fr/rss"),
    ("BBC News", GEN, "EN", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("Numerama", TECH, "FR", "https://www.numerama.com/feed/"),
    ("Ars Technica", TECH, "EN", "https://feeds.arstechnica.com/arstechnica/index"),
    ("The Verge", TECH, "EN", "https://www.theverge.com/rss/index.xml"),
    ("Reporterre", SCI, "FR", "https://reporterre.net/spip.php?page=backend"),
    ("Futura Sciences", SCI, "FR", "https://www.futura-sciences.com/rss/actualites.xml"),
    ("Science Daily", SCI, "EN", "https://www.sciencedaily.com/rss/all.xml"),
    ("La Tribune", ECO, "FR", "https://www.latribune.fr/feed.xml"),
    ("The Conversation", ECO, "FR", "https://theconversation.com/fr/articles.atom"),
    ("Bloomberg", ECO, "EN", "https://www.bloomberg.com/feeds/markets/news.rss"),
    ("Financial Times", ECO, "EN", "https://www.ft.com/markets?format=rss"),
    ("MarketWatch", ECO, "EN", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("WSJ Markets", ECO, "EN", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain"),
    ("NYT Business", ECO, "EN", "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml"),
    ("Investing.com", ECO, "FR", "https://fr.investing.com/rss/news.rss"),
    ("BFM Économie", ECO, "FR", "https://www.bfmtv.com/rss/economie"),
]

# Recherches Bing lancées à chaque actualisation : (nom, langue, requête)
SEARCHES = [
    ("CNBC", "EN", "site:cnbc.com stocks"),
    ("Reuters", "EN", "site:reuters.com stocks"),
    ("Yahoo Finance (Bing)", "EN", "site:finance.yahoo.com stocks"),
    ("Barron's", "EN", "site:barrons.com"),
    ("SpaceX", "EN", "SpaceX"),
    ("Federal Reserve", "EN", "Federal Reserve"),
    ("BBC / Guardian", "EN", "(site:bbc.com OR site:theguardian.com) markets economy"),
    ("Handelsblatt / Il Sole", "DE/IT", "(site:handelsblatt.com OR site:ilsole24ore.com)"),
    ("Economist / Euronews", "EN", "(site:economist.com OR site:euronews.com) business"),
    ("Nikkei / Japan Times", "EN", "(site:asia.nikkei.com OR site:japantimes.co.jp) business"),
    ("SCMP", "EN", "site:scmp.com economy"),
    ("Straits Times / CNA", "EN", "(site:straitstimes.com OR site:channelnewsasia.com) business"),
    ("Caixin", "EN", "site:caixinglobal.com"),
    ("Corée / Inde", "EN", "(site:en.yna.co.kr OR site:koreaherald.com OR "
                           "site:economictimes.indiatimes.com) economy"),
]
FEEDS += [(name, BING, lang, BING_URL.format(quote_plus(q)))
          for name, lang, q in SEARCHES]

CSS = """
<style>
.stApp, .stApp p, .stApp h1, .stApp h3 {
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
}
.block-container { padding-top: 3.5rem; max-width: 1280px; }
.badge { display: inline-block; color: #fff; border-radius: 4px;
         padding: 2px 8px; font-size: .75rem; font-weight: 600; }
.meta { font-size: .82rem; opacity: .75; margin: .4rem 0; }
.title { font-size: 1.08rem; font-weight: 700; line-height: 1.35; height: 4.4rem;
         display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical;
         overflow: hidden; }
.summary { font-size: .93rem; line-height: 1.5; height: 5.6rem; margin: .5rem 0;
           display: -webkit-box; -webkit-line-clamp: 4; -webkit-box-orient: vertical;
           overflow: hidden; }
.article p { font-size: 1.02rem; line-height: 1.65; }
@media (max-width: 640px) {
  .block-container { padding-left: .8rem; padding-right: .8rem; }
  .title, .summary { height: auto; }
}
</style>
"""


def clean(raw: str) -> str:
    """Retire les balises HTML et les espaces superflus."""
    text = re.sub(r"<[^>]+>", " ", raw or "")
    return " ".join(html.unescape(text).split())


def parse_feed(feed: tuple) -> list[dict]:
    """Télécharge et analyse un flux. Lève une exception en cas d'échec."""
    source, category, lang, url = feed
    response = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    parsed = feedparser.parse(response.content)
    if not parsed.entries:
        raise ValueError("flux vide ou illisible")

    articles = []
    for entry in parsed.entries:
        stamp = entry.get("published_parsed") or entry.get("updated_parsed")
        link = entry.get("link", "")
        publisher = source
        if category == BING:  # lien Bing : retrouver l'adresse de l'éditeur
            link = parse_qs(urlparse(link).query).get("url", [link])[0]
            publisher = entry.get("news_source") or source
        if not stamp or not link.startswith(("http://", "https://")):
            continue  # sans date fiable, le filtre temporel est impossible
        title = clean(entry.get("title", "Sans titre"))
        summary = clean(entry.get("summary", ""))[:500]
        origin = entry.get("source", {}).get("title")
        if origin:  # Google et Yahoo indiquent le média d'origine
            publisher = origin
        if url.startswith(GOOGLE):
            title = title.removesuffix(f" - {origin}")
            summary = ""  # Google ne fournit qu'une liste de liens
        articles.append({
            "source": publisher, "feed": source, "category": category, "lang": lang, "link": link,
            "title": title, "summary": summary,
            # feedparser fournit les dates en UTC
            "date": datetime.fromtimestamp(calendar.timegm(stamp), PARIS),
        })
    return articles


@st.cache_data(ttl=900, show_spinner=False)
def fetch_all() -> tuple[list[dict], list[str]]:
    """Interroge tous les flux en parallèle, avec un délai global."""
    pool = ThreadPoolExecutor(max_workers=len(FEEDS))
    futures = {pool.submit(parse_feed, f): f[0] for f in FEEDS}
    done, _ = wait(futures, timeout=TIMEOUT + 1)
    pool.shutdown(wait=False, cancel_futures=True)  # n'attend pas les retardataires

    articles, failed = {}, []
    for future, source in futures.items():
        if future in done and future.exception() is None:
            for article in future.result():
                articles.setdefault(article["link"], article)  # dédoublonnage
        else:
            failed.append(source)
    ordered = sorted(articles.values(), key=lambda a: a["date"], reverse=True)
    return ordered, failed


@st.cache_data(ttl=900, max_entries=100, show_spinner=False)
def fetch_search(query: str) -> list[dict]:
    """Recherche du mot-clé sur Bing et Google Actualités."""
    q = quote_plus(query)
    feeds = [(BING, BING, "EN", BING_URL.format(q)),
             (BING, GEN, "FR", f"{GOOGLE}/search?q={q}&{GOOGLE_FR}")]
    found = []
    for feed in feeds:
        try:
            found += parse_feed(feed)
        except Exception:
            pass
    if not found:
        raise ValueError("aucun résultat")  # non mis en cache
    return found


@st.cache_data(ttl=900, max_entries=200, show_spinner=False)
def extract_article(url: str) -> str:
    """Extrait le texte d'un article. Les échecs ne sont pas mis en cache."""
    response = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    text = trafilatura.extract(response.content, url=url,
                               include_comments=False, include_tables=False)
    if not text:
        raise ValueError("aucun texte extrait")
    return text


def split_text(text: str, size: int = 4000) -> list[str]:
    """Découpe un long texte en blocs, de préférence sur les fins de ligne."""
    blocks = []
    while len(text) > size:
        cut = text.rfind("\n", 0, size)
        if cut <= 0:
            cut = text.rfind(" ", 0, size)
        if cut <= 0:
            cut = size
        blocks.append(text[:cut])
        text = text[cut:].lstrip()
    return blocks + [text]


@st.cache_data(ttl=86400, max_entries=2000, show_spinner=False)
def translate(text: str) -> str:
    """Traduction vers le français (service Google non officiel, sans clé)."""
    output = []
    for block in split_text(text):
        response = requests.post(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "auto", "tl": "fr", "dt": "t"},
            data={"q": block}, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        output.append("".join(part[0] for part in response.json()[0] if part[0]))
    return "\n".join(output)


def translate_card(article: dict) -> dict:
    """Traduit titre et résumé ; garde l'original en cas d'échec."""
    if article["lang"] == "FR":
        return article
    try:
        title, _, summary = translate(
            f"{article['title']}\n{article['summary']}").partition("\n")
    except Exception:
        return article
    return {**article, "title": title, "summary": summary, "translated": True}


@st.dialog("Lecture", width="large")
def read_article(article: dict) -> None:
    st.subheader(article["title"])
    st.caption(f"{article['source']}, {date_label(article['date'])}")
    try:
        with st.spinner("Chargement de l'article…"):
            text = extract_article(article["link"])
            if article.get("translated"):
                try:
                    text = translate(text)
                    st.caption("Traduit automatiquement.")
                except Exception:
                    st.caption("Traduction indisponible : texte original.")
        body = "".join(f"<p>{html.escape(p)}</p>"
                       for p in text.split("\n") if p.strip())
        st.markdown(f'<div class="article">{body}</div>', unsafe_allow_html=True)
        st.caption("Extraction automatique : vérifiez l'original si le texte semble incomplet.")
    except Exception:
        st.warning("Le texte n'a pas pu être récupéré. Ouvrez l'article d'origine.")
        if article["summary"]:
            st.text(article["summary"])
    st.link_button("Ouvrir l'article d'origine", article["link"], width="stretch")


@st.cache_resource(show_spinner=False)
def load_model() -> TextEmbedding:
    """Modèle multilingue gratuit, exécuté sur la machine (sans clé)."""
    return TextEmbedding(MODEL)


@st.cache_data(ttl=900, max_entries=20, show_spinner=False)
def embed(titles: tuple[str, ...]) -> np.ndarray:
    vectors = np.array(list(load_model().embed(list(titles))))
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def group_events(articles: list[dict], threshold: float) -> list[dict]:
    """Une seule actualité par événement : la première publiée."""
    if not articles:
        return []
    ordered = sorted(articles, key=lambda a: a["date"])
    vectors = embed(tuple(a["title"] for a in ordered))
    kept, rows = [], []
    for i, article in enumerate(ordered):
        text = f"{article['title']} {article['summary']}"
        if rows:
            scores = vectors[rows] @ vectors[i]
            best = int(scores.argmax())
            if scores[best] >= threshold:
                kept[best]["others"].add(article["source"])
                kept[best]["text"] += f" {text}"
                continue
        rows.append(i)
        kept.append({**article, "others": set(), "text": text})
    return kept[::-1]


def date_label(date: datetime) -> str:
    today = datetime.now(PARIS).date()
    day = "Aujourd'hui" if date.date() == today else "Hier"
    return f"{day} à {date:%H:%M}"


def render_card(article: dict) -> None:
    e = html.escape
    with st.container(border=True):
        st.markdown(
            f'<span class="badge" style="background:{COLORS[article["category"]]}">'
            f'{e(article["category"])}</span>'
            f'<div class="meta">{e(article["source"])} ({article["lang"]}'
            f'{", traduit" if article.get("translated") else ""}), '
            f'{date_label(article["date"])}</div>'
            f'<div class="title">{e(article["title"])}</div>'
            f'<div class="summary">{e(article["summary"] or "Pas de résumé disponible.")}</div>',
            unsafe_allow_html=True,
        )
        others = sorted(article.get("others", set()) - {article["source"]})
        if others:
            st.caption(f"Premier publié. Aussi chez {len(others)} autre(s) média(s).",
                       help=", ".join(others))
        if st.button("Lire l'article complet", key=f"read-{article['link']}",
                     type="primary", width="stretch"):
            read_article(article)


def main() -> None:
    st.markdown(CSS, unsafe_allow_html=True)

    with st.container(horizontal=True, vertical_alignment="center",
                      horizontal_alignment="distribute"):
        st.title("📰 Veille Actu", width="content")
        if st.button("Actualiser les flux", icon="🔄"):
            fetch_all.clear()
            extract_article.clear()
            fetch_search.clear()

    translation = st.toggle("Traduire en français", value=True)
    query = st.text_input("Recherche", placeholder="Mot-clé dans le titre ou le résumé")
    period = st.segmented_control(
        "Période", ["Tout", "Aujourd'hui", "Hier"], default="Tout")
    category = st.pills("Catégorie", ["Toutes", *COLORS], default="Toutes")
    with st.expander("Source et langue"):
        sources = st.multiselect("Sources", [*(f[0] for f in FEEDS), BING],
                                 placeholder="Toutes les sources")
        lang = st.segmented_control("Langue", ["Toutes", "FR", "EN"], default="Toutes")

    threshold = st.slider(
        "Regroupement des doublons (plus bas = regroupe davantage)",
        0.60, 0.95, 0.75, 0.01)

    with st.spinner("Chargement des flux…"):
        articles, failed = fetch_all()

    if (query or "").strip():
        try:
            with st.spinner("Recherche sur Google et Bing…"):
                found = fetch_search(query.strip())
            known = {a["link"] for a in articles}
            articles = sorted(
                articles + [a for a in found if a["link"] not in known],
                key=lambda a: a["date"], reverse=True)
        except Exception:
            st.caption("Aucun résultat obtenu de la recherche web.")

    # Filtrage de date appliqué après le cache : reste juste au passage de minuit
    today = datetime.now(PARIS).date()
    yesterday = today - timedelta(days=1)
    days = {"Aujourd'hui": {today}, "Hier": {yesterday}}.get(period, {today, yesterday})
    needle = (query or "").strip().casefold()

    articles = [a for a in articles if a["date"].date() in (today, yesterday)]
    try:
        with st.spinner("Regroupement des événements…"):
            articles = group_events(articles, threshold)
    except Exception:
        st.warning("Regroupement indisponible : les doublons sont affichés.")

    results = [
        a for a in articles
        if a["date"].date() in days
        and category in (None, "Toutes", a["category"])
        and lang in (None, "Toutes", a["lang"])
        and (not sources or a["feed"] in sources)
        and (a["feed"] == BING  # recherche déjà filtrée par Bing
             or needle in a.get("text", f"{a['title']} {a['summary']}").casefold())
    ]

    # Revenir à la première page quand les filtres changent
    filters = (needle, period, category, lang, tuple(sources), threshold)
    if st.session_state.get("filters") != filters:
        st.session_state.filters = filters
        st.session_state.limit = PAGE_SIZE

    st.caption(f"{len(results)} article(s), du plus récent au plus ancien")
    if failed:
        st.caption(f"Sources momentanément indisponibles : {', '.join(failed)}")
    if not results:
        st.info("Aucun article. Élargissez les filtres ou actualisez les flux.")
        return

    shown = results[: st.session_state.limit]
    if translation:  # seuls les articles affichés sont traduits
        ctx = get_script_run_ctx()
        with st.spinner("Traduction en cours…"), ThreadPoolExecutor(
                max_workers=8,
                initializer=lambda: add_script_run_ctx(ctx=ctx)) as pool:
            shown = list(pool.map(translate_card, shown))
        if any(a["lang"] != "FR" and not a.get("translated") for a in shown):
            st.caption("Certains articles n'ont pas pu être traduits.")

    # Une rangée de 3 à la fois : l'ordre chronologique est conservé sur mobile
    for start in range(0, len(shown), 3):
        for column, article in zip(st.columns(3), shown[start:start + 3]):
            with column:
                render_card(article)

    if len(results) > len(shown):
        if st.button("Afficher plus d'articles", width="stretch"):
            st.session_state.limit += PAGE_SIZE
            st.rerun()


main()