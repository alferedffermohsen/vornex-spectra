import base64
import io
import json
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image

from core.models import ChatMessage, Conversation
from .catalogue import candidate_image_models, chat_model, image_model, provider_for_model
from .providers.gemini import GeminiProvider
from .providers.openai import OpenAIProvider


class ModelWorkflowTests(SimpleTestCase):
    def test_image_ids_are_separate_from_chat_ids(self):
        for item in candidate_image_models():
            self.assertEqual(item['capability'], 'image')
            self.assertTrue(item['available'])
            self.assertTrue(image_model(item['provider'], item['id']))
            self.assertFalse(chat_model(item['provider'], item['id']))
            self.assertEqual(provider_for_model(item['id']), item['provider'])
        self.assertTrue(chat_model('openai', 'gpt-6-luna'))
        self.assertFalse(image_model('openai', 'gpt-6-luna'))

    @patch.dict('os.environ', {'OPENAI_API_KEY': 'test'})
    @patch('core.ai.providers.openai.OpenAIProvider._request')
    def test_openai_image_uses_image_endpoint_and_returns_bytes(self, request):
        data = b'generated-image'
        request.return_value.__enter__.return_value = io.BytesIO(json.dumps({'data': [{'b64_json': base64.b64encode(data).decode()}]}).encode())
        self.assertEqual(OpenAIProvider().generate_image('a monochrome poster', 'gpt-image-2.6-sunburst'), data)
        path, payload = request.call_args.args
        self.assertEqual(path, '/images/generations')
        self.assertEqual(payload['model'], 'gpt-image-2.6-sunburst')
        self.assertEqual(payload['prompt'], 'a monochrome poster')
        self.assertNotIn('response_format', payload)

    @patch.dict('os.environ', {'GEMINI_API_KEY': 'test'})
    @patch('core.ai.providers.gemini.genai.Client')
    def test_gemini_image_returns_inline_bytes(self, client):
        data = b'generated-image'
        client.return_value.models.generate_content.return_value = SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=data))])
        self.assertEqual(GeminiProvider().generate_image('a monochrome poster', 'gemini-nano-banana-3'), data)
        call = client.return_value.models.generate_content.call_args.kwargs
        self.assertEqual(call['model'], 'gemini-nano-banana-3')
        self.assertEqual(call['contents'], 'a monochrome poster')
        self.assertEqual([str(value).split('.')[-1] for value in call['config'].response_modalities], ['TEXT', 'IMAGE'])

    def test_routing_rejects_a_provider_that_belongs_to_another_model(self):
        from .views import _configured_chat_provider
        router = SimpleNamespace(provider_for_model=lambda model: SimpleNamespace(name='gemini'))
        self.assertIsNone(_configured_chat_provider(router, 'gpt-6-luna'))
        self.assertIsNone(_configured_chat_provider(router, 'grok-4.7'))
        self.assertIsNotNone(_configured_chat_provider(router, 'gemini-3.8-flash'))


@override_settings(DEBUG=True)
class ConversationRouteTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username='route-owner', password='test')
        self.other = get_user_model().objects.create_user(username='route-other', password='test')
        self.temp_storage = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_storage.cleanup)
        settings = override_settings(MEDIA_ROOT=Path(self.temp_storage.name))
        settings.enable()
        self.addCleanup(settings.disable)

    def test_empty_chat_has_a_stable_uuid_and_is_owner_scoped(self):
        self.client.force_login(self.owner)
        requested = str(uuid.uuid4())
        response = self.client.post('/api/ai/conversations/', data=json.dumps({'id': requested, 'model': 'gpt-6-luna'}), content_type='application/json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['id'], requested)
        self.assertEqual(response.json()['messages'], [])
        self.assertEqual(self.client.get(f'/api/ai/conversations/{requested}/').json()['model'], 'gpt-6-luna')
        repeated = self.client.post('/api/ai/conversations/', data=json.dumps({'id': requested}), content_type='application/json')
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(Conversation.objects.filter(id=requested).count(), 1)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(f'/api/ai/conversations/{requested}/').status_code, 404)
        self.assertEqual(self.client.post('/api/ai/conversations/', data=json.dumps({'id': requested}), content_type='application/json').status_code, 404)

    def test_invalid_uuid_and_invalid_model_are_rejected(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post('/api/ai/conversations/', data=json.dumps({'id': 'invalid'}), content_type='application/json').status_code, 400)
        self.assertEqual(self.client.post('/api/ai/conversations/', data=json.dumps({'model': 'not-a-model'}), content_type='application/json').status_code, 400)

    @patch('core.ai.views.AIRouter')
    @patch('core.ai.artifacts._external_image')
    def test_explicit_image_mode_persists_a_real_image_and_conversation_uuid(self, generate_image, router):
        router.return_value.all_models.return_value = []
        router.return_value.registry = {}
        router.return_value.default_provider = 'gemini'
        router.return_value._provider.return_value = None
        output = io.BytesIO()
        Image.new('RGB', (12, 12), 'black').save(output, format='PNG')
        generate_image.return_value = output.getvalue()
        self.client.force_login(self.owner)
        conversation = Conversation.objects.create(owner=self.owner, title='گفتگوی جدید', selected_model='')
        response = self.client.post('/api/ai/chat/stream/', {'prompt': 'a monochrome poster', 'mode': 'image', 'model': 'gpt-image-2.6-sunburst', 'conversation_id': str(conversation.id)})
        self.assertEqual(response.status_code, 200)
        events = [json.loads(frame[5:].strip()) for frame in b''.join(response.streaming_content).decode().split('\n\n') if frame.startswith('data:')]
        self.assertEqual(events[0]['conversation_id'], str(conversation.id))
        self.assertEqual(events[-1]['type'], 'done')
        self.assertEqual(events[-1]['model'], 'gpt-image-2.6-sunburst')
        artifact = events[-1]['artifacts'][0]
        self.assertEqual(artifact['source'], 'gpt-image-2.6-sunburst')
        generate_image.assert_called_once_with('a monochrome poster', 'gpt-image-2.6-sunburst')
        detail = self.client.get(f'/api/ai/conversations/{conversation.id}/').json()
        self.assertEqual(detail['model'], 'gpt-image-2.6-sunburst')
        self.assertEqual(detail['title'], 'a monochrome poster')
        self.assertEqual(detail['messages'][1]['artifacts'][0]['kind'], 'image')
        self.assertEqual(self.client.get(artifact['url']).status_code, 200)
        self.assertEqual(ChatMessage.objects.filter(conversation=conversation, role=ChatMessage.Role.ASSISTANT).count(), 1)
