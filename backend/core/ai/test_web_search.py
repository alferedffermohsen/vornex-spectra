from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from core.ai.web_search import _safe_url, search_query, search_requested, search_web, web_context


class WebSearchTests(SimpleTestCase):
    @patch.dict("os.environ", {"BRAVE_SEARCH_API_KEY": "", "TAVILY_API_KEY": ""})
    @patch("core.ai.web_search.fetch_source", return_value=None)
    @patch("core.ai.web_search._request")
    def test_public_search_parses_results_and_unwraps_redirects(self, request, _verify):
        request.return_value = '''<html><body><div class="result results_links results_links_deep web-result"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fnews">Latest <b>news</b></a><a class="result__snippet">A <b>useful</b> snippet.</a></div></body></html>'''
        result = search_web("latest news")
        self.assertEqual(result["state"], "ok")
        self.assertEqual(result["engine"], "duckduckgo")
        self.assertEqual(result["sources"][0]["url"], "https://example.com/news")
        self.assertEqual(result["sources"][0]["title"], "Latest news")
        self.assertEqual(result["sources"][0]["snippet"], "A useful snippet.")
        self.assertEqual(result["sources"][0]["evidence_type"], "search_snippet")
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
        self.assertFalse(search_requested("auto", "این وب‌سایت را بررسی کن https://example.com"))
        self.assertTrue(search_requested("auto", "GPT-6 Luna هستی؟"))
        self.assertTrue(search_requested("auto", "آیا Gemini 4 Hydrogen رایگان است؟"))
        self.assertTrue(search_requested("auto", "وضعیت فعلی بازار ارز چیست؟"))
        self.assertTrue(search_requested("auto", "جست‌وجو کن درباره https://example.com"))
        self.assertTrue(search_requested("auto", "GPT-6 Luna"))

    def test_query_extraction_removes_commands_but_preserves_the_topic(self):
        self.assertEqual(search_query("Please search the web for latest AI news"), "latest AI news")
        self.assertEqual(search_query("لطفاً درباره GPT-6 Luna جستجو کن"), "GPT-6 Luna")
        self.assertEqual(search_query("جستجو کن درباره آخرین اخبار هوش مصنوعی"), "آخرین اخبار هوش مصنوعی")
        self.assertEqual(search_query("جستوجو کن درباره آخرین اخبار هوش مصنوعی"), "آخرین اخبار هوش مصنوعی")
        self.assertEqual(search_query("جستجو کن درباره https://example.com/news"), "example.com")

    def test_blocks_non_public_and_non_http_sources(self):
        self.assertEqual(_safe_url("javascript:alert(1)"), "")
        self.assertEqual(_safe_url("http://127.0.0.1/private"), "")
        self.assertEqual(_safe_url("https://localhost/private"), "")
        self.assertEqual(_safe_url("https://example.com:444/private"), "")
        self.assertEqual(_safe_url("https://example.com/news"), "https://example.com/news")
        self.assertEqual(_safe_url("https://example.com/news?token=secret"), "")

    @patch.dict("os.environ", {"BRAVE_SEARCH_API_KEY": "", "TAVILY_API_KEY": ""})
    @patch("core.ai.web_search.fetch_source")
    @patch("core.ai.web_search._request", side_effect=OSError("offline"))
    def test_official_model_page_is_verified_directly_when_search_engines_fail(self, _request, verify):
        verify.side_effect = lambda url: {"url": url, "title": "GPT-6 Luna | OpenAI API", "blocks": ["GPT-6 Luna is available in the API.", "Free tier: Not supported. Pricing: $0.10 input and $0.50 output per million tokens."], "published_at": "2026-12-23"} if "developers.openai.com" in url else None
        result = search_web("GPT-6 Luna هستی؟")
        self.assertEqual(result["state"], "ok")
        self.assertEqual(result["engine"], "official_reference")
        self.assertEqual(result["sources"][0]["url"], "https://developers.openai.com/api/docs/models/gpt-6-luna")
        self.assertEqual(result["sources"][0]["evidence_type"], "page_excerpt")
        self.assertIn("Not supported", result["sources"][0]["snippet"])
        self.assertIn("never say the page was opened", web_context(result))

    @patch.dict("os.environ", {"BRAVE_SEARCH_API_KEY": "", "TAVILY_API_KEY": ""})
    @patch("core.ai.web_search.fetch_source", return_value=None)
    @patch("core.ai.web_search._request")
    def test_empty_engine_response_is_distinct_from_failure(self, request, _verify):
        request.return_value = "<html><body>No results</body></html>"
        result = search_web("a topic")
        self.assertEqual(result["state"], "no_results")
        self.assertEqual(result["sources"], [])

    @patch.dict("os.environ", {"BRAVE_SEARCH_API_KEY": "", "TAVILY_API_KEY": ""})
    @patch("core.ai.web_search.fetch_source", return_value=None)
    @patch("core.ai.web_search._request")
    def test_search_engine_quiz_and_redirect_results_are_not_cited(self, request, _verify):
        request.return_value = '''<html><body><div class="result web-result"><a class="result__a" href="https://www.bing.com/quiz">Bing daily quiz: GPT-6 Luna</a></div><div class="result web-result"><a class="result__a" href="https://example.com/luna">GPT-6 Luna overview</a></div></body></html>'''
        result = search_web("GPT-6 Luna")
        self.assertEqual([item["url"] for item in result["sources"]], ["https://example.com/luna"])
        self.assertEqual(result["sources"][0]["authority"], "public")

    @patch.dict("os.environ", {"BRAVE_SEARCH_API_KEY": "", "TAVILY_API_KEY": ""})
    @patch("core.ai.web_search.fetch_source", return_value=None)
    @patch("core.ai.web_search._request")
    def test_irrelevant_first_engine_falls_back_to_relevant_second_engine(self, request, _verify):
        def response(url, *args, **kwargs):
            if "duckduckgo" in url:
                return '''<html><body><div class="result web-result"><a class="result__a" href="https://brainly.com/question">Quiz: artificial intelligence latest news</a></div></body></html>'''
            return '''<rss><channel><item><title>Artificial intelligence latest news</title><link>https://example.com/ai</link><description>Current artificial intelligence coverage.</description></item></channel></rss>'''
        request.side_effect = response
        result = search_web("artificial intelligence latest news")
        self.assertEqual(result["state"], "ok")
        self.assertEqual(result["engine"], "bing")
        self.assertEqual(result["sources"][0]["url"], "https://example.com/ai")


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
