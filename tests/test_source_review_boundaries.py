"""Cross-domain controls for excerpt boundaries, arithmetic and CLI receipts."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag.codex_fallback import check_source_events
from localmm_rag.source_review import select_review_input,materialize_claims,SEPARATOR


def selected(question,text):
    bundle=[{'id':'E1','chunk_id':'x','text':text}]
    return select_review_input(question,None,bundle,SimpleNamespace(chunks={}),{})[0]['evidence']

class SourceReviewBoundaryTests(unittest.TestCase):
    def test_named_rule_and_excluded_operand_survive_weak_lexical_overlap(self):
        question = '色差是另外一种色调吗？它的大小怎么得到？'
        source = '根据色差公式 d = x - y，仪器报告两个读数的差。'
        self.assertEqual(selected(question,source)[0]['text'],source)
        self.assertFalse(selected(question, '文件名：根据色差公式 d = x - y。'))
        amount = '本次收据里食品8元，运费3元。'
        actual = selected('只去掉运费这一项，新的合计会变多少？',amount)
        self.assertEqual(actual[0]['text'],amount)

    def test_condition_is_contiguous_and_anchored_to_the_current_question(self):
        from localmm_rag.source_review import cited_context
        premise = '在设备满足预热要求时，才适用以下读数规则。'
        rule = '传感器读数持续升高表示压力增大。'
        query = '传感器读数持续升高代表什么？'
        claims = [{'text':rule,'evidence_ids':['E1']}]
        def context(text, question=query):
            return cited_context(question, claims, [{'id':'E1','text':text}])
        self.assertEqual(context(premise+rule)['text'],premise)
        self.assertFalse(context(premise+'\n\n'+rule))
        self.assertFalse(context(premise+rule,'明天何时开会？'))
        self.assertFalse(context('在设备满足[调试](https://example.org)时，才适用。'+rule))
        self.assertFalse(context('在春季白天气温升高时，积雪融化。'+rule))

    def test_explicit_ratio_is_recalculated_without_evaluating_model_code(self):
        from localmm_rag.source_support import arithmetic_conflict
        self.assertIn('18', arithmetic_conflict('速率=6次÷20秒×60秒/分=54次/分。'))
        self.assertIn('零分母', arithmetic_conflict('比例=2÷0×100%=10%。'))
        for text in ['比例=1/3×100%=33.33%。','速率=6次÷20秒×60秒/分=18次/分。',
                     '读数=2 + 6÷20×60=20。','比例=6÷20×60=10+8。']:
            self.assertIsNone(arithmetic_conflict(text))

    def test_english_lines_filenames_and_different_topics(self):
        q='What does the station rain sensor reading indicate?'
        fact='The station rain sensor reading indicates recent precipitation.'
        other='The batch viscosity specification lists a standard solvent.'
        text='\n'.join(('# station rain sensor','File name: station rain sensor reading','Page 28',
            fact,other,'Source path: D:\\private\\station rain sensor reading.pdf'))
        self.assertEqual(selected(q,text),[{'id':'E1','text':fact}])
    def test_only_filename_or_markdown_heading_cannot_enter(self):
        for text in ('文件名：抽屉柜甲组维修登记清单。','  ## 抽屉柜甲组维修登记清单','抽屉柜路径 D:\\维修\\抽屉柜.docx'):
            self.assertFalse(selected('抽屉柜甲组维修登记如何进行？',text))
    def test_separate_subquestions_can_use_disjoint_sentences_after_page_marker(self):
        a='样品采集由监测小组负责。';b='动物检疫使用独立批次编号。';junk='纤维织物需要使用透气包装。'
        wire=selected('样品采集是谁负责？动物检疫如何编号？','页码：8\n'+a+'\n'+junk+'\nPage 11\n'+b)
        self.assertEqual(wire,[{'id':'E1','text':a+SEPARATOR+b}])
    def test_citations_cannot_bridge_two_disjoint_source_ranges(self):
        with self.assertRaisesRegex(ValueError,'not present'):
            materialize_claims({'status':'answered','claims':[{'text':'监测小组负责样品采集。',
                'support':[{'evidence_id':'E1','quote':'采集。'+SEPARATOR+'监测'}]}]},
                {'evidence':[{'id':'E1','text':'日间采集。'+SEPARATOR+'监测小组。'}]})
    def test_independent_uncited_sentence_requires_its_own_support(self):
        q='蒸箱的设定温度是18摄氏度。'
        with self.assertRaisesRegex(ValueError,'Independent statement'):
            materialize_claims({'status':'answered','claims':[{'text':q+'小狗经常追赶飞盘。',
                   'support':[{'evidence_id':'E1','quote':q}]}]}, {'evidence':[{'id':'E1','text':q}]})
    def test_signed_addition_requires_both_values_dimension_and_authentic_rule(self):
        source='第一项的修正为正 7 毫米，第二项为负 3 毫米。';rule='最终总量取各项之和。'
        quotes=[{'evidence_id':'E1','quote':src} for src in (source,rule)]
        packet={'question':'修正的总量是多少？','evidence':[{'id':'E1','text':source+rule}]}
        def review(text):
            return materialize_claims({'status':'answered','claims':[{'text':text,'support':quotes}]},packet)
        result,_=review('两项相加得到（+7）毫米＋（−3）毫米＝4毫米。')
        self.assertEqual(result['status'],'answered')
        for text in ('两项相加得到（+7）毫米＋（−3）毫米＝10毫米。','（+7）毫米＋（+3）毫米＝10毫米。','（+7）小时＋（−3）小时＝4小时。'):
            with self.assertRaisesRegex(ValueError,'calculation'):review(text)
    def test_warning_allowed_only_before_turn_start(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)/'events.jsonl'
            prefix='Under-development features enabled: skip_host_skill_discovery. Under-development features are incomplete and may behave unpredictably. To suppress this warning, set '+chr(96)+'suppress_unstable_features_warning = true'+chr(96)+' in /private/config.toml.'
            warn={'type':'item.completed','item':{'type':'error','message':prefix}}
            begin={'type':'turn.started'};end={'type':'turn.completed'}
            for events,accepted in (([warn,begin,end],True),([begin,warn,end],False),([begin,{'type':'turn.failed'}],False),
                ([{'type':'item.completed','item':{'type':'error','message':'unknown'}},begin,end],False)):
                path.write_text('\n'.join(map(json.dumps,events)),encoding='utf8')
                if accepted:check_source_events(path)
                else:
                    with self.assertRaises(ValueError):check_source_events(path)

