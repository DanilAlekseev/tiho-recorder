import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from app.store import Store, validate_analysis
from app.worker import Worker
from app.server import Service

ANALYSIS = dict(title='Обсуждение проекта', category='Работа', summary='Тестовый итог.', key_points=['Проверить идеи'], ideas=['Пример'], tasks=[dict(text='Обсудить проект', evidence='Завтра нужно обсудить', due_hint='завтра')], uncertainties=[])

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name)/'data')
        self.file = Path(self.tmp.name)/'fixture.wav'
        self.file.write_bytes(b'synthetic audio fixture')
        self.row, _ = self.store.ingest(self.file, '../Тест.wav')
        self.ident = self.row['id']
    def tearDown(self): self.tmp.cleanup()
    def ready(self):
        self.store.stage(self.ident, 1, 'analyzing', transcript='Обсудить проект')
        return self.store.complete(self.ident, 1, ANALYSIS)
    def test_persistence_dedup_and_permissions(self):
        row, duplicate = Store(self.store.data).ingest(self.file, 'другое.wav')
        self.assertTrue(duplicate); self.assertEqual(row['id'], self.ident)
        self.assertEqual(row['filename'], 'Тест.wav')
        self.assertEqual(self.store.db.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.store.data.stat().st_mode & 0o777, 0o700)
    def test_cancel_rejects_stale_result_and_retry_versions(self):
        self.store.stage(self.ident,1,'analyzing')
        self.store.action(self.ident,'cancel')
        self.assertFalse(self.store.stage(self.ident,1,'ready'))
        with self.assertRaises(ValueError): self.store.complete(self.ident,1,ANALYSIS)
        retried=self.store.action(self.ident,'retry')
        self.assertEqual(retried['version'],3); self.assertEqual(retried['status'],'queued')
    def test_manual_edits_survive_analysis(self):
        self.store.patch(self.ident,dict(title='Моё название',category='Личное'))
        result=self.ready()
        self.assertEqual(result['title'],'Моё название');self.assertEqual(result['category'],'Личное')
    def test_task_is_proposal_and_explicit_confirmation(self):
        result=self.ready(); task=result['analysis']['tasks'][0]
        self.assertFalse(task['confirmed'])
        result=self.store.task_confirmation(self.ident,task['id'],True)
        self.assertTrue(result['analysis']['tasks'][0]['confirmed'])
        bad=dict(ANALYSIS,tasks=[dict(ANALYSIS['tasks'][0],confirmed=True)])
        with self.assertRaises(ValueError): validate_analysis(bad)
        with self.assertRaises(ValueError):self.store.task_confirmation(self.ident,task['id'],'true')
    def test_search_russian_literal_and_trash_restore(self):
        self.ready()
        self.assertEqual(len(self.store.list(query='ПРОЕКТ')),1)
        self.assertEqual(self.store.list(query='%'),[])
        self.store.action(self.ident,'trash')
        self.assertEqual(self.store.list(),[]); self.assertEqual(len(self.store.list(trash=True)),1)
        self.assertTrue(self.store.folder(self.ident).joinpath('original').exists())
        self.store.action(self.ident,'restore');self.assertEqual(len(self.store.list()),1)
    def test_recovery_never_requeues_unknown_dispatch(self):
        self.store.stage(self.ident,1,'awaiting_analysis',dispatch_id='intent')
        self.store.recover();self.assertEqual(self.store.row(self.ident)['status'],'error')
        self.assertIsNone(self.store.claim())
    def test_interrupted_transcription_recovers(self):
        self.store.claim();self.store.recover()
        self.assertEqual(self.store.row(self.ident)['status'],'queued')
    def test_ambiguous_dispatch_not_repeated(self):
        calls=[]
        def fail(*args):calls.append(args);raise TimeoutError()
        self.store.stage(self.ident,1,'awaiting_analysis',transcript='Тест')
        worker=Worker(self.store,dict(queue_enabled=True,thread_id='test'),fail)
        worker.prepare_analysis(self.store.row(self.ident))
        self.store.recover();self.assertIsNone(self.store.claim())
        self.assertEqual(len(calls),1)
        self.assertEqual(self.store.row(self.ident)['status'],'error')
    def test_single_claim(self):
        self.assertIsNotNone(self.store.claim());self.assertIsNone(self.store.claim())
    def test_unsafe_html_remains_plain_data(self):
        self.store.patch(self.ident,{'title':'<script>alert(1)</script>'})
        self.assertEqual(self.store.list()[0]['title'],'<script>alert(1)</script>')

class HttpTests(ArchiveTests):
    def setUp(self):
        super().setUp()
        self.worker=Worker(self.store,dict(queue_enabled=False))
        self.server=Service(('127.0.0.1',0),self.store,self.worker)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.host='127.0.0.1:'+str(self.server.server_port)
        self.cookie='tiho_session='+self.server.cookie()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();super().tearDown()
    def request(self,method,path,body=None,headers=None,auth=True):
        con=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        head={'Host':self.host,'Origin':'http://'+self.host}
        if auth:head['Cookie']=self.cookie
        head.update(headers or {})
        if isinstance(body,dict):body=json.dumps(body).encode();head['Content-Type']='application/json'
        con.request(method,path,body,head);response=con.getresponse();data=response.read();status=response.status;result=dict(response.getheaders());con.close()
        return status,data,result
    def test_auth_csrf_and_rebinding(self):
        self.assertEqual(self.request('GET','/api/recordings',auth=False)[0],401)
        self.assertEqual(self.request('GET','/api/recordings',headers={'Host':'evil.example'})[0],403)
        self.assertEqual(self.request('PATCH','/api/recordings/'+self.ident,{'favorite':True},headers={'Origin':'https://evil.example'})[0],403)
        self.assertFalse(self.store.row(self.ident)['favorite'])
        self.assertEqual(self.request('GET','/api/recordings',headers={'Sec-Fetch-Site':'cross-site'})[0],403)
    def test_pairing_single_use_and_cookie_tamper(self):
        code=self.server.pairing_code()['code']
        self.assertEqual(self.request('POST','/api/login',{'code':code},auth=False)[0],200)
        self.assertEqual(self.request('POST','/api/login',{'code':code},auth=False)[0],403)
        self.assertFalse(self.server.valid_cookie(self.server.cookie()+'bad'))
    def test_media_range_and_private_paths(self):
        self.assertEqual(self.request('GET','/api/recordings/'+self.ident+'/original',headers={'Range':'bytes=0-8'})[:2],(206,b'synthetic'))
        self.assertEqual(self.request('HEAD','/api/recordings/'+self.ident+'/original')[1],b'')
        self.assertEqual(self.request('GET','/api/recordings/'+self.ident+'/original',headers={'Range':'bytes=9999-'})[0],416)
        self.assertEqual(self.request('GET','/data/archive.sqlite')[0],404)
        self.assertEqual(self.request('GET','/../app/store.py')[0],404)
    def test_upload_and_duplicate(self):
        first=self.request('POST','/api/recordings',b'new synthetic fixture',{'X-Filename':'test.wav'})
        self.assertEqual(first[0],201)
        again=self.request('POST','/api/recordings',b'new synthetic fixture',{'X-Filename':'test.wav'})
        self.assertEqual(again[0],200);self.assertTrue(json.loads(again[1])['duplicate'])
    def test_patch_and_trash_api(self):
        self.assertEqual(self.request('PATCH','/api/recordings/'+self.ident,{'favorite':True})[0],200)
        self.assertTrue(self.store.row(self.ident)['favorite'])
        self.assertEqual(self.request('POST','/api/recordings/'+self.ident+'/trash',{})[0],200)
        self.assertEqual(self.request('GET','/api/recordings/'+self.ident)[0],404)
        self.assertEqual(self.request('POST','/api/recordings/'+self.ident+'/restore',{})[0],200)

    def test_export_sections_do_not_leak_other_content(self):
        self.ready()
        base='/api/recordings/'+self.ident+'/export'
        status,data,headers=self.request('GET',base+'?section=ideas&format=md')
        self.assertEqual(status,200)
        self.assertIn('Пример',data.decode())
        self.assertNotIn('Тестовый итог.',data.decode())
        self.assertNotIn('Обсудить проект',data.decode())
        self.assertIn('attachment',headers['Content-Disposition'])
        self.assertEqual(self.request('GET',base+'?section=bad')[0],400)
        self.assertEqual(self.request('GET',base,auth=False)[0],401)
        self.store.action(self.ident,'trash')
        self.assertEqual(self.request('GET',base)[0],404)

    def test_task_edit_preserves_source_and_confirmation(self):
        row=self.ready();task=row['analysis']['tasks'][0]
        status,data,_=self.request('POST','/api/recordings/'+self.ident+'/tasks',{'id':task['id'],'text':'Исправленный текст','due_hint':'после уточнения'})
        self.assertEqual(status,200)
        updated=json.loads(data)['analysis']['tasks'][0]
        self.assertEqual(updated['text'],'Исправленный текст')
        self.assertEqual(updated['evidence'],task['evidence'])
        self.assertFalse(updated['confirmed'])
        self.assertEqual(self.request('POST','/api/recordings/'+self.ident+'/tasks',{'id':task['id'],'evidence':'Подменить источник'})[0],400)

class ExportFormatTests(unittest.TestCase):
    def test_markdown_is_literal_and_confirmation_is_not_completion(self):
        from app.exporting import export_recording
        analysis=dict(ANALYSIS,tasks=[dict(ANALYSIS['tasks'][0],id='test',confirmed=True)])
        row=dict(title='<script>unsafe</script>',analysis=analysis,transcript='SECRET TRANSCRIPT')
        value,name=export_recording(row,'tasks')
        self.assertNotIn('<script>',value)
        self.assertNotIn('SECRET TRANSCRIPT',value)
        self.assertIn('Принято:',value)
        self.assertNotIn('[x]',value)
        self.assertTrue(name.endswith('.md'))
    def test_transcript_and_full_export(self):
        from app.exporting import export_recording
        row=dict(title='Тест',analysis=dict(ANALYSIS,tasks=[]),transcript='Только текст')
        self.assertIn('Только текст',export_recording(row,'transcript','txt')[0])
        self.assertNotIn('Тестовый итог.',export_recording(row,'transcript')[0])
        self.assertIn('Тестовый итог.',export_recording(row,'all')[0])
        with self.assertRaises(ValueError):export_recording(row,'all','html')

if __name__=='__main__':unittest.main()

class NativeHttpTests(unittest.TestCase):
    def setUp(self):
        ArchiveTests.setUp(self)
        self.worker=Worker(self.store,dict(queue_enabled=False))
        self.server=Service(('127.0.0.1',0),self.store,self.worker)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.host='127.0.0.1:'+str(self.server.server_port)
        self.cookie='tiho_session='+self.server.cookie()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();ArchiveTests.tearDown(self)
    request = HttpTests.request
    ready = ArchiveTests.ready
    def native(self, method, path, body=None, token=None, extra=None):
        con=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        headers={'Host':self.host,'X-Tiho-Client':'native'}
        if token: headers['Authorization']='Bearer '+token
        headers.update(extra or {})
        if isinstance(body,dict):body=json.dumps(body).encode();headers['Content-Type']='application/json'
        con.request(method,path,body,headers)
        response=con.getresponse();data=response.read();status=response.status;con.close()
        return status,data

    def test_native_pair_token_write_and_csrf(self):
        code=self.server.pairing_code()['code']
        self.assertEqual(self.request('POST','/api/mobile/pair',{'code':code},auth=False)[0],403)
        status,data=self.native('POST','/api/mobile/pair',{'code':code})
        self.assertEqual(status,200);token=json.loads(data)['token']
        self.assertEqual(self.native('POST','/api/mobile/pair',{'code':code})[0],403)
        self.assertEqual(self.native('PATCH','/api/recordings/'+self.ident,{'favorite':True},token)[0],200)
        self.assertEqual(self.native('PATCH','/api/recordings/'+self.ident,{'favorite':False},token,{'Origin':'https://evil.example'})[0],403)
        self.assertEqual(self.native('PATCH','/api/recordings/'+self.ident,{'favorite':False},token+'x')[0],403)
        self.assertEqual(self.native('GET','/api/recordings',token=token,extra={'Host':'evil.example'})[0],403)
        self.assertEqual(self.native('GET','/api/recordings',token=token,extra={'Sec-Fetch-Site':'cross-site'})[0],403)
        self.ready()
        self.assertEqual(self.native('GET','/api/recordings/'+self.ident+'/export?section=summary',token=token)[0],200)
        self.assertEqual(self.native('GET','/api/recordings/'+self.ident+'/original',token=token)[0],200)

    def test_native_pair_rate_limit_and_cookie_origin_required(self):
        code=self.server.pairing_code()['code']
        for _ in range(5):self.native('POST','/api/mobile/pair',{'code':'bad'})
        self.assertEqual(self.native('POST','/api/mobile/pair',{'code':code})[0],403)
        self.assertEqual(self.native('PATCH','/api/recordings/'+self.ident,{'favorite':True},extra={'Cookie':self.cookie})[0],403)
        self.assertEqual(self.native('GET','/native-preview/../../data/archive.sqlite')[0],404)
