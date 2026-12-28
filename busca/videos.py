"""Only local SearXNG receives the query. No embedded player or external thumbnails."""
import re
from urllib.parse import urlsplit,parse_qs
import httpx

def cards(results):
    seen=set()
    for row in results:
        if row.get('engine')!='youtube':continue
        try:
            u=urlsplit(row['url'])
            if u.hostname not in ('youtube.com','www.youtube.com','m.youtube.com'):continue
            code=parse_qs(u.query).get('v',[''])[0] if u.path=='/watch' else u.path.split('/')[-1]
        except (KeyError,ValueError,TypeError):continue
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}',code) or code in seen:continue
        seen.add(code)
        author=str(row.get('author') or 'YouTube')[:150]
        yield dict(title=str(row.get('title') or author)[:300],channel=author,
                   duration=str(row.get('length') or '')[:18],video=code,
                   snippet=str(row.get('content') or '')[:450],engine='youtube',engines=['youtube'],
                   url='https://www.youtube.com/watch?v='+code)

async def search(query,endpoint):
    async with httpx.AsyncClient(timeout=10,trust_env=False) as c:
        response=await c.get(endpoint,params=dict(q=query.q,engines='youtube',format='json',
            pageno=query.page,language=query.language))
        data=response.raise_for_status().json()
    items=list(cards(data.get('results',[])))
    failed=any(x[0]=='youtube' for x in data.get('unresponsive_engines',[]) if x)
    return items,failed
