"""Bounded lookups must preserve complete sources and restrict model actions."""
import copy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.navigation import NavigationIndex
from localmm_rag.bounded_reader import ReadSession,reader_schema

def navigation():
    rows=[]
    for book in ('north@v1','south@v1'):
        for page in range(1,8):
            text='ordinary source' if page<7 else 'unique cyclone mechanism完整公式x/y，不得截断'
            rows.append({'chunk_id':book+':'+str(page),'book_id':book,'pdf_page_start':page,
                'pdf_page_end':page,'semantic_text':text,'heading_path':['chapter']})
    index=NavigationIndex(rows)
    context={'candidates':[{'id':'P'+str(n),'book_id':book,'pdf_page':page,'preview':'short',
        'chapter':['title']} for n,(book,page) in enumerate(list(index.pages)[:9],1)],
        'primary_ids':['P'+str(n) for n in range(1,10)],'chapter_outline':[{'large':'kept locally'}]}
    return index,context

class BoundedReaderTests(unittest.TestCase):
    def test_first_packet_is_balanced_and_bounded_without_losing_local_catalog(self):
        index,context=navigation();original=copy.deepcopy(context);session=ReadSession(index,context)
        packet=session.initial()
        self.assertLessEqual(len(packet['clues']),8)
        self.assertEqual({c['book_id'] for c in packet['clues']},{'north@v1','south@v1'})
        self.assertNotIn('chapter_outline',packet)
        self.assertEqual(len(session.catalog),14)
        self.assertEqual(context,original)

    def test_search_reaches_source_pages_outside_initial_top_candidates(self):
        index,context=navigation();session=ReadSession(index,context);session.initial()
        result=session.lookup('search',query='unique cyclone mechanism')
        self.assertEqual(len(session.audits[0]['all_page_scores']),14)
        self.assertNotIn('all_page_scores',result)
        self.assertEqual({c['pdf_page'] for c in result['clues']},{7})
        chosen=result['clues'][-1]['id']
        reading=session.lookup('read_text',clue_ids=[chosen])
        self.assertEqual(reading['pages'],[(result['clues'][-1]['book_id'],7)])
        with self.assertRaisesRegex(ValueError,'budget'):session.lookup('search',query='other')

    def test_unknown_unseen_duplicate_or_path_requests_are_rejected(self):
        index,context=navigation();session=ReadSession(index,context);packet=session.initial()
        known=packet['clues'][0]['id'];unseen=next(k for k in session.catalog if k not in session.visible)
        for ids in ([unseen],['../../secret'],[known,known],[known]*4):
            with self.subTest(ids=ids),self.assertRaises(ValueError):session.lookup('read_pages',clue_ids=ids)
        self.assertEqual(session.lookups,0)

    def test_input_budget_rejects_full_oversize_instead_of_clipping_evidence(self):
        index,context=navigation();session=ReadSession(index,context);value={'evidence':'a'*50001}
        with self.assertRaisesRegex(ValueError,'budget'):session.encode(value)
        self.assertEqual(len(value['evidence']),50001)

    def test_schema_distinguishes_host_lookups_from_a_final_answer(self):
        schema=reader_schema({'type':'object','properties':{'answer':{'type':'string'}},'required':['answer'],'additionalProperties':False})
        choices=schema['properties']['decision']['anyOf']
        self.assertEqual({c['properties']['action']['enum'][0] for c in choices},{'answer','search','read_text','read_pages'})

if __name__=='__main__':unittest.main()
