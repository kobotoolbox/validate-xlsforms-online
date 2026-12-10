import io
import os
import shutil
import tempfile
import time
import zipfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings

from . import storage, views

XFORM = b'''<?xml version="1.0"?>
%s<h:html xmlns="http://www.w3.org/2002/xforms" xmlns:h="http://www.w3.org/1999/xhtml">
<h:head><h:title>t</h:title><model><instance><data id="t"><q/></data></instance>
<bind nodeset="/data/q" type="string"/></model></h:head>
<h:body><input ref="/data/q"><label>%s</label></input></h:body></h:html>
'''
HAVE_JAVA = shutil.which('java') is not None


class TmpHomeTestCase(SimpleTestCase):
    def setUp(self):
        self.tmp_home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp_home, ignore_errors=True)
        overrides = override_settings(TMP_HOME=self.tmp_home, S3_BUCKET='', ENKETO_URL='')
        overrides.enable()
        self.addCleanup(overrides.disable)

    def upload(self, name, content):
        return self.client.post('/', {'file': SimpleUploadedFile(name, content)}, secure=True)


class XFormUploadTests(TmpHomeTestCase):
    def test_doctype_is_refused(self):
        doctype = b'<!DOCTYPE h:html [<!ENTITY greeting "hello">]>\n'
        response = self.upload('form.xml', XFORM % (doctype, b'&greeting;'))
        self.assertContains(response, 'DOCTYPE declaration are not accepted')
        self.assertNotContains(response, 'Download XForm')

    def test_doctype_is_refused_whatever_the_case_of_the_extension(self):
        doctype = b'<!DOCTYPE h:html SYSTEM "xforms.dtd">\n'
        response = self.upload('FORM.XML', XFORM % (doctype, b'label'))
        self.assertContains(response, 'DOCTYPE declaration are not accepted')

    def test_malformed_xml_is_refused(self):
        response = self.upload('form.xml', b'<a><b></a>')
        self.assertContains(response, 'not well-formed XML')

    def test_valid_xform_is_published(self):
        if not HAVE_JAVA:
            self.skipTest('needs Java')
        response = self.upload('form.xml', XFORM % (b'', b'label'))
        self.assertContains(response, 'Download XForm')
        self.assertNotContains(response, tempfile.gettempdir())
        url = response.context['xml_url']
        download = self.client.get(url[url.index('/downloads/'):], secure=True)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download['Content-Security-Policy'], views.DOWNLOAD_CSP)
        self.assertEqual(download['X-Content-Type-Options'], 'nosniff')
        self.assertIn('attachment', download['Content-Disposition'])


class UploadLimitTests(TmpHomeTestCase):
    @override_settings(MAX_UPLOAD_SIZE=1024)
    def test_oversized_request_is_refused_unread(self):
        response = self.upload('form.xlsx', b'x' * 200_000)
        self.assertEqual(response.status_code, 413)
        self.assertContains(response, 'too large', status_code=413)

    @override_settings(MAX_UPLOAD_SIZE=1024)
    def test_oversized_file_is_refused(self):
        # Under the request limit's allowance for multipart framing.
        response = self.upload('form.xlsx', b'x' * 2048)
        self.assertContains(response, 'too large')

    @override_settings(MAX_UNCOMPRESSED_SIZE=100_000)
    def test_workbook_that_unzips_too_large_is_refused(self):
        workbook = io.BytesIO()
        with zipfile.ZipFile(workbook, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('xl/worksheets/sheet1.xml', b'0' * 1_000_000)
        self.assertLess(len(workbook.getvalue()), 10_000)
        response = self.upload('form.xlsx', workbook.getvalue())
        self.assertContains(response, 'too large to convert')

    def test_unexpected_error_is_logged_not_shown(self):
        failure = RuntimeError('/srv/internal/path went wrong')
        with mock.patch.object(views.xls2json, 'parse_file_to_json', side_effect=failure):
            with self.assertLogs('xlsform_app.views', 'ERROR'):
                response = self.upload('form.xlsx', b'anything')
        self.assertContains(response, 'could not be converted')
        self.assertNotContains(response, '/srv/internal/path')

    def test_storage_failure_is_logged_not_shown(self):
        if not HAVE_JAVA:
            self.skipTest('needs Java')
        failure = RuntimeError('bucket xlsform-files is full')
        with mock.patch.object(views.storage, 'publish', side_effect=failure):
            with self.assertLogs('xlsform_app.views', 'ERROR'):
                response = self.upload('form.xml', XFORM % (b'', b'label'))
        self.assertContains(response, 'could not be stored')
        self.assertNotContains(response, 'xlsform-files')
        self.assertNotContains(response, 'Download XForm')


class ResponseHeaderTests(TmpHomeTestCase):
    def test_page_headers(self):
        response = self.client.get('/', secure=True)
        csp = response['Content-Security-Policy']
        self.assertIn("default-src 'none'", csp)
        self.assertIn("script-src 'self';", csp)
        self.assertNotIn('unsafe-inline', csp)
        self.assertEqual(response['X-Frame-Options'], 'DENY')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertIn('max-age=', response['Strict-Transport-Security'])
        self.assertTrue(response.cookies['csrftoken']['secure'])
        # Nothing inline for the policy to block.
        self.assertNotContains(response, '<style')
        self.assertNotContains(response, 'style=')
        self.assertNotRegex(response.content.decode(), r'<script(?![^>]*\bsrc=)')


class LocalRetentionTests(TmpHomeTestCase):
    def test_old_conversions_are_pruned(self):
        old = os.path.join(self.tmp_home, 'a' * 32)
        recent = os.path.join(self.tmp_home, 'b' * 32)
        unrelated = os.path.join(self.tmp_home, 'not-ours')
        for path in (old, recent, unrelated):
            os.mkdir(path)
        long_ago = time.time() - 3 * 24 * 60 * 60
        os.utime(old, (long_ago, long_ago))
        os.utime(unrelated, (long_ago, long_ago))
        storage._prune_local()
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(recent))
        self.assertTrue(os.path.exists(unrelated))
