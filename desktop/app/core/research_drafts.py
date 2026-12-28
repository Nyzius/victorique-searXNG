"""Private answer checkpoints. Never part of the conversation history or search index."""
import json
import logging
import sqlite3
import time
from app.memory.database import get_connection


class Checkpoint:
    def __init__(self, mid):
        self.mid=mid
        self.last=0
        self.reasons=[]
        self.failed=False

    def save(self, *, draft=None, revision=None, reasons=(), rows=None, partial=None, subject=None):
        fields={}
        for key,value in (("draft",draft),("revision",revision),("partial",partial),("subject",subject)):
            if value is not None:fields[key]=value
        if rows is not None:
            # Store locators, never source bodies or private model reasoning.
            fields["refs"]=json.dumps([{k:r[k] for k in (
                "number","section","offset","page","author","title","site","book","profile","url",
                "original","pdf","ocr","ref","source","general_only") if k in r} for r in rows])
        if reasons:
            self.reasons=list(dict.fromkeys([*self.reasons,*reasons]))
            fields["reasons"]=json.dumps(self.reasons,ensure_ascii=False)
        if not fields:return
        try:
            with get_connection() as db:
                db.execute("INSERT OR IGNORE INTO research_drafts(mid) VALUES(?)",(self.mid,))
                db.execute("UPDATE research_drafts SET "+",".join(k+"=?" for k in fields)+" WHERE mid=?",[*fields.values(),self.mid])
            self.last=time.monotonic()
            self.failed=False
        except sqlite3.Error:
            self.failed=True
            logging.exception("Não foi possível salvar o rascunho")

    def progress(self,chunks,revision=False):
        if time.monotonic()-self.last>=3:
            self.save(**{"revision" if revision else "draft":"".join(chunks)})

    def discard(self):
        with get_connection() as db:
            db.execute("DELETE FROM research_drafts WHERE mid=?",(self.mid,))


def load(cid,mid):
    with get_connection() as db:
        row=db.execute("""SELECT m.content,m.turn_json,d.* FROM messages m
            JOIN research_drafts d ON m.id=d.mid WHERE m.conversation_id=? AND m.id=? AND m.role='user'""",(cid,mid)).fetchone()
    if not row:return None
    data=dict(row)
    for k in ("refs","reasons"):data[k]=json.loads(data[k])
    data['turn']=json.loads(data.pop('turn_json') or '{}')
    return data


def summaries(cid):
    with get_connection() as db:
        rows=db.execute("""SELECT mid,partial,reasons,length(draft)+length(revision) AS size
            FROM research_drafts JOIN messages ON mid=id WHERE conversation_id=?""",(cid,)).fetchall()
    return {r["mid"]:dict(partial=bool(r["partial"]),reasons=json.loads(r["reasons"]),size=r["size"]) for r in rows}
