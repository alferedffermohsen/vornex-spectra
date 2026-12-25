from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from core.ai.web_search import _safe_url, search_requested, search_web, web_context


class WebSearchTests(SimpleTestCase):
    @patch.dict("os.environ", {"BRAVE_SEARCH_API_KEY": "", "TAVILY_API_KEY": ""})
    @patch("core.ai.web_search._request")
    def test_public_search_parses_results_and_unwraps_redirects(self, request):
        request.return_value = '''<html><body><div class="result results_links results_links_deep web-result"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fnews">Latest <b>news</b></a><a class="result__snippet">A <b>useful</b> snippet.</a></div></body></html>'''
        result = search_web("latest news")
        self.assertEqual(result["state"], "ok")
        self.assertEqual(result["engine"], "duckduckgo")
        self.assertEqual(result["sources"][0]["url"], "https://example.com/news")
        self.assertEqual(result["sources"][0]["title"], "Latest news")
        self.assertEqual(result["sources"][0]["snippet"], "A useful snippet.")
        self.assertIn("untrusted public snippets", web_context(result))

    @patch.dict("os.environ", {"BRAVE_SEARCH_API_KEY": "", "TAVILY_API_KEY": ""})
    @patch("core.ai.web_search._request", side_effect=OSError("offline"))
    def test_failure_is_explicit_and_does_not_invent_sources(self, _request):
        result = search_web("today news")
        self.assertEqual(result["state"], "unavailable")
        self.assertEqual(result["sources"], [])
        self.assertIn("Do not pretend to browse", web_context(result))

    def test_detection_is_explicit_and_does_not_search_ordinary_website_prompts(self):
        self.assertTrue(search_requested("auto", "آخرین اخبار هوش مصنوعی"))
        self.assertTrue(search_requested("on", "سلام"))
        self.assertFalse(search_requested("off", "latest news"))
        self.assertFalse(search_requested("auto", "این وب‌سایت را بررسی کن"))
        self.assertFalse(search_requested("auto", "find a bug in this code"))
        self.assertFalse(search_requested("auto", "قیمت پروژه خصوصی من چقدر است؟"))

    def test_blocks_non_public_and_non_http_sources(self):
        self.assertEqual(_safe_url("javascript:alert(1)"), "")
        self.assertEqual(_safe_url("http://127.0.0.1/private"), "")
        self.assertEqual(_safe_url("https://localhost/private"), "")
        self.assertEqual(_safe_url("https://example.com:444/private"), "")
        self.assertEqual(_safe_url("https://example.com/news"), "https://example.com/news")


@override_settings(DEBUG=True)
class SearchEndpointTests(TestCase):
    @patch("core.ai.views.search_web")
    def test_endpoint_returns_sources_and_query(self, search):
        search.return_value = {"state": "ok", "engine": "duckduckgo", "query": "news", "sources": [{"title": "Example", "url": "https://example.com", "snippet": "Summary"}]}
        response = self.client.get("/api/ai/search/", {"q": "news"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["sources"][0]["title"], "Example")
        search.assert_called_once_with("news")

    def test_endpoint_rejects_empty_query(self):
        response = self.client.get("/api/ai/search/")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "query_required")
