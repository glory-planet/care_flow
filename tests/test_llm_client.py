from unittest.mock import MagicMock, patch

from dashboard.llm_client import generate_reply


def test_generate_reply_calls_groq_with_system_and_user_message(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    fake_response = MagicMock()
    fake_response.choices[0].message.content = "안녕하세요, 좋은 하루 보내세요!"

    with patch("dashboard.llm_client.Groq") as MockGroq:
        MockGroq.return_value.chat.completions.create.return_value = fake_response
        reply = generate_reply("당신은 친절한 재활 코치입니다.", "오늘 스쿼트 몇 개 해야 하나요?")

    assert reply == "안녕하세요, 좋은 하루 보내세요!"
    MockGroq.assert_called_once_with(api_key="test-key", timeout=15.0)
    call_kwargs = MockGroq.return_value.chat.completions.create.call_args.kwargs
    assert call_kwargs["model"] == "llama-3.3-70b-versatile"
    assert call_kwargs["messages"] == [
        {"role": "system", "content": "당신은 친절한 재활 코치입니다."},
        {"role": "user", "content": "오늘 스쿼트 몇 개 해야 하나요?"},
    ]
