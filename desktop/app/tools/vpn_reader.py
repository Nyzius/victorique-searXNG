"""HTTPS direto ou via Gluetun, com IP público validado e TLS para o nome original."""

import asyncio
import http.client
import io
import ipaddress
import ssl
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

import dns.message
import dns.rdatatype
import httpx
from lxml import html
from PIL import Image

from app.tools.searx_local import clean_url

from app.rede import PROXY
TLS = ssl.create_default_context()
pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="vpn")
_gate = threading.Lock()
_dns = OrderedDict()
_doh = httpx.Client(proxy=PROXY, http2=True, trust_env=False, timeout=5, follow_redirects=False)


def resolve(host):
    with _gate:
        when, ips = _dns.get(host, (0, ()))
        if when > time.monotonic():
            return ips
    q = dns.message.make_query(host + ".", "A")
    res = _doh.post(
        "https://dns.quad9.net/dns-query",
        content=q.to_wire(),
        headers={"Accept": "application/dns-message", "Content-Type": "application/dns-message"},
    )
    res.raise_for_status()
    ans = dns.message.from_wire(res.content)
    if not q.is_response(ans):
        raise ValueError("Resposta DNS inválida.")
    result = ans.resolve_chaining()
    ips = [ipaddress.IPv4Address(rec.address) for rec in result.answer or ()]
    if not ips or not all(ip.is_global and not ip.is_multicast and not ip.is_reserved for ip in ips):
        raise ValueError("Domínio privado, bloqueado ou indisponível.")
    ips = tuple(map(str, ips))
    with _gate:
        _dns[host] = (time.monotonic() + min(result.minimum_ttl, 120), ips)
        if len(_dns) > 128:
            _dns.popitem(last=False)
    return ips


def clear_dns():
    with _gate:
        _dns.clear()


def fetch(url, image=False):
    deadline = time.monotonic() + (12 if image else 25)
    for hop in range(5):
        url = clean_url(url)
        if not url:
            raise ValueError(
                "A página redirecionou para um endereço não permitido."
                if hop
                else "Use uma URL HTTPS pública."
            )
        parsed = urlsplit(url)
        host = parsed.hostname.rstrip(".")
        target = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
        target = httpx.URL("https://" + host + target).raw_path.decode("ascii")
        ip = resolve(host)[0]
        if time.monotonic() >= deadline:
            raise TimeoutError()
        if PROXY:
            conn = http.client.HTTPConnection("127.0.0.1", 8118, timeout=7)
            conn.set_tunnel(ip, 443)
        else:
            conn = http.client.HTTPConnection(ip, 443, timeout=7)
        try:
            conn.connect()
            conn.sock = TLS.wrap_socket(conn.sock, server_hostname=host)
            conn.auto_open = False
            conn.request(
                "GET",
                target,
                headers={
                    "Host": host,
                    "Accept": "image/webp,image/jpeg,image/png,image/*,*/*;q=0.8"
                    if image
                    else "text/html,text/plain,application/xhtml+xml",
                    "Accept-Encoding": "identity",
                    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Victorique/1.0",
                    "Connection": "close",
                },
            )
            with conn.getresponse() as resp:
                if resp.status in (301, 302, 303, 307, 308) and resp.getheader("Location"):
                    url = urljoin(url, resp.getheader("Location"))
                    continue
                if resp.status != 200:
                    raise ValueError(f"O site respondeu com HTTP {resp.status}.")
                kind = resp.headers.get_content_type().lower()
                if resp.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise ValueError("Formato de compressão indisponível.")
                if (image and not kind.startswith("image/")) or (
                    not image and kind not in ("text/html", "text/plain", "application/xhtml+xml")
                ):
                    raise ValueError("O leitor aceita páginas HTML e texto.")
                data = bytearray()
                limit = 5_000_000 if image else 4_000_000
                while len(data) <= limit:
                    if time.monotonic() >= deadline:
                        raise TimeoutError()
                    chunk = resp.read1(65536)
                    if not chunk:
                        return url, kind, bytes(data), resp.headers.get_content_charset()
                    data.extend(chunk)
                raise ValueError("Conteúdo acima do limite do leitor.")
        finally:
            conn.close()
    raise ValueError("Redirecionamentos demais.")


def extract(url, kind, data, charset):
    if kind == "text/plain":
        return urlsplit(url).hostname, data.decode(charset or "utf-8", "replace").strip()
    if not charset:
        try:
            data.decode("utf-8")
            charset = "utf-8"
        except UnicodeDecodeError:
            pass
    tree = html.fromstring(data, parser=html.HTMLParser(no_network=True, encoding=charset))
    title = " ".join(tree.xpath("string(//title)").split())[:250] or urlsplit(url).hostname
    for node in tree.xpath(
        '//script|//style|//svg|//nav|//form|//footer|//aside[not(.//article or .//main)]|//iframe|//noscript|//template|//*[@hidden]|//*[@aria-hidden="true"]'
    ):
        if node.getparent() is not None:
            node.drop_tree()
    articles = tree.xpath("//article")
    areas = tree.xpath('//main|//*[@role="main"]') or tree.xpath("//body") or [tree]
    root = max(areas, key=lambda n: len(n.text_content()))
    if len(articles) == 1 and len(articles[0].text_content()) >= 0.6 * len(root.text_content()):
        root = articles[0]
    for br in root.xpath(".//br"):
        br.tail = "\n" + (br.tail or "")
    for node in root.iter():
        if node.tag in (
            "p",
            "li",
            "section",
            "div",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "pre",
            "tr",
            "blockquote",
            "figure",
            "ul",
            "ol",
        ):
            node.tail = "\n" + (node.tail or "")
            node.text = "\n" + (node.text or "")
        if node.tag in ("td", "th"):
            node.tail = " " + (node.tail or "")
    text = "\n\n".join(" ".join(line.split()) for line in root.text_content().splitlines() if line.strip())
    if not text:
        raise ValueError("Não há texto estático disponível nesta página.")
    return title, text


def article(url, limit=200000):
    final, kind, data, charset = fetch(url)
    title, text = extract(final, kind, data, charset)
    return dict(
        url=final,
        title=title,
        content=text[:limit],
        length_chars=len(text),
        truncated=len(text) > limit,
        status="success",
        source="Web via Gluetun" if PROXY else "Web direta",
    )


def thumbnail(url):
    data = fetch(url, True)[2]
    with Image.open(io.BytesIO(data), formats=["JPEG", "WEBP", "PNG", "GIF"]) as im:
        if im.width * im.height > 16_000_000:
            raise ValueError("Imagem grande demais.")
        im.thumbnail((640, 480))
        out = io.BytesIO()
        im.convert("RGB").save(out, format="JPEG", quality=83)
        return out.getvalue()


async def run(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(pool, fn, *args)


def vacuum_dns():
    with _gate:
        for key, (expiry, _) in list(_dns.items()):
            if expiry <= time.monotonic():
                _dns.pop(key, None)
