#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, calibre contributors

import json
import importlib.util
import shutil
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from calibre.srv.tests.base import BaseTest


def load_plugin_module():
    repo_root = Path(__file__).resolve().parents[2]
    path = repo_root / 'plugins' / 'send_to_kindle' / '__init__.py'
    spec = importlib.util.spec_from_file_location('send_to_kindle_plugin_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestSendToKindlePlugin(BaseTest):
    @classmethod
    def setUpClass(cls):
        cls.plugin_module = load_plugin_module()

    def test_kindle_addresses(self):
        normalize = self.plugin_module.normalize_kindle_address
        for address in ('reader@kindle.com', 'reader@KINDLE.CN', 'reader@free.kindle.com', 'reader@free.kindle.cn'):
            self.assertEqual(normalize(address), address.lower())
        for address in ('reader@example.com', 'reader@sub.kindle.com', 'reader@@kindle.com', ' reader @kindle.com', 'reader@kindle.com,other@kindle.com'):
            with self.assertRaises(ValueError, msg=address):
                normalize(address)
        with self.assertRaises(ValueError):
            normalize('reader@kindle.com\r\nBcc: attacker@example.com')

    def test_attachment_filename_is_safe(self):
        sanitize = self.plugin_module.sanitize_attachment_name
        self.assertEqual(sanitize('../Title\\Chapter', 'EPUB'), '_Title_Chapter.epub')
        self.assertEqual(sanitize('', 'pdf'), 'Book.pdf')

    def test_configured_kindle_recipients_include_aliases(self):
        recipients = self.plugin_module.configured_kindle_recipients(
            {'reader@kindle.com': [], 'reader@KINDLE.COM': [], 'other@example.com': [], 'backup@free.kindle.com': []},
            {'reader@kindle.com': 'My Kindle', 'backup@free.kindle.com': 'Backup'},
        )
        self.assertEqual(
            recipients,
            [
                {'email': 'backup@free.kindle.com', 'alias': 'Backup'},
                {'email': 'reader@kindle.com', 'alias': 'My Kindle'},
            ],
        )

    def test_new_kindle_recipient_has_no_alias_or_automatic_delivery(self):
        add_recipient = self.plugin_module.add_kindle_recipient
        accounts, added = add_recipient({'reader@kindle.com': ['EPUB', False, False]}, 'new@kindle.com')
        self.assertTrue(added)
        self.assertEqual(accounts['new@kindle.com'], ['EPUB', False, False])
        accounts, added = add_recipient(accounts, 'NEW@KINDLE.COM')
        self.assertFalse(added)
        self.assertEqual(len(accounts), 2)

    def test_plugin_page_omits_format_picker_and_promises_epub(self):
        page = self.plugin_module.kindle_page_html(42)
        self.assertNotIn('<h1>', page)
        self.assertNotIn('__BOOK_TITLE__', page)
        self.assertIn('const bookId = 42;', page)
        self.assertNotIn('id="format"', page)
        self.assertIn('Books are sent as EPUB.', page)
        self.assertIn('calibre will convert a supported format before sending.', page)
        self.assertIn("data.state === 'converting'", page)
        self.assertIn('<label>Send to', page)
        self.assertIn('id="manual-label" hidden', page)
        self.assertIn('id="manual-recipient" type="email" autocomplete="email" placeholder="name@kindle.com" disabled', page)
        self.assertIn('manualLabel.hidden = !manual;', page)
        self.assertIn('manualRecipient.disabled = !manual;', page)

    def test_conversion_selects_a_supported_input_format(self):
        choose_input = self.plugin_module._conversion_input_format
        with patch('calibre.customize.ui.available_input_formats', return_value={'epub', 'azw3', 'docx', 'pdf', 'recipe'}):
            self.assertEqual(choose_input({'DOCX'}), 'docx')
            self.assertEqual(choose_input({'PDF', 'DOCX', 'AZW3'}), 'azw3')
            self.assertIsNone(choose_input({'RECIPE'}))

    def test_send_uses_existing_epub_even_when_request_names_another_format(self):
        plugin = self.plugin_module
        db = Mock()
        db.safe_read_lock = nullcontext()
        db.formats.return_value = ('EPUB', 'PDF')
        db.get_metadata.return_value = SimpleNamespace(title='Test book')
        db.format_metadata.return_value = {'size': 4}
        db.copy_format_to.side_effect = lambda book_id, fmt, dest: dest.write(b'epub')
        ctx = Mock()
        ctx.has_id.return_value = True
        rd = SimpleNamespace(
            username='testuser',
            request_body_file=BytesIO(json.dumps({'recipient': 'reader@kindle.com', 'format': 'pdf'}).encode()),
        )
        with (
            patch.object(plugin, 'get_db', return_value=db),
            patch.object(plugin, 'save_kindle_recipient'),
            patch.object(plugin.threading, 'Thread') as thread,
        ):
            result = plugin._start_send(ctx, rd, 1)
        job_id, path, _, _, temp_dir = thread.call_args.kwargs['args']
        try:
            self.assertEqual(db.copy_format_to.call_count, 1)
            self.assertEqual(db.copy_format_to.call_args.args[:2], (1, 'EPUB'))
            self.assertEqual(db.copy_format_to.call_args.args[2].name, path)
            self.assertTrue(path.endswith('.epub'))
            self.assertEqual(plugin._jobs[job_id]['state'], 'queued')
            self.assertEqual(result['job_id'], job_id)
            ctx.start_job.assert_not_called()
        finally:
            plugin._jobs.pop(job_id, None)
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_send_queues_conversion_when_epub_is_missing(self):
        plugin = self.plugin_module
        db = Mock()
        db.safe_read_lock = nullcontext()
        db.formats.return_value = ('PDF', 'DOCX')
        db.get_metadata.return_value = SimpleNamespace(title='Test book')
        db.copy_format_to.side_effect = lambda book_id, fmt, dest: dest.write(b'book')
        db.copy_cover_to.return_value = False
        ctx = Mock()
        ctx.has_id.return_value = True
        ctx.start_job.return_value = 10
        opf2 = ModuleType('calibre.ebooks.metadata.opf2')
        opf2.metadata_to_opf = Mock(return_value=b'<package/>')
        rd = SimpleNamespace(
            username='testuser',
            request_body_file=BytesIO(json.dumps({'recipient': 'reader@kindle.com'}).encode()),
        )
        with (
            patch.object(plugin, 'get_db', return_value=db),
            patch.object(plugin, 'save_kindle_recipient'),
            patch('calibre.customize.ui.available_input_formats', return_value={'docx', 'pdf'}),
            patch.dict('sys.modules', {'calibre.ebooks.metadata.opf2': opf2}),
        ):
            result = plugin._start_send(ctx, rd, 1)
        job_data = ctx.start_job.call_args.kwargs['job_data']
        job_id, temp_dir, _, _ = job_data
        try:
            self.assertEqual(result['job_id'], job_id)
            self.assertEqual(plugin._jobs[job_id]['state'], 'converting')
            self.assertEqual(plugin._jobs[job_id]['message'], 'Converting book to EPUB…')
            self.assertEqual(db.copy_format_to.call_count, 1)
            self.assertEqual(db.copy_format_to.call_args.args[:2], (1, 'DOCX'))
            self.assertEqual(db.copy_format_to.call_args.args[2].name, ctx.start_job.call_args.kwargs['args'][0])
            self.assertEqual(ctx.start_job.call_args.kwargs['args'][3:], ('epub', []))
        finally:
            plugin._jobs.pop(job_id, None)
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_plugin_exposes_only_namespaced_routes(self):
        plugin = self.plugin_module.SendToKindlePlugin(None)
        endpoints = plugin.content_server_endpoints()
        self.assertEqual(
            {ep.route for ep in endpoints},
            {
                '/send-to-kindle/capabilities',
                '/send-to-kindle/ui/{book_id}',
                '/send-to-kindle/recipients',
                '/send-to-kindle/book/{book_id}',
                '/send-to-kindle/status/{job_id}',
            },
        )
        endpoints_by_route = {ep.route: ep for ep in endpoints}
        self.assertFalse(endpoints_by_route['/send-to-kindle/capabilities'].auth_required)
        self.assertTrue(endpoints_by_route['/send-to-kindle/ui/{book_id}'].auth_required)
        self.assertTrue(endpoints_by_route['/send-to-kindle/recipients'].auth_required)
        self.assertTrue(endpoints_by_route['/send-to-kindle/book/{book_id}'].auth_required)
        self.assertTrue(endpoints_by_route['/send-to-kindle/status/{job_id}'].auth_required)
        self.assertEqual(endpoints_by_route['/send-to-kindle/ui/{book_id}'].types, {'book_id': int})
        self.assertEqual(endpoints_by_route['/send-to-kindle/book/{book_id}'].methods, frozenset({'POST'}))
        self.assertEqual(endpoints_by_route['/send-to-kindle/book/{book_id}'].ok_code, 200)

    def test_plugin_adds_send_action_to_book_details(self):
        from calibre.customize import BookAction

        plugin = self.plugin_module.SendToKindlePlugin(None)
        self.assertEqual(plugin.version, (1, 1, 0))
        self.assertEqual(
            plugin.book_details_actions(),
            ({
                BookAction(
                    label='Send to Kindle',
                    url='/send-to-kindle/ui/{book_id}',
                    icon='send',
                    tooltip='Send this book to a Kindle email address',
                ),
            },),
        )

    def test_static_capabilities_route_does_not_match_book_route(self):
        from calibre.srv.routes import Router

        plugin = self.plugin_module.SendToKindlePlugin(None)
        router = Router(plugin.content_server_endpoints())
        for path, expected_route in (
            ('/send-to-kindle/capabilities', '/send-to-kindle/capabilities'),
            ('/send-to-kindle/ui/42', '/send-to-kindle/ui/{book_id}'),
            ('/send-to-kindle/recipients', '/send-to-kindle/recipients'),
            ('/send-to-kindle/book/123', '/send-to-kindle/book/{book_id}'),
            ('/send-to-kindle/status/abc', '/send-to-kindle/status/{job_id}'),
        ):
            endpoint, _ = router.find_route(tuple(filter(None, path.split('/'))))
            self.assertEqual(endpoint.route, expected_route)
