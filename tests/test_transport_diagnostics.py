"""Report observed connection events separately from quota/timeout diagnosis."""
import json
from pathlib import Path
import tempfile
import unittest
from test_rescue_engine import fixture
from localmm_rag.codex_fallback import transport_diagnostics

class TransportDiagnosticsTests(unittest.TestCase):
    def test_only_control_errors_count_and_raw_provider_text_is_not_exposed(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'events.jsonl'
            events=[{'type':'item.completed','item':{'type':'agent_message','text':'Reconnecting stream disconnected private endpoint'}},
                {'type':'error','message':'Reconnecting... (stream disconnected before completion: websocket closed by server before response.completed)'}]
            path.write_text('\n'.join(json.dumps(e) for e in events),encoding='utf-8')
            result=transport_diagnostics(path)
            self.assertEqual(result['reconnect_events'],1)
            self.assertEqual(result['stream_disconnected_events'],1)
            self.assertNotIn('private',json.dumps(result))

    def test_timeout_notice_can_report_observed_connection_retry_without_claiming_quota(self):
        engine,_=fixture()
        record={'trace_id':'network','evidence':[{'id':'E1','pdf_pages':[1,1]}],
            'codex_failure':{'failure_kind':'timeout','requires_network':True,
                'transport_diagnostics':{'stream_disconnected_events':1}}}
        response=engine._degraded_delivery(record)
        self.assertIn('连接中断',response['answer'])
        self.assertNotIn('额度已用尽',response['answer'])
        self.assertEqual(response['failure_kind'],'timeout')

if __name__=='__main__':unittest.main()
