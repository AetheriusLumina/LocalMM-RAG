"""Append-only owner annotations; never a scientific verification or source replacement."""
import json
import re
import time

from .learning_notes import _json,_sha


class ReviewConflict(ValueError):
    """The user's revision or retry identity no longer matches current history."""


class NoteReviews:
    def __init__(self,store):
        self.store=store
        with store._connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS note_reviews (owner TEXT NOT NULL,question_sha256 TEXT NOT NULL,revision INTEGER NOT NULL,request_id TEXT NOT NULL,content TEXT NOT NULL,digest TEXT NOT NULL,PRIMARY KEY(owner,question_sha256,revision),UNIQUE(owner,question_sha256,request_id))')

    def _read(self,record,db):
        owner=record['owner_id'];question_sha=_sha(record['question']);events=[];previous=''
        rows=db.execute('SELECT revision,request_id,content,digest FROM note_reviews WHERE owner=? AND question_sha256=? ORDER BY revision',(owner,question_sha))
        for revision,request_id,content,digest in rows:
            event=json.loads(content)
            if not isinstance(event,dict) or len(events)>=64 or revision!=len(events)+1 or _sha(content)!=digest:
                raise ValueError('Review history changed')
            if (event.get('owner_id'),event.get('question_sha256'),event.get('revision'),event.get('request_id'),event.get('previous_digest'))!=(owner,question_sha,revision,request_id,previous):
                raise ValueError('Review identity/chain changed')
            if event.get('action') not in ('flag','withdraw','restore') or not isinstance(event.get('comment'),str) or not 1<=len(event['comment'])<=2000:
                raise ValueError('Review content changed')
            events.append(event);previous=digest
        status={'flag':'flagged','withdraw':'withdrawn','restore':'active'}[events[-1]['action']] if events else 'active'
        return {'revision':len(events),'status':status,'events':events,'digest':previous}

    def status(self,record):
        """Exact-question family scope stops duplicate drafts resurfacing later."""
        with self.store._connect() as db:return self._read(record,db)

    def view(self,identifier,owner):
        record=self.store.get(identifier,owner);review=self.status(record)
        markdown=record['markdown']
        if review['events'] and review['status']!='active':
            # Annotation strings remain inert in exported Markdown, too. The
            # original canonical record/export is retained without modification.
            comment=review['events'][-1]['comment']
            # A genuine code literal also prevents GFM bare-URL autolinks and
            # strikethrough. Its delimiter cannot be closed by user backticks.
            fence='`'*max(3,1+max((len(v) for v in re.findall(r'`+',comment)),default=0))
            state='已撤回推荐' if review['status']=='withdrawn' else '已标记待纠错'
            markdown='> 用户纠错：'+state+'。同一用户的相同问法暂停推荐；说明未经独立核验，不是教材证据。\n\n'+fence+'text\n'+comment+'\n'+fence+'\n\n'+markdown
        # Private internal identity/hash fields do not need to enter the UI.
        public_events=[{k:e[k] for k in ('revision','note_id','action','comment','created')} for e in review['events']]
        return {**record,'markdown':markdown,'review':{'revision':review['revision'],'status':review['status'],'events':public_events}}

    def change(self,identifier,owner,*,action,comment,expected_revision,request_id):
        record=self.store.get(identifier,owner)
        if action not in ('flag','withdraw','restore'):raise ValueError('Invalid review action')
        if not isinstance(comment,str) or not 1<=len(comment.strip())<=2000 or any(ord(c)<32 and c not in '\n\t' for c in comment):raise ValueError('Invalid review comment')
        if type(expected_revision) is not int or not 0<=expected_revision<64:raise ValueError('Invalid expected revision')
        if not isinstance(request_id,str) or not re.fullmatch(r'[0-9a-f]{32}',request_id):raise ValueError('Invalid review request identity')
        fields={'owner_id':owner,'question_sha256':_sha(record['question']),'note_id':identifier,
                'action':action,'comment':comment.strip(),'expected_revision':expected_revision,'request_id':request_id}
        with self.store._connect() as db:
            db.execute('BEGIN IMMEDIATE');review=self._read(record,db)
            prior=next((e for e in review['events'] if e['request_id']==request_id),None)
            if prior:
                if any(prior.get(k)!=v for k,v in fields.items()):raise ReviewConflict('Retry identity has different content')
            else:
                if review['revision']!=expected_revision:raise ReviewConflict('Review revision changed; reload before writing')
                if action=='restore' and review['status']=='active':
                    raise ReviewConflict('This note is already eligible')
                event={**fields,'revision':review['revision']+1,'created':time.time(),'previous_digest':review['digest']}
                encoded=_json(event)
                db.execute('INSERT INTO note_reviews VALUES (?,?,?,?,?,?)',(owner,fields['question_sha256'],event['revision'],request_id,encoded,_sha(encoded)))
        return self.view(identifier,owner)
