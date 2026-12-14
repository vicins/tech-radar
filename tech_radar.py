import concurrent.futures
import datetime
import email.utils
import html
import http.server
import json
import re
import socketserver
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

# --- YAPILANDIRMA ---
PORT = 8080
REFRESH_INTERVAL_HOURS = 24
OUTPUT_DIR = Path("tech_dashboard")
CACHE_FILE = OUTPUT_DIR / "news_cache.json"
HTML_FILE = OUTPUT_DIR / "index.html"
MAX_ITEMS_PER_SOURCE = 10

# Kategorize Edilmiş Teknoloji, AI, Datacenter ve GPU Kaynakları
SOURCES = [
    # --- AI DÜNYASI ---
    {"name": "OpenAI News", "url": "https://openai.com/news/rss.xml", "category": "AI", "color": "#10a37f"},
    {"name": "Google DeepMind", "url": "https://deepmind.google/blog/rss.xml", "category": "AI", "color": "#4285f4"},
    {"name": "Hugging Face", "url": "https://huggingface.co/blog/feed.xml", "category": "AI", "color": "#eab308"},
    {"name": "NVIDIA AI Blog", "url": "https://blogs.nvidia.com/feed/", "category": "AI", "color": "#76b900"},

    # --- DATACENTER & SUNUCU ALTYAPISI ---
    {"name": "ServeTheHome", "url": "https://www.servethehome.com/feed/", "category": "Datacenter", "color": "#0ea5e9"},
    {"name": "Data Center Dynamics", "url": "https://www.datacenterdynamics.com/en/rss/", "category": "Datacenter", "color": "#0284c7"},
    {"name": "Data Center Knowledge", "url": "https://www.datacenterknowledge.com/rss.xml", "category": "Datacenter", "color": "#2563eb"},
    {"name": "HPCwire", "url": "https://www.hpcwire.com/feed/", "category": "Datacenter", "color": "#6366f1"},

    # --- GPU KARTLARI & DONANIM ---
    {"name": "NVIDIA Dev (GPU)", "url": "https://developer.nvidia.com/blog/feed/", "category": "GPU", "color": "#65a30d"},
    {"name": "VideoCardz", "url": "https://videocardz.com/rss-feed", "category": "GPU", "color": "#dc2626"},
    {"name": "TechPowerUp", "url": "https://www.techpowerup.com/rss/news", "category": "GPU", "color": "#e11d48"},
    {"name": "Tom's Hardware", "url": "https://www.tomshardware.com/feeds/rss2/all.xml", "category": "GPU", "color": "#be123c"},
    {"name": "Wccftech", "url": "https://wccftech.com/feed/", "category": "GPU", "color": "#f97316"},

    # --- GENEL GLOBAL TEKNOLOJİ ---
    {"name": "MIT Tech Review", "url": "https://www.technologyreview.com/feed/", "category": "Global", "color": "#ef4444"},
    {"name": "TechCrunch", "url": "https://techcrunch.com/feed/", "category": "Global", "color": "#10b981"},
    {"name": "The Verge", "url": "https://www.theverge.com/rss/index.xml", "category": "Global", "color": "#8b5cf6"},
    {"name": "Ars Technica", "url": "https://feeds.arstechnica.com/arstechnica/index", "category": "Global", "color": "#d97706"},
    {"name": "Hacker News", "url": "https://news.ycombinator.com/rss", "category": "Global", "color": "#f59e0b"},

    # --- TÜRKÇE KAYNAKLAR ---
    {"name": "Webrazzi", "url": "https://webrazzi.com/feed/", "category": "TR", "color": "#ca8a04"},
    {"name": "Technopat", "url": "https://www.technopat.net/feed/", "category": "TR", "color": "#22c55e"},
    {"name": "ShiftDelete", "url": "https://shiftdelete.net/feed", "category": "TR", "color": "#3b82f6"},
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
}


def clean_html(raw_text: str) -> str:
    """HTML etiketlerini temizler ve özet metnini kısaltır."""
    if not raw_text:
        return ""
    text = html.unescape(raw_text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return (text[:240] + "...") if len(text) > 240 else text


def parse_date(date_str: str) -> datetime.datetime:
    """Farklı RSS ve Atom tarih formatlarını UTC zamanına çevirir."""
    now = datetime.datetime.now(datetime.timezone.utc)
    if not date_str:
        return now
    date_str = date_str.strip()
    try:
        dt = email.utils.parsedate_to_datetime(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except Exception:
        pass

    try:
        iso_clean = date_str.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(iso_clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except Exception:
        return now


def fetch_single_source(source: dict) -> list:
    """Tek bir kaynağı tarar; hem standart RSS/Atom hem de guid tabanlı akışları destekler."""
    items = []
    try:
        req = urllib.request.Request(source["url"], headers=HEADERS)
        with urllib.request.urlopen(req, timeout=14) as resp:
            xml_data = resp.read()

        root = ET.fromstring(xml_data)

        # RSS 2.0 formatı (<item>)
        rss_items = root.findall(".//item")
        if rss_items:
            for item in rss_items[:MAX_ITEMS_PER_SOURCE]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                # Hugging Face gibi bazı kaynaklar URL'yi yalnızca <guid> içinde verir
                if not link:
                    guid_text = (item.findtext("guid") or "").strip()
                    if guid_text.startswith("http"):
                        link = guid_text
                desc = item.findtext("description") or ""
                pub_date = item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date") or ""
                dt = parse_date(pub_date)
                if title and link:
                    items.append({
                        "title": html.unescape(title),
                        "link": link,
                        "summary": clean_html(desc),
                        "source": source["name"],
                        "category": source["category"],
                        "color": source["color"],
                        "timestamp": dt.timestamp(),
                        "date_display": dt.astimezone().strftime("%d.%m.%Y %H:%M"),
                    })
            return items

        # Atom formatı (<entry>)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        atom_entries = root.findall(".//atom:entry", ns) or root.findall(".//entry")
        for entry in atom_entries[:MAX_ITEMS_PER_SOURCE]:
            title_el = entry.find("atom:title", ns) if entry.find("atom:title", ns) is not None else entry.find("title")
            title = (title_el.text if title_el is not None and title_el.text else "").strip()

            link = ""
            for l_el in entry.findall("atom:link", ns) + entry.findall("link"):
                rel = l_el.attrib.get("rel", "alternate")
                if rel == "alternate" and "href" in l_el.attrib:
                    link = l_el.attrib["href"]
                    break
            if not link:
                first_link = entry.find("atom:link", ns) or entry.find("link")
                if first_link is not None:
                    link = first_link.attrib.get("href", first_link.text or "")

            summary_el = (
                entry.find("atom:summary", ns)
                or entry.find("atom:content", ns)
                or entry.find("summary")
                or entry.find("content")
            )
            desc = summary_el.text if summary_el is not None and summary_el.text else ""

            date_el = (
                entry.find("atom:published", ns)
                or entry.find("atom:updated", ns)
                or entry.find("published")
                or entry.find("updated")
            )
            dt = parse_date(date_el.text if date_el is not None else "")

            if title and link:
                items.append({
                    "title": html.unescape(title),
                    "link": link.strip(),
                    "summary": clean_html(desc),
                    "source": source["name"],
                    "category": source["category"],
                    "color": source["color"],
                    "timestamp": dt.timestamp(),
                    "date_display": dt.astimezone().strftime("%d.%m.%Y %H:%M"),
                })
    except Exception as exc:
        print(f"[UYARI] {source['name']} taranamadı: {exc}")
    return items


def build_html(payload: dict) -> str:
    """Kategori sekmeli ve hızlı terim filtreli modern web arayüzü üretir."""
    json_data = json.dumps(payload, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>TechRadar — AI, Datacenter, GPU & Teknoloji Bülteni</title>
<style>
  :root {{
    --bg: #090d16; --card: #121927; --card-hover: #192336;
    --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8; --border: #1e293b;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; padding-bottom: 3rem; }}
  header {{ background: rgba(18, 25, 39, 0.9); backdrop-filter: blur(12px); border-bottom: 1px solid var(--border); position: sticky; top: 0; z-index: 20; padding: 1.1rem 1.5rem; }}
  .container {{ max-width: 1340px; margin: 0 auto; }}
  .top-bar {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 1rem; }}
  h1 {{ font-size: 1.4rem; font-weight: 700; display: flex; align-items: center; gap: 0.5rem; }}
  h1 span {{ color: var(--accent); }}
  .meta {{ font-size: 0.85rem; color: var(--muted); display: flex; align-items: center; gap: 0.8rem; }}
  button.refresh-btn {{ background: var(--accent); color: #090d16; border: none; padding: 0.45rem 0.9rem; border-radius: 6px; font-weight: 600; cursor: pointer; transition: opacity 0.2s; }}
  button.refresh-btn:hover {{ opacity: 0.85; }}
  .tabs {{ display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 1rem; padding-bottom: 0.75rem; border-bottom: 1px solid var(--border); }}
  .tab {{ background: var(--bg); border: 1px solid var(--border); color: var(--muted); padding: 0.45rem 0.95rem; border-radius: 8px; font-size: 0.86rem; font-weight: 600; cursor: pointer; transition: all 0.15s; }}
  .tab.active, .tab:hover {{ border-color: var(--accent); color: #fff; background: rgba(56, 189, 248, 0.16); }}
  .controls {{ margin-top: 0.8rem; display: flex; flex-wrap: wrap; gap: 0.75rem; align-items: center; }}
  input[type="search"] {{ flex: 1; min-width: 260px; background: var(--bg); border: 1px solid var(--border); color: var(--text); padding: 0.55rem 0.9rem; border-radius: 8px; outline: none; }}
  input[type="search"]:focus {{ border-color: var(--accent); }}
  .quick-tags {{ display: flex; flex-wrap: wrap; gap: 0.35rem; align-items: center; font-size: 0.78rem; color: var(--muted); }}
  .qtag {{ background: #162032; border: 1px solid var(--border); color: #cbd5e1; padding: 0.25rem 0.6rem; border-radius: 6px; cursor: pointer; font-size: 0.76rem; }}
  .qtag:hover {{ border-color: var(--accent); color: #fff; }}
  .sources-bar {{ margin-top: 0.7rem; display: flex; flex-wrap: wrap; gap: 0.35rem; }}
  .chip {{ background: transparent; border: 1px solid var(--border); color: var(--muted); padding: 0.25rem 0.65rem; border-radius: 999px; font-size: 0.76rem; cursor: pointer; }}
  .chip.active, .chip:hover {{ border-color: var(--accent); color: var(--text); background: rgba(56, 189, 248, 0.1); }}
  main {{ max-width: 1340px; margin: 1.5rem auto; padding: 0 1.5rem; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(330px, 1fr)); gap: 1.1rem; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 1.2rem; display: flex; flex-direction: column; justify-content: space-between; transition: transform 0.15s, background 0.15s, border-color 0.15s; text-decoration: none; color: inherit; }}
  .card:hover {{ transform: translateY(-3px); background: var(--card-hover); border-color: #334155; }}
  .card-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.65rem; font-size: 0.76rem; gap: 0.4rem; }}
  .badges {{ display: flex; gap: 0.4rem; align-items: center; }}
  .badge {{ padding: 0.2rem 0.55rem; border-radius: 5px; font-weight: 600; color: #fff; }}
  .cat-tag {{ padding: 0.18rem 0.45rem; border-radius: 4px; background: #1e293b; color: #cbd5e1; font-weight: 500; }}
  .date {{ color: var(--muted); white-space: nowrap; }}
  .card h2 {{ font-size: 1.03rem; font-weight: 600; margin-bottom: 0.55rem; color: #f8fafc; }}
  .card p {{ font-size: 0.87rem; color: var(--muted); }}
  .empty {{ text-align: center; padding: 3rem; color: var(--muted); grid-column: 1 / -1; }}
</style>
</head>
<body>
<header>
  <div class="container">
    <div class="top-bar">
      <h1>⚡ Tech<span>Radar</span> <small style="font-size:0.8rem;color:var(--muted);font-weight:400;">AI • Datacenter • GPU</small></h1>
      <div class="meta">
        <span id="stats"></span>
        <span>Güncelleme: <strong id="updatedAt"></strong></span>
        <button class="refresh-btn" id="refreshBtn" onclick="triggerRefresh()">Şimdi Tara</button>
      </div>
    </div>

    <div class="tabs" id="categoryTabs"></div>

    <div class="controls">
      <input type="search" id="searchInput" placeholder="Model, mimari, sunucu veya GPU kartı ara (örn: Blackwell, RTX, H200, sıvı soğutma)..." oninput="render()">
      <div class="quick-tags">
        <span>Hızlı Ara:</span>
        <button class="qtag" onclick="quickSearch('NVIDIA')">NVIDIA</button>
        <button class="qtag" onclick="quickSearch('Blackwell')">Blackwell</button>
        <button class="qtag" onclick="quickSearch('RTX')">RTX</button>
        <button class="qtag" onclick="quickSearch('AMD')">AMD</button>
        <button class="qtag" onclick="quickSearch('Cooling')">Liquid Cooling</button>
        <button class="qtag" onclick="quickSearch('LLM')">LLM</button>
        <button class="qtag" onclick="quickSearch('')">Temizle ✕</button>
      </div>
    </div>

    <div class="sources-bar" id="sourceChips"></div>
  </div>
</header>
<main>
  <div class="grid" id="newsGrid"></div>
</main>
<script>
  const DATA = {json_data};
  const CATEGORIES = [
    {{ id: 'ALL', label: '🔥 Tümü' }},
    {{ id: 'AI', label: '🧠 AI Dünyası' }},
    {{ id: 'Datacenter', label: '🏢 Datacenter & HPC' }},
    {{ id: 'GPU', label: '🎮 GPU & Donanım' }},
    {{ id: 'Global', label: '🌍 Genel Teknoloji' }},
    {{ id: 'TR', label: '🇹🇷 Türkçe' }}
  ];

  let activeCategory = 'ALL';
  let activeSource = 'ALL';

  if (window.location.protocol === 'file:') {{
    document.getElementById('refreshBtn').style.display = 'none';
  }}

  function init() {{
    document.getElementById('updatedAt').textContent = DATA.updated_at;
    renderTabs();
    renderSources();
    render();
  }}

  function renderTabs() {{
    const counts = DATA.items.reduce((acc, i) => {{
      acc[i.category] = (acc[i.category] || 0) + 1;
      return acc;
    }}, {{}});

    document.getElementById('categoryTabs').innerHTML = CATEGORIES.map(c => {{
      const count = c.id === 'ALL' ? DATA.items.length : (counts[c.id] || 0);
      return `<button class="tab ${{c.id === activeCategory ? 'active' : ''}}" onclick="setCategory('${{c.id}}')">${{c.label}} (${{count}})</button>`;
    }}).join('');
  }}

  function renderSources() {{
    const pool = activeCategory === 'ALL' ? DATA.items : DATA.items.filter(i => i.category === activeCategory);
    const sources = ['ALL', ...new Set(pool.map(i => i.source))];
    document.getElementById('sourceChips').innerHTML = sources.map(s => {{
      const label = s === 'ALL' ? 'Tüm Kaynaklar' : s;
      return `<button class="chip ${{s === activeSource ? 'active' : ''}}" onclick="setSource('${{s}}')">${{label}}</button>`;
    }}).join('');
  }}

  function setCategory(cat) {{
    activeCategory = cat;
    activeSource = 'ALL';
    renderTabs();
    renderSources();
    render();
  }}

  function setSource(src) {{
    activeSource = src;
    renderSources();
    render();
  }}

  function quickSearch(term) {{
    document.getElementById('searchInput').value = term;
    render();
  }}

  function render() {{
    const q = document.getElementById('searchInput').value.toLowerCase().trim();
    const filtered = DATA.items.filter(item => {{
      const matchCat = activeCategory === 'ALL' || item.category === activeCategory;
      const matchSrc = activeSource === 'ALL' || item.source === activeSource;
      const matchQ = !q || item.title.toLowerCase().includes(q) || item.summary.toLowerCase().includes(q) || item.source.toLowerCase().includes(q);
      return matchCat && matchSrc && matchQ;
    }});

    document.getElementById('stats').textContent = `${{filtered.length}} içerik gösteriliyor`;
    const grid = document.getElementById('newsGrid');
    if (!filtered.length) {{
      grid.innerHTML = '<div class="empty">Seçili filtre veya aramayla eşleşen haber bulunamadı.</div>';
      return;
    }}
    grid.innerHTML = filtered.map(item => `
      <a class="card" href="${{item.link}}" target="_blank" rel="noopener noreferrer">
        <div>
          <div class="card-top">
            <div class="badges">
              <span class="badge" style="background:${{item.color}}">${{item.source}}</span>
              <span class="cat-tag">${{item.category}}</span>
            </div>
            <span class="date">${{item.date_display}}</span>
          </div>
          <h2>${{item.title}}</h2>
          <p>${{item.summary || 'Detaylar için kaynağa gidin →'}}</p>
        </div>
      </a>
    `).join('');
  }}

  async function triggerRefresh() {{
    const btn = document.getElementById('refreshBtn');
    btn.textContent = 'Taranıyor...';
    btn.disabled = true;
    try {{
      await fetch('/refresh');
      window.location.reload();
    }} catch (e) {{
      alert('Sunucu modunda çalışmıyor olabilir.');
      btn.textContent = 'Şimdi Tara';
      btn.disabled = false;
    }}
  }}

  init();
</script>
</body>
</html>"""


def crawl_and_generate() -> dict:
    """21 kaynağı eşzamanlı tarar, mükerrer linkleri temizler ve web sayfasını üretir."""
    print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {len(SOURCES)} kaynak paralel taranıyor (AI, Datacenter, GPU, Global, TR)...")
    OUTPUT_DIR.mkdir(exist_ok=True)

    all_items = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as executor:
        futures = [executor.submit(fetch_single_source, src) for src in SOURCES]
        for future in concurrent.futures.as_completed(futures):
            all_items.extend(future.result())

    seen_links = set()
    unique_items = []
    for item in sorted(all_items, key=lambda x: x["timestamp"], reverse=True):
        if item["link"] not in seen_links:
            seen_links.add(item["link"])
            unique_items.append(item)

    payload = {
        "updated_at": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"),
        "total": len(unique_items),
        "items": unique_items,
    }

    CACHE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    HTML_FILE.write_text(build_html(payload), encoding="utf-8")
    print(f"[TAMAMLANDI] Toplam {len(unique_items)} haber '{HTML_FILE}' dosyasına işlendi.")
    return payload


class DashboardHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(OUTPUT_DIR), **kwargs)

    def do_GET(self):
        if self.path == "/refresh":
            crawl_and_generate()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            return
        return super().do_GET()

    def log_message(self, format, *args):
        pass


def background_scheduler():
    while True:
        time.sleep(REFRESH_INTERVAL_HOURS * 3600)
        crawl_and_generate()


if __name__ == "__main__":
    crawl_and_generate()

    if "--once" in sys.argv:
        sys.exit(0)

    threading.Thread(target=background_scheduler, daemon=True).start()
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("", PORT), DashboardHandler) as httpd:
        print(f"\n🚀 Canlı Web Paneli aktif: http://localhost:{PORT}")
        print(f"⏱️  Otomatik yenileme: Her {REFRESH_INTERVAL_HOURS} saatte bir (Durdurmak için Ctrl+C)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nSunucu kapatıldı.")
